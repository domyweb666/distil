"""SQLite + sqlite-vec 遷移的整合測試（真 SQLite 檔，不需外部服務）。

Postgres → SQLite 改寫的安全網，蓋住四塊重災區：
1. Vector 型別 roundtrip + ORM .cosine_distance() 查詢（vector_search）
2. json_each 覆蓋率 SQL（leiden_draft._pair_coverage_rows / leiden._MAP_SQL）
3. similarity()/greatest() 註冊函式 + expanding IN（keyword_search）
4. UPDATE...RETURNING 原子認領（queue_manager._pick_one_pending）
"""
import asyncio
import uuid

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def _make_test_engine(tmp_path):
    from app.db.session import Base
    from app.db.vector_sqlite import setup_sqlite_connection
    from app import models  # noqa: F401 — register all tables

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 't.db').as_posix()}")
    event.listen(engine.sync_engine, "connect", setup_sqlite_connection)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _note(**kw):
    from app.models.note import Note
    defaults = dict(id=str(uuid.uuid4()), raw_content="x", status="ready", text_cleaned=True)
    defaults.update(kw)
    return Note(**defaults)


def test_vector_roundtrip_and_cosine_query(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.services.vector_search import find_similar_notes

    async def run():
        async with factory() as db:
            db.add(_note(id="a", embedding=[1.0, 0.0, 0.0, 0.0], summary="同向"))
            db.add(_note(id="b", embedding=[0.9, 0.1, 0.0, 0.0], summary="近似"))
            db.add(_note(id="c", embedding=[0.0, 0.0, 1.0, 0.0], summary="正交"))
            db.add(_note(id="d", embedding=None, summary="無向量"))
            await db.commit()

            # roundtrip：讀回來還是 list[float]
            from app.models.note import Note
            got = await db.get(Note, "a")
            assert got.embedding == pytest.approx([1.0, 0.0, 0.0, 0.0])

            # 以 a 的向量查相似：b 應命中且排最前，c（正交）被門檻擋掉，d 不炸
            hits = await find_similar_notes(db, [1.0, 0.0, 0.0, 0.0], exclude_id="a",
                                            threshold=0.55, top_k=5)
            ids = [h["id"] for h in hits]
            assert ids[0] == "b"
            assert "c" not in ids and "a" not in ids
            assert hits[0]["similarity"] > 0.95
        await engine.dispose()

    asyncio.run(run())


def test_pair_coverage_and_map_sql(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.models.leiden import LeidenAssignment
    from app.models.draft import Draft
    from app.workers.tasks.leiden_draft import _pair_coverage_rows
    from app.api.v1.leiden import _MAP_SQL

    async def run():
        async with factory() as db:
            for nid in ("n1", "n2", "n3"):
                db.add(_note(id=nid))
                db.add(LeidenAssignment(note_id=nid, domain_idx=0, subtopic_idx=1))
            # n1、n2 已被一篇 Leiden article 覆蓋；另一篇 meta 無 note_ids（不得誤算）
            db.add(Draft(id=str(uuid.uuid4()), cluster_id=None, draft_type="article",
                         title="t", content="c", meta={"note_ids": ["n1", "n2"]}))
            db.add(Draft(id=str(uuid.uuid4()), cluster_id=None, draft_type="article",
                         title="t2", content="c", meta={"other": 1}))
            await db.commit()

            rows = await _pair_coverage_rows(db, min_notes=1)
            assert rows == [(0, 1, 3, 2)]  # 3 筆、蓋掉 2 筆

            map_rows = (await db.execute(text(_MAP_SQL))).all()
            assert len(map_rows) == 1
            d, s, _sub, _dom, total, cov = map_rows[0]
            assert (int(d), int(s), int(total), int(cov)) == (0, 1, 3, 2)
        await engine.dispose()

    asyncio.run(run())


def test_keyword_similarity_search(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.services.keyword_search import find_notes_by_keyword

    async def run():
        async with factory() as db:
            db.add(_note(id="k1", title="原子習慣讀書筆記", summary="行為改變的複利"))
            db.add(_note(id="k2", title="完全無關的主題", summary="別的內容"))
            await db.commit()

            # 註冊函式煙霧測試
            assert (await db.execute(text("SELECT greatest(1.0, 2.0, NULL)"))).scalar() == 2.0
            sim = (await db.execute(
                text("SELECT similarity('原子習慣讀書筆記', '原子習慣')"))).scalar()
            assert sim > 0.2

            hits = await find_notes_by_keyword(db, "原子習慣", top_k=5, threshold=0.1)
            assert [h["id"] for h in hits] == ["k1"]
            assert hits[0]["kw_score"] > 0.1
        await engine.dispose()

    asyncio.run(run())


def test_pick_one_pending_claims_atomically(tmp_path, monkeypatch):
    engine, factory = _make_test_engine(tmp_path)
    import app.db.session as session_mod
    from app.workers.queue_manager import _pick_one_pending

    monkeypatch.setattr(session_mod, "AsyncSessionLocal", factory)

    async def run():
        async with factory() as db:
            db.add(_note(id="p1", status="pending", created_at="2026-01-01T00:00:00"))
            db.add(_note(id="p2", status="pending", created_at="2026-01-02T00:00:00"))
            db.add(_note(id="p3", status="pending", text_cleaned=False))  # 未清理不得認領
            await db.commit()

        first = await _pick_one_pending()
        second = await _pick_one_pending()
        third = await _pick_one_pending()
        assert first == "p1" and second == "p2"  # 依 created_at、不重複
        assert third is None                      # p3 text_cleaned=False 擋下

        async with factory() as db:
            statuses = (await db.execute(
                text("SELECT id, status FROM notes ORDER BY id"))).all()
            assert dict(statuses)["p1"] == "processing"
        await engine.dispose()

    asyncio.run(run())


def test_fetch_pair_notes_orders_by_centroid(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.models.leiden import LeidenAssignment
    from app.workers.tasks.leiden_draft import _fetch_pair_notes

    async def run():
        async with factory() as db:
            # 質心 ≈ [1,0]；f2 離質心最近、f1 次之、f3 無 embedding 排最後
            db.add(_note(id="f1", embedding=[1.0, 0.4, 0.0, 0.0]))
            db.add(_note(id="f2", embedding=[1.0, 0.1, 0.0, 0.0]))
            db.add(_note(id="f3", embedding=None))
            for nid in ("f1", "f2", "f3"):
                db.add(LeidenAssignment(note_id=nid, domain_idx=2, subtopic_idx=0))
            await db.commit()

            notes = await _fetch_pair_notes(db, 2, 0)
            ids = [str(n.id) for n in notes]
            assert ids[-1] == "f3"          # 無 embedding 排最後
            assert set(ids[:2]) == {"f1", "f2"}
        await engine.dispose()

    asyncio.run(run())
