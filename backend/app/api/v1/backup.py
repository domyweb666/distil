"""整庫備份與還原。

匯出：用 SQLite backup API 對運行中的 ainote.db 拍一致性快照，連同 uploads/
打包成單一 zip，讓使用者存到隨身碟或雲端資料夾。
匯入：驗證 zip 裡的資料庫（header + quick_check + notes 表）後，先把現況
留存為 ainote.pre-import.db，再用 backup API 把備份內容灌回同一個檔案——
不做檔案 swap，避開 Windows 檔案鎖與連線池握著舊檔的問題。匯入期間暫停
背景 worker（processing_paused），完成後重跑 init_db 兜齊 schema 差異。
"""
import asyncio
import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.config import get_paths, load_config, update_config

logger = logging.getLogger(__name__)

router = APIRouter()

# 匯出與匯入都是整庫級操作，同一時間只准一個在跑
_lock = asyncio.Lock()

_SQLITE_HEADER = b"SQLite format 3\x00"
_BACKUP_FORMAT = 1
_SETTLE_SECONDS = 3.0      # 設暫停旗標後，等背景 worker 收尾的時間


def _live_db_path() -> Path:
    return Path(get_paths()["data_dir"]) / "ainote.db"


def _sqlite_snapshot(src_path: Path, dest_path: Path) -> None:
    """對 src 拍一致性快照到 dest（即使 src 正被其他連線寫入也安全）。"""
    src = sqlite3.connect(src_path, timeout=60)
    dst = sqlite3.connect(dest_path, timeout=60)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()


def _counts(db_path: Path) -> dict:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        out = {}
        for table in ("notes", "drafts"):
            try:
                out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.Error:
                out[table] = 0
        return out
    finally:
        conn.close()


# ── 匯出 ─────────────────────────────────────────────────────────


def _build_export_zip() -> Path:
    db_path = _live_db_path()
    if not db_path.exists():
        raise HTTPException(status_code=404, detail="找不到資料庫檔案，沒有可匯出的內容")

    paths = get_paths()
    uploads_dir = Path(paths["uploads_dir"])
    tmpdir = Path(tempfile.mkdtemp(prefix="distil-export-"))
    try:
        snap = tmpdir / "ainote.db"
        _sqlite_snapshot(db_path, snap)
        counts = _counts(snap)

        manifest = {
            "app": "distil",
            "format": _BACKUP_FORMAT,
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "notes": counts["notes"],
            "drafts": counts["drafts"],
        }
        zip_path = tmpdir / f"distil-backup-{datetime.now():%Y%m%d-%H%M}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(snap, "ainote.db")
            if uploads_dir.exists():
                for f in uploads_dir.rglob("*"):
                    if f.is_file():
                        zf.write(f, "uploads/" + f.relative_to(uploads_dir).as_posix())
        snap.unlink()  # 快照已進 zip，先釋放這份磁碟空間再開始下載
        return zip_path
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


@router.get("/export")
async def export_backup():
    async with _lock:
        zip_path = await asyncio.to_thread(_build_export_zip)
    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename=zip_path.name,
        background=BackgroundTask(shutil.rmtree, zip_path.parent, ignore_errors=True),
    )


# ── 匯入 ─────────────────────────────────────────────────────────


def _validate_and_extract(zip_tmp: Path, workdir: Path) -> tuple[Path, Path | None, dict]:
    """驗證上傳的 zip，回傳 (解出的 db 路徑, 解出的 uploads 目錄或 None, 筆數)。"""
    try:
        zf = zipfile.ZipFile(zip_tmp)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="這不是有效的 zip 檔")

    with zf:
        names = zf.namelist()
        if "ainote.db" not in names:
            raise HTTPException(status_code=400, detail="zip 裡沒有 ainote.db，不是筍記的備份檔")

        restore_dir = workdir / "restore"
        restore_dir.mkdir()
        db_file = restore_dir / "ainote.db"
        with zf.open("ainote.db") as src, open(db_file, "wb") as out:
            shutil.copyfileobj(src, out)

        with open(db_file, "rb") as fh:
            if fh.read(16) != _SQLITE_HEADER:
                raise HTTPException(status_code=400, detail="備份檔裡的 ainote.db 不是 SQLite 資料庫")

        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
        try:
            check = conn.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise HTTPException(status_code=400, detail=f"備份的資料庫毀損（quick_check: {check[:120]}）")
            has_notes = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='notes'"
            ).fetchone()
            if not has_notes:
                raise HTTPException(status_code=400, detail="備份的資料庫裡沒有 notes 表，不是筍記的資料")
        finally:
            conn.close()

        counts = _counts(db_file)

        # uploads/：擋 zip slip（絕對路徑或 ..），只解 uploads/ 底下的檔案
        uploads_out: Path | None = None
        for name in names:
            if not name.startswith("uploads/") or name.endswith("/"):
                continue
            rel = Path(name[len("uploads/"):])
            if rel.is_absolute() or ".." in rel.parts:
                continue
            if uploads_out is None:
                uploads_out = restore_dir / "uploads"
            target = uploads_out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)

    return db_file, uploads_out, counts


