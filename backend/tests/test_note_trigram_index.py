"""Trigram 側表（關鍵字相似度索引）的整合測試。真 SQLite 檔，不需外部服務。

重點是「新舊算出來一樣」：舊的 similarity() UDF 當標準答案，側表版的分數、
門檻過濾後的集合、Ctrl+K 排序都要對得上。另外蓋住維護、刪除、啟動同步。
跑法： cd backend && .venv/Scripts/python -X utf8 -m pytest tests/test_note_trigram_index.py -q
"""
import asyncio
import random
import uuid

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.vector_sqlite import _trigrams


def _make_test_engine(tmp_path):
    from app.db.session import Base
    from app.db.vector_sqlite import setup_sqlite_connection
    from app import models  # noqa: F401 — register all tables + Note 的 ORM 事件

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


async def _raw_insert(db, nid, title, summary, status="ready"):
    """繞過 ORM 事件直接塞一則筆記（模擬寫入點漏掉維護）。"""
    await db.execute(
        text(
            "INSERT INTO notes (id, raw_content, title, summary, status, text_cleaned, source_type,"
            " concept_count, abstract_weight, word_count, created_at, updated_at)"
            " VALUES (:id, 'x', :t, :s, :st, 1, 'text', 0, 0, 0, '2026-01-01', '2026-01-01')"
        ),
        {"id": nid, "t": title, "s": summary, "st": status},
    )


async def _index_rows(db, note_id):
    """回傳 (n_title, n_summary, {(tri, field), ...})；沒有 key 列回 None。"""
    k = (await db.execute(
        text("SELECT key, n_title, n_summary FROM note_trigram_keys WHERE note_id = :n"), {"n": note_id}
    )).first()
    if k is None:
        return None
    tris = (await db.execute(
        text("SELECT tri, field FROM note_trigrams WHERE key = :k"), {"k": k.key}
    )).all()
    return k.n_title, k.n_summary, {(t, f) for t, f in tris}


def _expected_rows(title, summary):
    tt, ts = _trigrams(title or ""), _trigrams(summary or "")
    return len(tt), len(ts), {(t, 0) for t in tt} | {(t, 1) for t in ts}


_ZH = "原子習慣複利行為改變系統目標身分認同刻意練習心流專注深度工作寫作閱讀筆記卡片盒連結知識管理投資風險報酬決策偏誤機率思考"
_EN = ["Atomic", "Habits", "Deep", "Work", "Thinking", "Fast", "and", "Slow", "Zettelkasten", "notes", "the", "of"]


def _corpus():
    """80 則中英混合筆記：含空 title、None summary、很短的 summary、重複片語。"""
    rng = random.Random(7)

    def zh(n):
        start = rng.randrange(0, len(_ZH))
        return (_ZH * 3)[start:start + n]

    def en(n):
        return " ".join(rng.choice(_EN) for _ in range(n))

    rows = []
    for i in range(80):
        kind = i % 8
        if kind == 0:
            title, summary = None, zh(30)
        elif kind == 1:
            title, summary = "", zh(3)
        elif kind == 2:
            title, summary = en(3), en(12)
        elif kind == 3:
            title, summary = f"{zh(6)} {en(2)}", f"{zh(20)}，{en(4)}。{zh(15)}"
        elif kind == 4:
            title, summary = zh(8), None
        elif kind == 5:
            title, summary = zh(2), zh(1)
        else:
            title, summary = zh(rng.randint(6, 16)), zh(rng.randint(30, 60))
        rows.append((f"n{i:03d}", title, summary))
    return rows


_QUERIES = [
    "習慣",                       # 2 字
    "知識管理",                   # 4 字
    "深度工作寫作閱讀",           # 8 字
    "Atomic Habits",              # 英文書名
    "thinking fast AND slow",     # 大小寫
    "投資",
    "完全不存在的詞彙喔",
]


