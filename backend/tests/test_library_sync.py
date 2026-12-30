"""同步資料夾：用兩個假的家目錄模擬兩台電腦，共用一個資料夾。不碰真的 ~/.ainote、不碰 LLM。"""
import asyncio
import json
import sqlite3
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app import config
from app.api.v1 import backup
from app.services import cloud_folders, library_sync as ls


def _make_db(path: Path, notes=()):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE notes (id TEXT PRIMARY KEY, raw_content TEXT, embedding BLOB, content_hash TEXT);
        CREATE TABLE drafts (id TEXT PRIMARY KEY, title TEXT);
        CREATE TABLE integrations (id TEXT PRIMARY KEY, service TEXT, token TEXT);
        CREATE TABLE notifications (id TEXT PRIMARY KEY);
    """)
    conn.executemany("INSERT INTO notes (id, raw_content) VALUES (?, ?)", notes)
    conn.commit()
    conn.close()


class Machine:
    def __init__(self, root: Path, name: str, folder: Path, notes=()):
        self.home, self.name, self.folder, self.cfg = root / name, name, folder, {}
        self.data = self.home / "data"
        (self.data / "uploads").mkdir(parents=True)
        _make_db(self.data / "ainote.db", notes)

    def sql(self, q, *args):
        conn = sqlite3.connect(self.data / "ainote.db")
        try:
            rows = conn.execute(q, args).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def notes(self):
        return {r[0] for r in self.sql("SELECT id FROM notes")}

    def add(self, note_id):
        self.sql("INSERT INTO notes (id, raw_content) VALUES (?, ?)", note_id, f"內容 {note_id}")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """回傳 use(machine)：切到那台電腦（等於把 app 關掉、在另一台打開）。"""
    cloud = tmp_path / "Dropbox"
    cloud.mkdir()
    current = {}

    monkeypatch.setattr(ls, "get_paths", lambda: {"data_dir": current["m"].data, "uploads_dir": current["m"].data / "uploads"})
    monkeypatch.setattr(backup, "get_paths", lambda: {"data_dir": current["m"].data, "uploads_dir": current["m"].data / "uploads"})
    monkeypatch.setattr(ls, "get_setting", lambda k, d="": current["m"].cfg.get(k, d))

    def update(**kw):
        for k, v in kw.items():
            current["m"].cfg.pop(k, None) if v is None else current["m"].cfg.__setitem__(k, v)
    monkeypatch.setattr(ls, "update_config", update)
    monkeypatch.setattr(ls.platform, "node", lambda: current["m"].name)

    async def restore(db_file, uploads, name="ainote.pre-import.db"):
        backup._restore(db_file, uploads, name)
    monkeypatch.setattr(backup, "restore_library", restore)

    def use(m):
        ls.live.close()
        current["m"] = m
        monkeypatch.setattr(config, "_BOOTSTRAP_DIR", m.home)
        ls._status.update(state="off", remote=None, error=None, busy=None)
        ls._dismissed = None
        config.sync_hold = False
        return m

    def run(coro_fn):
        async def go():
            ls._op_lock = asyncio.Lock()
            backup._lock = asyncio.Lock()
            r = await coro_fn()
            if ls._spawned:
                await asyncio.gather(*ls._spawned)
            return r
        return asyncio.run(go())

    use.run, use.cloud, use.root = run, cloud, tmp_path
    yield use
    ls.live.close()
    config.sync_hold = False


def _pair(world, b_notes=()):
    a = Machine(world.root, "A", world.cloud, [("n1", "一")])
    b = Machine(world.root, "B", world.cloud, b_notes)
    world(a)
    world.run(lambda: ls.enable(str(world.cloud)))
    assert ls.status()["state"] == "synced"
    return a, b


def _open(world, m):
    """在這台打開 app：第一次先選資料夾，之後就是例行比對。"""
    world(m)
    if "sync_folder" in m.cfg:
        return world.run(ls.sync_now)
    return world.run(lambda: ls.enable(str(world.cloud)))


def _resolve(world, action):
    rid = ls.status()["remote"]["id"]
    return world.run(lambda: ls.resolve(action, rid))


def test_take_turns_round_trip(world):
    a, b = _pair(world)
    (a.data / "uploads" / "pic.txt").write_text("附件")
    a.add("n2")
    _open(world, a)

    s = _open(world, b)
    assert s["state"] == "remote_newer" and s["prompt"] and config.sync_hold
    _resolve(world, "load")
    assert b.notes() == {"n1", "n2"} and not config.sync_hold
    assert (b.data / "uploads" / "pic.txt").read_text() == "附件"
    assert _open(world, b)["state"] == "synced"      # 剛載入不算改過

    b.add("n3")
    _open(world, b)
    s = _open(world, a)
    assert s["state"] == "remote_newer"
    _resolve(world, "load")
    assert a.notes() == {"n1", "n2", "n3"}


def test_both_edited_asks_and_never_overwrites(world):
    a, b = _pair(world)
    _open(world, b)
    _resolve(world, "load")
    a.add("from-a")
    _open(world, a)
    b.add("from-b")
    before = {p.name for p in Path(b.cfg["sync_folder"]).iterdir()}
    s = _open(world, b)
    assert s["state"] == "conflict" and s["prompt"]
    assert {p.name for p in Path(b.cfg["sync_folder"]).iterdir()} == before

    # 用對方的：這台原本的另存一份，不會被之後的載入蓋掉
    r = _resolve(world, "load")
    assert b.notes() == {"n1", "from-a"}
    saved = sqlite3.connect(b.data / r["loaded"]["backup"])
    assert ("from-b",) in saved.execute("SELECT id FROM notes").fetchall()
    saved.close()
    assert _open(world, a)["state"] == "synced"


def test_conflict_keep_local_preserves_other_version(world):
    a, b = _pair(world, [("b1", "二")])
    s = _open(world, b)
    assert s["state"] == "conflict" and s["first_time"]
    loser = s["remote"]["id"]
    assert _resolve(world, "keep_local")["state"] == "synced"
    for i in range(4):
        b.add(f"more{i}")
        _open(world, b)
    folder = Path(b.cfg["sync_folder"])
    assert (folder / f"{loser}.zip").exists()
    assert len(list(folder.glob("*.zip"))) == ls.KEEP_SNAPSHOTS + 1

    assert _open(world, a)["state"] == "remote_newer"
    _resolve(world, "load")
    assert a.notes() == b.notes()


def test_two_offline_snapshots_conflict_then_converge(world):
    """兩台都離線寫了快照，連線後資料夾裡同時有兩份。"""
    a, b = _pair(world)
    _open(world, b)
    _resolve(world, "load")
    folder = Path(a.cfg["sync_folder"])
    a.add("from-a")
    _open(world, a)
    hidden = {p: p.read_bytes() for p in folder.iterdir()}
    a_id = ls.load_state()["base_id"]
    for ext in ("zip", "json"):
        (folder / f"{a_id}.{ext}").unlink()
    b.add("from-b")
    _open(world, b)
    for p, data in hidden.items():
        p.write_bytes(data)

    assert _open(world, b)["state"] == "conflict"
    assert _open(world, a)["state"] == "conflict"
    _resolve(world, "load")
    assert a.notes() == b.notes() == {"n1", "from-b"}
    assert _open(world, a)["state"] == "synced"
    assert _open(world, b)["state"] == "synced"


def test_waits_for_partial_upload(world):
    a, b = _pair(world)
    folder = Path(a.cfg["sync_folder"])
    z = next(folder.glob("*.zip"))
    full = z.read_bytes()
    z.write_bytes(full[:100])
    s = _open(world, b)
    assert s["state"] == "downloading" and not s["prompt"]
    with pytest.raises(ls.SyncError):
        _resolve(world, "load")
    z.write_bytes(bytes(len(full)))                 # 大小對、內容還沒到
    assert _open(world, b)["state"] == "remote_newer"
    with pytest.raises(ls.SyncError):
        _resolve(world, "load")
    assert b.notes() == set()
    z.write_bytes(full)
    _open(world, b)
    _resolve(world, "load")
    assert b.notes() == {"n1"}


def test_half_written_manifest_blocks_push(world):
    a, _ = _pair(world)
    folder = Path(a.cfg["sync_folder"])
    (folder / ("f" * 32 + ".json")).write_text('{"app": "sun')
    a.add("n9")
    assert _open(world, a)["state"] == "error"
    assert len(list(folder.glob("*.zip"))) == 1


def test_missing_folder_is_error_not_recreated(world):
    a, _ = _pair(world)
    folder = Path(a.cfg["sync_folder"])
    folder.rename(folder.with_name("moved"))
    a.add("n9")
    assert _open(world, a)["state"] == "error"
    assert not folder.exists()


def test_wiped_library_does_not_overwrite(world):
    a, _ = _pair(world)
    a.sql("DELETE FROM notes")
    assert _open(world, a)["state"] == "conflict"


def test_newer_format_stops(world):
    a, _ = _pair(world)
    f = next(Path(a.cfg["sync_folder"]).glob("*.json"))
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "format": 99}))
    assert "更新" in _open(world, a)["error"]


def test_tokens_stay_on_each_machine(world):
    a = Machine(world.root, "A", world.cloud, [("n1", "一")])
    b = Machine(world.root, "B", world.cloud)
    a.sql("INSERT INTO integrations VALUES ('1', 'notion', 'secret-token-of-a')")
    b.sql("INSERT INTO integrations VALUES ('2', 'readwise', 'token-of-b')")
    _open(world, a)
    with zipfile.ZipFile(next(Path(a.cfg["sync_folder"]).glob("*.zip"))) as zf:
        assert b"secret-token-of-a" not in zf.read("ainote.db")
    _open(world, b)
    _resolve(world, "load")
    assert b.notes() == {"n1"}
    assert b.sql("SELECT token FROM integrations") == [("token-of-b",)]
    assert a.sql("SELECT token FROM integrations") == [("secret-token-of-a",)]


def test_fingerprint_ignores_housekeeping(world):
    a, _ = _pair(world)
    a.sql("INSERT INTO notifications VALUES ('x')")
    a.sql("UPDATE notes SET embedding = x'00', content_hash = 'h'")
    a.sql("ALTER TABLE notes ADD COLUMN brand_new TEXT")
    assert _open(world, a)["state"] == "synced"
    a.sql("UPDATE notes SET raw_content = '改了'")
    world(a)
    assert world.run(lambda: ls.sync_now(force=False))["state"] == "local_changed"   # 還沒到間隔，先不寫


def test_dismiss_releases_workers_and_stops_asking(world):
    a, b = _pair(world)
    s = _open(world, b)
    assert config.sync_hold and s["prompt"]
    s = world.run(ls.dismiss)
    assert not config.sync_hold and not s["prompt"] and s["state"] == "remote_newer"


def test_stale_choice_rejected(world):
    a, b = _pair(world)
    _open(world, b)
    with pytest.raises(ls.SyncError):
        world.run(lambda: ls.resolve("load", "0" * 32))


def test_rejects_own_data_dir(world):
    a = world(Machine(world.root, "A", world.cloud))
    with pytest.raises(ls.SyncError):
        world.run(lambda: ls.enable(str(a.data)))


def test_detect_cloud_folders(tmp_path, monkeypatch):
    for v in ("APPDATA", "LOCALAPPDATA", "OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(cloud_folders, "_fixed_drives", lambda: [])
    custom = tmp_path / "elsewhere" / "Dropbox"
    custom.mkdir(parents=True)
    (tmp_path / ".dropbox").mkdir()
    (tmp_path / ".dropbox" / "info.json").write_text(json.dumps({"personal": {"path": str(custom)}}))
    (tmp_path / "我的雲端硬碟").mkdir()
    (tmp_path / "OneDrive").mkdir()
    (tmp_path / "Library" / "CloudStorage" / "GoogleDrive-x@y.z" / "My Drive").mkdir(parents=True)
    found = [(d["key"], d["path"]) for d in cloud_folders.detect(tmp_path)]
    assert ("dropbox", str(custom)) in found
    assert [k for k, _ in found].count("google") == 2
    assert "onedrive" in [k for k, _ in found] and "icloud" not in [k for k, _ in found]
