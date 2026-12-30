"""同步資料夾：讓同一個筆記庫在幾台電腦之間輪流使用。

正在用的 ainote.db 永遠留在本機。直接把它放進 Dropbox 之類的資料夾會壞：WAL 模式下
最新的內容在 -wal 裡，雲端程式把兩個檔分開傳，另一台會拿到對不起來的組合。
所以同步資料夾裡只放「完整快照」，每份都是寫好就不再改的檔案：

    <同步資料夾>/<id>.zip    ainote.db ＋ uploads/（跟設定頁匯出的備份同格式）
    <同步資料夾>/<id>.json   這份快照的說明；zip 寫完才寫，大小對得上才算傳完

每份快照記得自己的祖先（ancestors），用來分辨三種情況：
- 對方的快照是從我這份長出來的，我沒改過 → 可以載入（remote_newer）
- 對方有新的，我也改過；或兩邊沒有共同來源 → 衝突，一定問使用者，不自動合併（conflict）
- 只有我改過 → 寫一份新的（local_changed）

讀不到對方的檔、或檔還沒傳完時，一律不寫新快照。
"""
import asyncio
import hashlib
import json
import logging
import os
import platform
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from app import config
from app.config import get_paths, get_setting, update_config

logger = logging.getLogger(__name__)

FOLDER_NAME = "筍記同步"
FORMAT = 1
KEEP_SNAPSHOTS = 2             # 資料夾裡留幾份；衝突時沒被選的那份另外保留，不算在內
POLL_SECONDS = 60
PUSH_INTERVAL_SECONDS = 30 * 60  # 開著的時候最多多久寫一份：整庫幾百 MB，不能每次改動都寫
_FOLDER_TIMEOUT = 40           # 雲端磁碟沒回應時別拖住啟動


class SyncError(Exception):
    """訊息直接給使用者看。"""


# 判斷「這台有沒有改過」只看使用者在意的內容。通知、trigram 索引、向量、舊叢集每次開機都可能動，
# 算進去的話光是打開 app 就會被當成有改，兩台輪流用會一直誤報衝突。
_CONTENT_TABLES = (
    "notes", "tags", "note_tags", "attachments", "drafts", "draft_versions", "books",
    "book_chapters", "writing_styles", "chat_conversations", "leiden_communities", "leiden_assignments",
)
# 升級時程式會自己重算的欄位，不算使用者的改動
_IGNORED_COLUMNS = {("notes", "embedding"), ("notes", "content_hash"), ("notes", "text_cleaned")}


# ── 本機紀錄 ─────────────────────────────────────────────────────


def _state_file() -> Path:
    # 不放 data_dir：這是「這台電腦」的紀錄，不能跟著筆記庫搬到別台
    return config._BOOTSTRAP_DIR / "sync-state.json"


def load_state() -> dict:
    try:
        state = json.loads(_state_file().read_text(encoding="utf-8"))
        if isinstance(state, dict) and state.get("device_id"):
            return state
    except (OSError, ValueError):
        pass
    return {"device_id": uuid.uuid4().hex}


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def save_state(**changes) -> None:
    _write_json(_state_file(), {**load_state(), **changes})


def sync_folder() -> Path | None:
    raw = str(get_setting("sync_folder", "") or "").strip()
    return Path(raw) if raw else None


def _db_path() -> Path:
    return Path(get_paths()["data_dir"]) / "ainote.db"


# ── 這台有沒有改過 ───────────────────────────────────────────────


def fingerprint(conn: sqlite3.Connection) -> str:
    h = hashlib.sha256()
    conn.execute("BEGIN")          # 整段讀同一個版本
    try:
        for table in _CONTENT_TABLES:
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            cols = sorted(c for c in cols if (table, c) not in _IGNORED_COLUMNS)
            if not cols:
                continue
            h.update(f"#{table}".encode())
            picked = ", ".join(f'"{c}"' for c in cols)
            for row in conn.execute(f'SELECT {picked} FROM "{table}" ORDER BY rowid'):
                # 空值不算：升級後多一個還沒填的欄位，內容並沒有變
                h.update(repr([(c, v) for c, v in zip(cols, row) if v is not None]).encode("utf-8", "replace"))
    finally:
        conn.execute("ROLLBACK")
    return h.hexdigest()