def test_scores_match_udf(tmp_path, monkeypatch):
    """側表版與舊 UDF：每則分數相等（1e-9），門檻過濾後的集合相同。"""
    engine, factory = _make_test_engine(tmp_path)
    from app.services import note_trigram_index as idx
    from app.services.keyword_search import find_notes_by_keyword

    async def both(db, q, **kw):
        monkeypatch.setattr(idx, "_ready", False)
        old = await find_notes_by_keyword(db, q, **kw)
        monkeypatch.setattr(idx, "_ready", True)
        new = await find_notes_by_keyword(db, q, **kw)
        return old, new

    async def run():
        async with factory() as db:
            corpus = _corpus()
            for i, (nid, title, summary) in enumerate(corpus):
                status = "linking_pending" if i % 10 == 0 else ("junk" if i % 17 == 0 else "ready")
                db.add(_note(id=nid, title=title, summary=summary, status=status))
            await db.commit()

            # 整段 title+summary 當查詢（連結器的用法）也要一致
            queries = list(_QUERIES) + [
                " ".join(p for p in (t, s) if p) for _, t, s in corpus[:12]
            ]
            compared = 0
            for q in queries:
                # 門檻壓到幾乎 0：比對所有有共同 trigram 的筆記分數
                old, new = await both(db, q, threshold=1e-12, top_k=1000)
                old_s = {h["id"]: h["kw_score"] for h in old}
                new_s = {h["id"]: h["kw_score"] for h in new}
                assert set(old_s) == set(new_s), q
                for nid, s in old_s.items():
                    assert new_s[nid] == pytest.approx(s, abs=1e-9), (q, nid)
                compared += len(old_s)

                # 正式門檻：集合與排序都相同（兩邊同分都用 id 排）
                old, new = await both(db, q, threshold=0.12, top_k=10, exclude_id=corpus[0][0])
                assert [h["id"] for h in old] == [h["id"] for h in new], q
                assert [h["summary"] for h in old] == [h["summary"] for h in new]
            assert compared > 100  # 確定真的有比到東西

            # 空查詢、全空白：直接回空
            monkeypatch.setattr(idx, "_ready", True)
            assert await find_notes_by_keyword(db, "") == []
            assert await find_notes_by_keyword(db, "   ") == []
        await engine.dispose()

    asyncio.run(run())


