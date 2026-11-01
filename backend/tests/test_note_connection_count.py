"""
GET /notes/{id} 的 connection_count 要跟清單一致的 smoke test。

詳情視窗頂端寫「連結 N 則」，往下列相關筆記；以前單篇端點沒數連結、永遠回 0，
清單卻顯示 7（2026-11-02 截 README 時發現）。用真 SQLite 暫存檔，不需外部服務、不需 LLM。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_note_connection_count.py -q`
"""
import asyncio
import uuid

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def _make_session(tmp_path):
    from app.db.session import Base
    from app.db.vector_sqlite import setup_sqlite_connection
    from app import models  # noqa: F401 — register all tables

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 't.db').as_posix()}")
    event.listen(engine.sync_engine, "connect", setup_sqlite_connection)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _note(**kw):
    from app.models.note import Note
    defaults = dict(id=str(uuid.uuid4()), raw_content="x", status="ready", text_cleaned=True)
    defaults.update(kw)
    return Note(**defaults)


def _conn(src, tgt):
    from app.models.connection import Connection
    return Connection(source_note_id=src, target_note_id=tgt,
                      connection_type="semantic", strength=0.7, explanation="")


def test_get_note_counts_connections_both_directions(tmp_path):
    from app.api.v1.notes import get_note, list_notes

    Session = _make_session(tmp_path)
    a, b, c, lonely = _note(), _note(), _note(), _note()

    async def run():
        async with Session() as db:
            db.add_all([a, b, c, lonely])
            await db.flush()
            # a 當 source 一條、當 target 一條 → 2
            db.add_all([_conn(a.id, b.id), _conn(c.id, a.id)])
            await db.commit()

            detail = await get_note(a.id, db)
            assert detail.connection_count == 2
            assert (await get_note(b.id, db)).connection_count == 1
            assert (await get_note(lonely.id, db)).connection_count == 0

            # 清單與詳情同一套算法
            # 直接呼叫時 Query() 預設值不會被 FastAPI 解開，參數要給齊
            listed = await list_notes(page=1, size=50, status=None, tag=None, tag_id=None,
                                      exclude_status=None, include_tags=False,
                                      connectivity=None, db=db)
            by_id = {str(n.id): n.connection_count for n in listed.items}  # NoteOut.id 是 UUID
            assert by_id[a.id] == detail.connection_count

    asyncio.run(run())