def fingerprint_file(path: Path) -> str:
    conn = sqlite3.connect(path, timeout=60, isolation_level=None)
    try:
        return fingerprint(conn)
    finally:
        conn.close()


class _LiveFingerprint:
    """現用資料庫的指紋。留一條連線問 data_version，別人沒寫過就不重算
    （不能看檔案時間：Windows 對開著的檔會延後更新）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._path: Path | None = None
        self._version = None
        self._value = ""

    def get(self) -> str:
        with self._lock:
            path = _db_path()
            if self._conn is None or self._path != path:
                self._close()
                self._conn = sqlite3.connect(path, timeout=60, isolation_level=None, check_same_thread=False)
                self._path = path
            version = self._conn.execute("PRAGMA data_version").fetchone()[0]
            if version != self._version:
                self._value = fingerprint(self._conn)
                self._version = version
            return self._value

    def _close(self) -> None:
        if self._conn is not None:
            self._conn.close()
        self._conn, self._version = None, None

    def close(self) -> None:
        with self._lock:
            self._close()


live = _LiveFingerprint()


# ── 同步資料夾裡的快照 ───────────────────────────────────────────


def read_snapshots(folder: Path) -> list[dict]:
    """所有看得懂的快照說明，舊到新。任何一份讀不到就整個丟錯：漏看一份會誤判成沒有新版而蓋過去。"""
    out = []
    for f in folder.glob("*.json"):
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except OSError as exc:
            raise SyncError("同步資料夾裡有檔案還讀不到，等雲端程式傳完會自動再試。") from exc
        except ValueError as exc:
            # 傳到一半的檔；名字像我們寫的才等，使用者自己放的 json 不管
            if _looks_like_id(f.stem):
                raise SyncError("同步資料夾裡有檔案還沒傳完，等一下會自動再試。") from exc
            continue
        # 檔名跟 id 對不上的是雲端程式產生的「衝突副本」，內容重複，略過
        if not isinstance(m, dict) or m.get("app") != "sunji-sync" or m.get("id") != f.stem:
            continue
        if int(m.get("format") or 0) > FORMAT:
            raise SyncError("另一台電腦的筍記比較新。先把這台更新到同一版，再繼續同步。")
        out.append(m)
    return sorted(out, key=lambda m: m.get("created_at") or 0)


def _looks_like_id(stem: str) -> bool:
    return len(stem) == 32 and all(c in "0123456789abcdef" for c in stem)


def heads(snaps: list[dict]) -> list[dict]:
    """沒有被任何一份取代的快照。正常只有一份；兩台各寫各的就會有兩份。"""
    replaced = {a for s in snaps for a in s.get("ancestors") or []}
    return [s for s in snaps if s["id"] not in replaced and not s.get("superseded_by")]


def zip_ready(folder: Path, snap: dict) -> bool:
    try:
        return (folder / f"{snap['id']}.zip").stat().st_size == snap["size"]
    except OSError:
        return False


def decide(snaps: list[dict], state: dict, local_fp: str, local_empty: bool) -> tuple[str, dict | None]:
    """回 (狀態, 對方那份)。純邏輯，不碰檔案。"""
    base = state.get("base_id")
    dirty = local_fp != state.get("base_fp")
    tops = heads(snaps)
    if not tops:
        return ("empty" if local_empty else "local_changed"), None
    if local_empty and base:
        # 這台的庫忽然空了（被刪掉或換了新的）：不能把空的寫出去蓋掉大家的
        return "conflict", tops[-1]

    others = [s for s in tops if s["id"] != base]
    if not others:
        return ("local_changed" if dirty else "synced"), None

    remote = others[-1]
    by_id = {s["id"]: s for s in snaps}
    if not base:
        return ("remote_newer" if local_empty else "conflict"), remote
    if any(s["id"] == base for s in tops) or len(others) > 1:
        return "conflict", remote
    grown_from_mine = base in (remote.get("ancestors") or []) or (
        by_id.get(base, {}).get("superseded_by") in {remote["id"], *(remote.get("ancestors") or [])}
    )
    if grown_from_mine and not dirty:
        return "remote_newer", remote
    return "conflict", remote


# ── 寫出 ─────────────────────────────────────────────────────────


def _strip_credentials(db: Path) -> None:
    """Readwise／Notion 的 token 存在庫裡，不能跟著快照上雲端。secure_delete 讓刪掉的內容不殘留在空頁。"""
    conn = sqlite3.connect(db, isolation_level=None)
    try:
        conn.execute("PRAGMA secure_delete=ON")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='integrations'").fetchone():
            conn.execute("DELETE FROM integrations")
    finally:
        conn.close()


def _keep_credentials(live_db: Path, incoming: Path) -> None:
    """載入別台的快照時，這台原本接好的整合服務照舊。"""
    src = sqlite3.connect(live_db, timeout=60)
    dst = sqlite3.connect(incoming)
    try:
        def cols(c):
            return [r[1] for r in c.execute("PRAGMA table_info(integrations)")]
        shared = [c for c in cols(src) if c in cols(dst)]
        if not shared:
            return
        names = ", ".join(f'"{c}"' for c in shared)
        rows = src.execute(f"SELECT {names} FROM integrations").fetchall()
        with dst:
            dst.execute("DELETE FROM integrations")
            dst.executemany(f"INSERT INTO integrations ({names}) VALUES ({', '.join('?' * len(shared))})", rows)
    finally:
        src.close()
        dst.close()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def write_snapshot(folder: Path, replaces: list[dict], expected_heads: set[str]) -> dict:
    """把現況寫成新快照。replaces＝這份要取代的對方版本（使用者選了「用這台的」）。"""
    from app.api.v1.backup import _counts, _sqlite_snapshot

    state = load_state()
    with tempfile.TemporaryDirectory(prefix="sunji-sync-") as tmp:
        work = Path(tmp)
        db = work / "ainote.db"
        _sqlite_snapshot(_db_path(), db)
        fp = fingerprint_file(db)
        counts = _counts(db)
        _strip_credentials(db)

        zip_tmp = work / "snapshot.zip"
        uploads = Path(get_paths()["uploads_dir"])
        with zipfile.ZipFile(zip_tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            zf.write(db, "ainote.db")
            for f in uploads.rglob("*"):
                if f.is_file():
                    zf.write(f, "uploads/" + f.relative_to(uploads).as_posix())
        db.unlink()

        snaps = read_snapshots(folder)
        if {s["id"] for s in heads(snaps)} != expected_heads:
            raise SyncError("另一台電腦剛放了新的版本進來，這次先不寫，等一下會重新比對。")

        snap_id = uuid.uuid4().hex
        size = zip_tmp.stat().st_size
        if shutil.disk_usage(folder).free < size:
            raise SyncError(f"同步資料夾的空間不夠，這次要 {size // 1_000_000} MB。")
        part = folder / f"{snap_id}.zip.tmp"
        try:
            shutil.copyfile(zip_tmp, part)
            os.replace(part, folder / f"{snap_id}.zip")
        except OSError:
            part.unlink(missing_ok=True)
            raise

        ancestors = list(state.get("ancestors") or [])
        if state.get("base_id"):
            ancestors.append(state["base_id"])
        for r in replaces:
            ancestors += [*(r.get("ancestors") or []), r["id"]]
        # 被這份的來源取代過的版本也算祖先，第三台電腦才接得上
        known = set(ancestors)
        ancestors += [s["id"] for s in snaps if s.get("superseded_by") in known]
        manifest = {
            "app": "sunji-sync", "format": FORMAT, "id": snap_id,
            "ancestors": list(dict.fromkeys(ancestors))[-500:],
            "device_id": state["device_id"], "device_name": platform.node() or "另一台電腦",
            "created_at": time.time(), "size": size, "sha256": _sha256(zip_tmp),
            "notes": counts["notes"], "drafts": counts["drafts"],
        }
        _write_json(folder / f"{snap_id}.json", manifest)

    save_state(device_id=state["device_id"], base_id=snap_id, base_fp=fp,
               ancestors=manifest["ancestors"], last_push_at=manifest["created_at"])
    for r in replaces:
        _mark(folder, r, kept=True)
    _prune(folder, {snap_id})
    logger.info("[sync] 寫出快照 %s（%d MB）", snap_id, size // 1_000_000)
    return manifest


def _mark(folder: Path, snap: dict, **fields) -> None:
    try:
        _write_json(folder / f"{snap['id']}.json", {**snap, **fields})
    except OSError as exc:
        logger.warning("[sync] 標記快照 %s 失敗：%s", snap["id"], exc)


def _prune(folder: Path, protect: set[str]) -> None:
    """只清已經被取代的舊快照。衝突時沒被選的那份（kept）永遠留著，要救得回來。"""
    try:
        snaps = read_snapshots(folder)
        protect = protect | {s["id"] for s in heads(snaps)}
        plain = [s for s in snaps if not s.get("kept")]
        for s in plain[:-KEEP_SNAPSHOTS]:
            if s["id"] not in protect:
                (folder / f"{s['id']}.zip").unlink(missing_ok=True)
                (folder / f"{s['id']}.json").unlink(missing_ok=True)
        for f in folder.glob("*.tmp"):       # 寫到一半被關掉留下的
            if time.time() - f.stat().st_mtime > 86400:
                f.unlink(missing_ok=True)
    except (OSError, SyncError) as exc:
        logger.warning("[sync] 清舊快照失敗，下次再清：%s", exc)


# ── 載入 ─────────────────────────────────────────────────────────


async def load_snapshot(folder: Path, snap: dict, others: list[dict], keep_local_copy: bool) -> dict:
    from app.api.v1.backup import _validate_and_extract, restore_library

    workdir = Path(tempfile.mkdtemp(prefix="sunji-sync-load-"))
    try:
        def fetch():
            local_zip = workdir / "snapshot.zip"
            shutil.copyfile(folder / f"{snap['id']}.zip", local_zip)
            if _sha256(local_zip) != snap["sha256"]:
                raise SyncError("這份檔案還沒傳完整，等雲端程式同步好再試一次。")
            db_file, uploads, counts = _validate_and_extract(local_zip, workdir)
            fp = fingerprint_file(db_file)
            _keep_credentials(_db_path(), db_file)
            return db_file, uploads, counts, fp

        db_file, uploads, counts, fp = await asyncio.to_thread(fetch)
        # 平常只留一份「載入前」；這台有沒同步出去的內容時，另存有日期的檔名，不會被下次載入蓋掉
        backup_name = f"ainote.before-sync-{datetime.now():%Y%m%d-%H%M%S}.db" if keep_local_copy else "ainote.pre-import.db"
        await restore_library(db_file, uploads, backup_name)
        await asyncio.to_thread(
            save_state, device_id=load_state()["device_id"], base_id=snap["id"], base_fp=fp,
            ancestors=snap.get("ancestors") or [], last_load_at=time.time(),
        )
        for o in others:
            await asyncio.to_thread(_mark, folder, o, superseded_by=snap["id"], kept=True)
        logger.info("[sync] 載入快照 %s（來自 %s）", snap["id"], snap.get("device_name"))
        return {**counts, "backup": backup_name if keep_local_copy else None}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ── 狀態與背景迴圈 ───────────────────────────────────────────────

_status: dict = {"state": "off", "remote": None, "error": None, "busy": None}
_op_lock = asyncio.Lock()
_task: asyncio.Task | None = None
_dismissed: str | None = None    # 使用者說「先用這台的」的那份；同一份不再跳出來問


def _set(state: str, remote: dict | None = None, error: str | None = None) -> None:
    _status.update(state=state, remote=remote, error=error)
    # 對方有新的、這台還沒改過：背景分析先停。不停的話它會先改動這台，好好的更新變成衝突，還多花一次額度
    config.sync_hold = state in ("remote_newer", "downloading") and (remote or {}).get("id") != _dismissed


def _local_empty() -> bool:
    from app.api.v1.backup import _counts
    c = _counts(_db_path())
    return not c["notes"] and not c["drafts"]


def _evaluate(folder: Path) -> tuple[str, dict | None]:
    if not folder.is_dir():
        # 不自己建：雲端磁碟沒掛上時建出來的是假的空資料夾
        raise SyncError("找不到同步資料夾。確認雲端程式有開著，或重新選一次資料夾。")
    snaps = read_snapshots(folder)
    state, remote = decide(snaps, load_state(), live.get(), _local_empty())
    if remote and not zip_ready(folder, remote):
        return "downloading", remote
    return state, remote


async def _refresh() -> str:
    folder = sync_folder()
    if folder is None:
        _set("off")
        return "off"
    try:
        state, remote = await asyncio.wait_for(asyncio.to_thread(_evaluate, folder), _FOLDER_TIMEOUT)
        _set(state, remote)
    except asyncio.TimeoutError:
        _set("error", error="同步資料夾沒有回應。確認雲端程式有開著。")
    except (SyncError, OSError, sqlite3.Error) as exc:
        logger.warning("[sync] 檢查失敗：%s", exc)
        _set("error", error=str(exc) if isinstance(exc, SyncError) else f"讀不到同步資料夾：{exc}")
    return _status["state"]


async def _push(replaces: list[dict]) -> None:
    from app.api.v1.backup import _lock as library_lock
    folder = sync_folder()
    if folder is None:
        return
    _status["busy"] = "pushing"
    try:
        async with library_lock:
            expected = {s["id"] for s in heads(await asyncio.to_thread(read_snapshots, folder))}
            await asyncio.to_thread(write_snapshot, folder, replaces, expected)
        _set("synced")
    except (SyncError, OSError, sqlite3.Error) as exc:
        logger.warning("[sync] 寫出失敗：%s", exc)
        _set("error", error=str(exc) if isinstance(exc, SyncError) else f"寫不進同步資料夾：{exc}")
    finally:
        _status["busy"] = None


async def sync_now(force: bool = True) -> dict:
    """比對一次；只有這台改過才寫出。force=False 時照間隔節流。"""
    async with _op_lock:
        if await _refresh() == "local_changed":
            last = float(load_state().get("last_push_at") or 0)
            if force or time.time() - last >= PUSH_INTERVAL_SECONDS:
                await _push([])
        return status()


async def resolve(action: str, remote_id: str) -> dict:
    """使用者對「對方有新版／衝突」的決定：load＝用對方的，keep_local＝用這台的。"""
    global _dismissed
    async with _op_lock:
        state = await _refresh()
        remote = _status["remote"]
        if state not in ("remote_newer", "conflict", "downloading") or not remote or remote["id"] != remote_id:
            raise SyncError("同步資料夾剛剛有變化，請看一下最新狀態再選。")
        folder = sync_folder()
        others = [s for s in heads(await asyncio.to_thread(read_snapshots, folder)) if s["id"] != remote_id]
        if action == "keep_local":
            await _push([*others, remote])
            if _status["state"] == "error":
                raise SyncError(_status["error"])
            return status()
        if state == "downloading":
            raise SyncError("另一台的版本還沒傳完，等雲端程式同步好再載入。")

        from app.api.v1.backup import _lock as library_lock
        _status["busy"] = "loading"
        try:
            async with library_lock:
                loaded = await load_snapshot(folder, remote, others, keep_local_copy=state == "conflict")
        except (OSError, sqlite3.Error) as exc:
            raise SyncError(f"沒有載入成功：{exc}") from exc
        finally:
            _status["busy"] = None
        _dismissed = None
        _set("synced")
        return {**status(), "loaded": loaded}


async def dismiss() -> dict:
    """先不處理：放背景分析繼續跑，同一份不再跳出來問（設定頁還是看得到）。"""
    global _dismissed
    if _status["remote"]:
        _dismissed = _status["remote"]["id"]
        _set(_status["state"], _status["remote"], _status["error"])
    return status()


def _prepare_folder(raw: str) -> Path:
    chosen = Path(raw.strip().strip('"')).expanduser()
    if not raw.strip() or not chosen.is_absolute():
        raise SyncError("請給完整的資料夾路徑。")
    if not chosen.is_dir():
        raise SyncError("找不到這個資料夾。")
    folder = chosen if chosen.name == FOLDER_NAME else chosen / FOLDER_NAME
    data_dir = Path(get_paths()["data_dir"]).resolve()
    if folder.resolve() == data_dir or data_dir in folder.resolve().parents:
        raise SyncError("不能選筍記自己放資料庫的資料夾，請選雲端同步的資料夾。")
    try:
        folder.mkdir(exist_ok=True)
        probe = folder / f".write-test-{uuid.uuid4().hex}"
        probe.write_text("ok")
        probe.unlink()
    except OSError as exc:
        raise SyncError(f"這個資料夾寫不進去：{exc}") from exc
    return folder


async def enable(raw: str) -> dict:
    global _dismissed
    folder = await asyncio.to_thread(_prepare_folder, raw)
    async with _op_lock:
        await asyncio.to_thread(update_config, sync_folder=str(folder))
        _dismissed = None
        state = await _refresh()
    if state == "local_changed":
        _spawn(sync_now())       # 第一份要寫幾十秒，不讓畫面等
        _status["busy"] = "pushing"
    return status()


async def disable() -> dict:
    """只停止同步。資料夾裡的快照不刪，別台電腦可能還在用。"""
    async with _op_lock:
        await asyncio.to_thread(update_config, sync_folder=None)
        live.close()
        _set("off")
    return status()


def status() -> dict:
    folder = sync_folder()
    st = load_state()
    remote = _status["remote"]
    return {
        "enabled": folder is not None,
        "folder": str(folder) if folder else None,
        "state": _status["state"] if folder else "off",
        "busy": _status["busy"],
        "error": _status["error"],
        "prompt": bool(remote) and _status["state"] in ("remote_newer", "conflict") and remote["id"] != _dismissed,
        "first_time": not st.get("base_id"),
        "last_push_at": st.get("last_push_at"),
        "last_load_at": st.get("last_load_at"),
        "remote": {k: remote.get(k) for k in ("id", "device_name", "created_at", "notes", "drafts")} if remote else None,
    }


_spawned: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _spawned.add(t)
    t.add_done_callback(_spawned.discard)


async def _loop() -> None:
    while True:
        await asyncio.sleep(POLL_SECONDS)
        try:
            if sync_folder() is not None:
                await sync_now(force=False)
        except Exception:
            logger.exception("[sync] 背景檢查出錯")


async def start() -> None:
    """啟動時先比對一次，要在 worker 起跑前：對方有新版的話，背景分析不能先動這台的庫。"""
    global _task
    if sync_folder() is not None:
        async with _op_lock:
            await _refresh()
    if _task is None:
        _task = asyncio.create_task(_loop(), name="library-sync")
