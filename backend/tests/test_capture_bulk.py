"""
/api/v1/notes/bulk（Chrome 剪藏外掛離線佇列沖出）分類計數 smoke test。

不需 DB、不需 LLM：用假 session + monkeypatch 掉 ingest_note，
只驗端點自己的邏輯——裸網址/空字串預過濾、created/duplicate/skipped 計數、
單則丟例外不炸整批。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_capture_bulk.py -q`
"""
import asyncio
import types

import app.services.ingestion.ingest as ingest_mod
from app.api.v1.notes import create_notes_bulk
from app.schemas.note import NoteBulkCreate, NoteCreate


class _FakeSession:
    """只需要 commit / rollback；bulk 端點不呼叫 execute。"""
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def _outcome(status):
    return types.SimpleNamespace(status=status, note_id="00000000-0000-0000-0000-000000000000")


def test_bulk_classifies_and_counts(monkeypatch):
    async def fake_ingest(db, *, raw_content, **kwargs):
        if "重複" in raw_content:
            return _outcome("duplicate")
        if "清空" in raw_content:
            return _outcome("skipped")
        if raw_content == "boom":
            raise RuntimeError("ingest 爆炸")
        return _outcome("created")

    monkeypatch.setattr(ingest_mod, "ingest_note", fake_ingest)

    body = NoteBulkCreate(items=[
        NoteCreate(raw_content="正常的一段筆記內容"),        # created
        NoteCreate(raw_content="http://example.com/a"),       # 裸網址 → 預過濾 skipped
        NoteCreate(raw_content="   "),                        # 空白 → 預過濾 skipped
        NoteCreate(raw_content="這是重複內容"),               # duplicate
        NoteCreate(raw_content="清空後為空"),                 # ingest 回 skipped
        NoteCreate(raw_content="boom"),                       # 例外 → skipped，不炸整批
    ])

    db = _FakeSession()
    resp = asyncio.run(create_notes_bulk(body, db))

    assert resp.total == 6
    assert resp.created == 1
    assert resp.duplicate == 1
    assert resp.skipped == 4
    assert db.commits == 1          # 只有 created 那則 commit


def test_bulk_empty_items():
    db = _FakeSession()
    resp = asyncio.run(create_notes_bulk(NoteBulkCreate(items=[]), db))
    assert (resp.total, resp.created, resp.duplicate, resp.skipped) == (0, 0, 0, 0)
