"""
Smoke test：自動生成「各自就緒就跑」（2026-07-17 拆掉全域閘門）。

回歸情境：過去 run_auto_generation 是三階段全域閘門——分析要等「全部」配對的
文章追平、綜述要等文章＋分析全部追平。221 個配對、每輪 5 篇的速度下，
使用者看了四十幾輪全是文章，分析與綜述一篇都沒有。

修正後同一輪三型並行：
  - 分析按「配對自己有文章」就補，不等其他配對
  - 綜述按「領域自己完工（文章齊、真實 gap/contradiction 齊）」就合，
    未完工領域進 exclude，避免早合馬上過期重燒

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_auto_generation_interleave.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.tasks import leiden_draft as ld
from app.workers.tasks import domain_synthesis as ds


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _patch_state(monkeypatch, cov_rows, pair_notes, covered_ids):
    """DB 層 monkeypatch：配對覆蓋率列＋配對筆記＋各分析型別已覆蓋的筆記。"""
    async def fake_cov_rows(db, min_notes):
        return cov_rows

    async def fake_note_map(db, min_notes):
        return pair_notes

    async def fake_metaless(db, draft_type):
        return set()

    async def fake_covered(db, draft_type):
        return set(covered_ids)

    monkeypatch.setattr(ld, "_pair_coverage_rows", fake_cov_rows)
    monkeypatch.setattr(ld, "_pair_note_map", fake_note_map)
    monkeypatch.setattr(ld, "_metaless_markers", fake_metaless)
    monkeypatch.setattr(ld, "_covered_note_ids", fake_covered)
    monkeypatch.setattr(ld, "AsyncSessionLocal", lambda: _FakeSession())


@pytest.mark.asyncio
async def test_articles_analyses_and_compilations_interleave(monkeypatch):
    """同一輪：缺文章的配對生文章、有文章的配對補分析、完工領域合綜述。"""
    # 領域 0 還缺文章；領域 2 有文章、缺分析；領域 4 文章齊、分析齊（可合綜述）
    b_ids = [f"b{i}" for i in range(30)]
    c_ids = [f"c{i}" for i in range(30)]
    _patch_state(
        monkeypatch,
        cov_rows=[(0, 1, 20, 0), (2, 3, 15, 15), (4, 5, 12, 12)],
        pair_notes={(2, 3): b_ids, (4, 5): c_ids},
        covered_ids=c_ids,  # 三型分析都已覆蓋領域 4 的筆記
    )

    made = {"articles": 0, "analyses": 0, "compilations": 0}
    seen_exclude: list[set] = []

    async def fake_article(d, s, dry_run=True, chain=True):
        made["articles"] += 1
        return {"generated": True, "articles": 1}

    async def fake_backfill(d, s, missing):
        assert (d, s) == (2, 3)  # 只有「自己有文章」的配對會被補分析
        made["analyses"] += 1
        return {"generated": sorted(missing & {"gap", "contradiction"})}

    async def fake_pick(exclude=None):
        seen_exclude.append(set(exclude or ()))
        return 4 if not seen_exclude[:-1] else None  # 第一次回領域 4，之後沒了

    async def fake_compile(d_idx, dry_run=True):
        assert d_idx == 4
        made["compilations"] += 1
        return {"generated": True}

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_article)
    monkeypatch.setattr(ld, "backfill_analyses_for_pair", fake_backfill)
    monkeypatch.setattr(ds, "pick_next_domain", fake_pick)
    monkeypatch.setattr(ds, "generate_compilation_for_domain", fake_compile)

    result = await ld.run_auto_generation(article_limit=2, analysis_limit=2, compilation_limit=1)

    # 三型同輪並行：過去這一輪只會有文章，分析與綜述都是 0
    assert result["articles_made"] == 1
    assert result["analyses_made"] == 2
    assert result["compilations_made"] == 1
    # 未完工領域（0 缺文章、2 缺真實分析）被排除；完工的領域 4 不在排除名單
    assert seen_exclude and seen_exclude[0] == {0, 2}


@pytest.mark.asyncio
async def test_compilation_skips_domains_still_growing(monkeypatch):
    """所有領域都還在長（缺文章或缺真實分析）→ 綜述一篇都不合，不早燒。"""
    b_ids = [f"b{i}" for i in range(30)]
    _patch_state(
        monkeypatch,
        cov_rows=[(0, 1, 20, 0), (2, 3, 15, 15)],
        pair_notes={(2, 3): b_ids},
        covered_ids=[],
    )

    async def fake_article(d, s, dry_run=True, chain=True):
        return {"generated": True, "articles": 1}

    async def fake_backfill(d, s, missing):
        return {"generated": ["gap"]}

    picked: list[set] = []

    async def fake_pick(exclude=None):
        picked.append(set(exclude or ()))
        return None  # 排除後沒有可合的領域

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_article)
    monkeypatch.setattr(ld, "backfill_analyses_for_pair", fake_backfill)
    monkeypatch.setattr(ds, "pick_next_domain", fake_pick)

    result = await ld.run_auto_generation(article_limit=1, analysis_limit=1, compilation_limit=1)

    assert result["compilations_made"] == 0
    assert picked and picked[0] == {0, 2}


def test_pick_next_domain_respects_exclude():
    """pick_next_domain 的 exclude：被排除的領域即使最成熟也不選。"""
    import asyncio

    async def run():
        async def fake_status():
            return [
                {"domain_idx": 1, "eligible": True, "compilation_draft_id": None,
                 "is_stale": False, "article_count": 9},
                {"domain_idx": 2, "eligible": True, "compilation_draft_id": None,
                 "is_stale": False, "article_count": 5},
            ]

        import unittest.mock as mock
        with mock.patch.object(ds, "compilation_status", fake_status):
            assert await ds.pick_next_domain() == 1
            assert await ds.pick_next_domain(exclude={1}) == 2
            assert await ds.pick_next_domain(exclude={1, 2}) is None

    asyncio.get_event_loop_policy().new_event_loop().run_until_complete(run())