def _restore(db_file: Path, uploads_src: Path | None, backup_name: str = "ainote.pre-import.db") -> None:
    paths = get_paths()
    live_db = _live_db_path()
    live_uploads = Path(paths["uploads_dir"])
    data_dir = Path(paths["data_dir"])

    # 現況留存：匯入出錯時把這個檔改名回 ainote.db 就能救回
    if live_db.exists():
        _sqlite_snapshot(live_db, data_dir / backup_name)

    # 灌回同一個檔案（不 swap），既有連線池下一筆交易就會讀到新內容
    _sqlite_snapshot(db_file, live_db)

    # 整庫灌回會讓 -wal 膨脹到跟資料庫一樣大，立刻 checkpoint 收掉
    conn = sqlite3.connect(live_db, timeout=60)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()

    # uploads 同樣先留存再覆蓋
    pre_import_uploads = data_dir / "uploads.pre-import"
    shutil.rmtree(pre_import_uploads, ignore_errors=True)
    if live_uploads.exists():
        shutil.move(str(live_uploads), str(pre_import_uploads))
    live_uploads.mkdir(parents=True, exist_ok=True)
    if uploads_src is not None:
        for f in uploads_src.rglob("*"):
            if f.is_file():
                target = live_uploads / f.relative_to(uploads_src)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)


async def restore_library(db_file: Path, uploads_src: Path | None,
                          backup_name: str = "ainote.pre-import.db") -> None:
    """把驗證過的資料庫灌進現用的庫（備份匯入與同步資料夾共用）。呼叫端要先拿 _lock。"""
    # 暫停背景 worker，避免還原期間有人寫庫。worker 每輪迴圈讀一次
    # 旗標（config 快取最多 10 秒），先等一下讓在途工作收尾。
    from app.db.session import init_db
    from app.services.ai import embedding_switch
    prev_paused = bool(load_config().get("processing_paused", False))
    await asyncio.to_thread(update_config, processing_paused=True)
    try:
        # 等算到一半的向量寫完才動庫，引擎定案後才放行，免得舊維度寫進新庫
        async with embedding_switch.library_replacement():
            try:
                await asyncio.sleep(_SETTLE_SECONDS)
                await asyncio.to_thread(_restore, db_file, uploads_src, backup_name)
            finally:
                # 還原在 uploads 那段失敗時資料庫已經換了，所以失敗也要跑。
                # 備份可能來自舊版：重跑 init_db 兜齊缺的欄位與索引（本身冪等）
                await init_db()
                # 備份可能用另一個語意引擎：以灌回來的向量為準
                await embedding_switch.sync_provider_with_library()
    finally:
        await asyncio.to_thread(update_config, processing_paused=prev_paused)


@router.post("/import")
async def import_backup(file: UploadFile = File(...)):
    async with _lock:
        workdir = Path(tempfile.mkdtemp(prefix="distil-import-"))
        try:
            zip_tmp = workdir / "upload.zip"
            with open(zip_tmp, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    await asyncio.to_thread(out.write, chunk)

            db_file, uploads_src, counts = await asyncio.to_thread(
                _validate_and_extract, zip_tmp, workdir
            )

            await restore_library(db_file, uploads_src)

            logger.info("[backup] 匯入完成：notes=%s drafts=%s", counts["notes"], counts["drafts"])
            return {"ok": True, "notes": counts["notes"], "drafts": counts["drafts"]}
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
