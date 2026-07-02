"""
Smoke test：draft prompt 的兩層字數預算（_effective_body_cap）。

純函式，不需 DB / 不需 LLM：
  1. 小叢集（總量在預算內）→ 維持 per-note 上限不變
  2. 大叢集（總量超預算）→ 按篇數攤薄
  3. 攤薄有 500 字下限
  4. budget=0 → 不設限（舊行為）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.draft_generator import _effective_body_cap


def test_small_cluster_keeps_per_note_cap():
    # 10 篇 × 2500 = 25000 ≤ 60000 預算 → 不攤薄
    assert _effective_body_cap(10, 2500, 60_000) == 2500


def test_large_cluster_spreads_budget():
    # 72 篇 × 2500 = 180000 > 60000 → 60000 // 72 = 833
    assert _effective_body_cap(72, 2500, 60_000) == 60_000 // 72


def test_floor_500():
    # 極多篇也不會低於 500 字
    assert _effective_body_cap(500, 2500, 60_000) == 500


def test_budget_zero_disables():
    assert _effective_body_cap(72, 2500, 0) == 2500


def test_exact_boundary():
    # 剛好等於預算 → 不攤薄
    assert _effective_body_cap(24, 2500, 60_000) == 2500
