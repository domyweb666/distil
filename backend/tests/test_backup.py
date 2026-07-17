"""backup.py 的純邏輯 smoke test：zip 驗證與解包，不碰 app DB、不碰 LLM。"""
import sqlite3
import zipfile

import pytest
from fastapi import HTTPException

from app.api.v1.backup import _validate_and_extract


def _make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, raw_content TEXT)")
    conn.execute("CREATE TABLE drafts (id TEXT PRIMARY KEY)")
    conn.execute("INSERT INTO notes VALUES ('a', 'x'), ('b', 'y')")
    conn.commit()
    conn.close()


def test_valid_backup_zip(tmp_path):
    db = tmp_path / "src.db"
    _make_db(db)
    zip_path = tmp_path / "backup.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(db, "ainote.db")
        zf.writestr("uploads/sub/file.txt", "hello")

    workdir = tmp_path / "work"
    workdir.mkdir()
    db_file, uploads_dir, counts = _validate_and_extract(zip_path, workdir)

    assert db_file.exists()
    assert counts == {"notes": 2, "drafts": 0}
    assert uploads_dir is not None
    assert (uploads_dir / "sub" / "file.txt").read_text() == "hello"


def test_zip_without_db_rejected(tmp_path):
    zip_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("readme.txt", "not a backup")
    workdir = tmp_path / "work"
    workdir.mkdir()
    with pytest.raises(HTTPException) as ei:
        _validate_and_extract(zip_path, workdir)
    assert ei.value.status_code == 400


def test_non_sqlite_db_rejected(tmp_path):
    zip_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("ainote.db", "this is not sqlite at all, just text padding 12345")
    workdir = tmp_path / "work"
    workdir.mkdir()
    with pytest.raises(HTTPException) as ei:
        _validate_and_extract(zip_path, workdir)
    assert ei.value.status_code == 400


def test_not_a_zip_rejected(tmp_path):
    fake = tmp_path / "fake.zip"
    fake.write_bytes(b"garbage")
    workdir = tmp_path / "work"
    workdir.mkdir()
    with pytest.raises(HTTPException) as ei:
        _validate_and_extract(fake, workdir)
    assert ei.value.status_code == 400


def test_zip_slip_entry_skipped(tmp_path):
    db = tmp_path / "src.db"
    _make_db(db)
    zip_path = tmp_path / "backup.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(db, "ainote.db")
        zf.writestr("uploads/../evil.txt", "escape attempt")
    workdir = tmp_path / "work"
    workdir.mkdir()
    _, uploads_dir, _ = _validate_and_extract(zip_path, workdir)
    assert uploads_dir is None  # 唯一的 uploads 項目被擋掉，沒有任何檔案被解出
    assert not (workdir / "evil.txt").exists()
    assert not (tmp_path / "evil.txt").exists()