def test_refresh_replaces_old_trigrams_and_skips_unchanged(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.models.note import Note
    from app.services.note_trigram_index import refresh_note_trigrams

    async def run():
        async with factory() as db:
            await _raw_insert(db, "m1", "原子習慣", "行為改變的複利")
            await db.commit()
            note = await db.get(Note, "m1")

            assert await _index_rows(db, "m1") is None
            assert await refresh_note_trigrams(db, note) is True
            await db.commit()
            assert await _index_rows(db, "m1") == _expected_rows("原子習慣", "行為改變的複利")

            # 同樣內容再 refresh：src_hash 生效，不重寫
            assert await refresh_note_trigrams(db, note) is False

            # 改 title（raw SQL，繞過事件）→ refresh → 舊 trigram 消失、新的出現、n_title 正確
            await db.execute(text("UPDATE notes SET title = 'Deep Work' WHERE id = 'm1'"))
            await db.commit()
            await db.refresh(note)
            assert await refresh_note_trigrams(db, note) is True
            await db.commit()
            n_title, n_summary, rows = await _index_rows(db, "m1")
            assert (n_title, n_summary, rows) == _expected_rows("Deep Work", "行為改變的複利")
            assert not any(f == 0 and "原" in t for t, f in rows)
        await engine.dispose()

    asyncio.run(run())


def test_orm_writes_keep_index_in_sync(tmp_path):
    """走 ORM 的新增與更新（worker、API 的寫法）不用另外呼叫，側表自動跟上。"""
    engine, factory = _make_test_engine(tmp_path)

    async def run():
        async with factory() as db:
            note = _note(id="o1", title=None, summary=None, status="pending")
            db.add(note)
            await db.commit()
            assert await _index_rows(db, "o1") == (0, 0, set())

            note.title, note.summary, note.status = "卡片盒筆記法", "連結勝過分類", "linking_pending"
            await db.commit()
            assert await _index_rows(db, "o1") == _expected_rows("卡片盒筆記法", "連結勝過分類")

            # 重新分析會清空 title/summary
            note.title, note.summary, note.status = None, None, "pending"
            await db.commit()
            assert await _index_rows(db, "o1") == (0, 0, set())
        await engine.dispose()

    asyncio.run(run())


def test_remove_leaves_no_residue(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.services.note_trigram_index import remove_note_trigrams

    async def run():
        async with factory() as db:
            for nid in ("d1", "d2", "d3"):
                db.add(_note(id=nid, title=f"刪除測試 {nid}", summary="會被刪掉的筆記"))
            await db.commit()

            await remove_note_trigrams(db, "d1")            # 單筆
            await remove_note_trigrams(db, ["d2", "nope"])  # 批次，含不存在的 id
            await db.execute(text("DELETE FROM notes WHERE id IN ('d1', 'd2')"))
            await db.commit()

            assert await _index_rows(db, "d1") is None
            assert await _index_rows(db, "d2") is None
            assert await _index_rows(db, "d3") is not None
            left = (await db.execute(text("SELECT COUNT(DISTINCT key) FROM note_trigrams"))).scalar()
            assert left == 1
        await engine.dispose()

    asyncio.run(run())


def test_startup_sync_fixes_stale_missing_and_orphan(tmp_path):
    engine, factory = _make_test_engine(tmp_path)
    from app.services.note_trigram_index import sync_all_note_trigrams

    async def run():
        async with factory() as db:
            db.add(_note(id="ok", title="沒問題的筆記", summary="內容一致"))
            db.add(_note(id="stale", title="舊標題", summary="舊摘要"))
            db.add(_note(id="orphan", title="即將消失", summary="筆記會被刪掉"))
            await db.commit()
            # 全部繞過 ORM：過期一則、缺一則、孤兒一則
            await db.execute(text("UPDATE notes SET title = '新標題 New Title' WHERE id = 'stale'"))
            await _raw_insert(db, "missing", "漏掉的筆記", "從來沒進過側表")
            await db.execute(text("DELETE FROM notes WHERE id = 'orphan'"))
            await db.commit()

            stats = await sync_all_note_trigrams(db)
            assert stats == {"refreshed": 2, "orphans_removed": 1, "notes": 3}

            assert await _index_rows(db, "ok") == _expected_rows("沒問題的筆記", "內容一致")
            assert await _index_rows(db, "stale") == _expected_rows("新標題 New Title", "舊摘要")
            assert await _index_rows(db, "missing") == _expected_rows("漏掉的筆記", "從來沒進過側表")
            assert await _index_rows(db, "orphan") is None
            keys = (await db.execute(text("SELECT COUNT(*) FROM note_trigram_keys"))).scalar()
            tri_keys = (await db.execute(text("SELECT COUNT(DISTINCT key) FROM note_trigrams"))).scalar()
            assert keys == 3 and tri_keys == 3

            # 再跑一次：什麼都不用做
            assert (await sync_all_note_trigrams(db))["refreshed"] == 0
        await engine.dispose()

    asyncio.run(run())


def test_ctrl_k_ranking_matches_udf(tmp_path):
    """Ctrl+K：只有 LIKE 命中、只有 trigram 命中、兩者都命中，排序和舊版一樣。"""
    engine, factory = _make_test_engine(tmp_path)
    from app.api.v1.search import _search_indexed, _search_udf

    async def run():
        async with factory() as db:
            # 兩者都命中：標題短、含查詢字串 → trigram 分數高 + 子字串加權
            db.add(_note(id="both", title="原子習慣", summary="讀書筆記", updated_at="2026-01-03"))
            # 只有 LIKE 命中：字串只出現在很長的內文，title/summary 無關
            db.add(_note(id="like_only", title="完全無關的主題", summary="別的內容",
                         raw_content="前言" * 50 + "原子習慣" + "後記" * 50, updated_at="2026-01-02"))
            # 只有 trigram 命中：共享詞首 trigram，但不含完整子字串
            db.add(_note(id="tri_only", title="atomic", summary="x", updated_at="2026-01-01"))
            # 同分兩則：照 updated_at 新的在前
            db.add(_note(id="tie_new", title="卡片盒", summary="s", updated_at="2026-02-02"))
            db.add(_note(id="tie_old", title="卡片盒", summary="s", updated_at="2026-02-01"))
            # 不是 ready 的不該出現
            db.add(_note(id="junk", title="原子習慣", summary="垃圾", status="junk"))
            # 雜訊
            for i, (_, t, s) in enumerate(_corpus()[:40]):
                db.add(_note(id=f"c{i:02d}", title=t, summary=s, updated_at=f"2025-01-{i % 28 + 1:02d}T{i:02d}"))
            await db.commit()

            got = [n.id for n in await _search_indexed(db, "原子習慣", 50)]
            assert got[0] == "both"
            assert "like_only" in got and "junk" not in got

            got = [n.id for n in await _search_indexed(db, "atomic habit", 10)]
            assert "tri_only" in got  # 不含完整子字串，只靠 trigram 分數進榜

            got = [n.id for n in await _search_indexed(db, "卡片盒", 10)]
            assert got[:2] == ["tie_new", "tie_old"]

            for q in _QUERIES + ["原子習慣", "atomic habit", "卡片盒", "x", " "]:
                for limit in (3, 10, 50):
                    old = [n.id for n in await _search_udf(db, q.strip(), limit)]
                    new = [n.id for n in await _search_indexed(db, q.strip(), limit)]
                    assert old == new, (q, limit)
        await engine.dispose()

    asyncio.run(run())
