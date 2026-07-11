"""
Smoke test：Leiden 草稿的覆蓋率去重與分層抽樣（純邏輯，不需 DB / 不需 LLM）。

背景：marker 字串去重在 Leiden 重建後會雙向錯位（編號漂移）。新判準是
「這個生成單位的筆記是否已被既有草稿覆蓋」——不吃編號。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.tasks.leiden_draft import (
    COVERAGE_DONE_RATIO,
    _coverage,
    _pair_pending,
    _stratified_sample,
    _marker,
)


def test_coverage_basics():
    covered = {"a", "b", "c"}
    assert _coverage(["a", "b", "c"], covered) == 1.0
    assert _coverage(["a", "b", "x", "y"], covered) == 0.5
    assert _coverage([], covered) == 1.0  # 空單位視為已覆蓋（不會觸發生成）


def test_pair_pending_by_uncovered_count():
    # 判準＝未覆蓋筆記數 >= min_notes（比例制會把尾端缺塊永久擱淺）
    # 覆蓋 15%（舊 72/478 抽樣文章）→ 未覆蓋 406 → pending，切塊機制會補齊
    assert _pair_pending(478, 72, _marker(4, 3), metaless=set())
    # 覆蓋 100% → done
    assert not _pair_pending(20, 20, _marker(0, 1), metaless=set())
    # 尾端缺一整塊（80 則覆蓋 72、缺 8）→ 聚合覆蓋率 90% 但必須 pending
    assert _pair_pending(80, 72, _marker(1, 1), metaless=set(), min_notes=8)
    # 微幅成長（缺 7 < min_notes 8）→ done，不為小尾巴重生
    assert not _pair_pending(100, 93, _marker(1, 2), metaless=set(), min_notes=8)
    assert _pair_pending(100, 92, _marker(1, 3), metaless=set(), min_notes=8)


def test_pair_pending_metaless_marker_fallback():
    # 沒有 meta 的舊草稿：marker 命中就視為已生成（相容備份還原的舊稿）
    assert not _pair_pending(100, 0, _marker(2, 5), metaless={_marker(2, 5)})


def test_stratified_sample_under_cap_returns_all():
    items = list(range(10))
    assert _stratified_sample(items, 72) == items


def test_stratified_sample_deterministic_and_spread():
    items = list(range(478))
    a = _stratified_sample(items, 72)
    b = _stratified_sample(items, 72)
    assert a == b                       # 決定性
    assert len(a) == 72                 # 取滿 cap
    assert len(set(a)) == 72            # 無重複
    assert a[0] == 0                    # 涵蓋最核心（清單已按質心距離排序）
    assert a[-1] >= 400                 # 也涵蓋邊緣，不是只拿前 72
