"""
Smoke test：草稿 → 領域歸戶的多數決＋佔比門檻（純邏輯，不需 DB / 不需 LLM）。

背景：草稿 meta 存的領域編號在 Leiden 重建後會漂移，歸戶改用
meta.note_ids 對當前 leiden_assignments 投票（/leiden/draft-domains）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1.leiden import classify_draft_domains


def test_single_domain_majority():
    # 單一領域壓倒性多數 → 只歸該領域
    assert classify_draft_domains({3: 18, 7: 2}) == [3]


def test_cross_domain_insight_gets_both():
    # 跨領域草稿：兩邊佔比都過 30% 門檻 → 同時掛兩個領域
    assert classify_draft_domains({3: 11, 7: 9}) == [3, 7]


def test_champion_always_included_even_below_threshold():
    # 票數分散到 4 個領域、冠軍佔比不到 30% → 冠軍仍必須入列（不許歸不了戶）
    assert classify_draft_domains({1: 5, 2: 4, 3: 4, 4: 4}) == [1]


def test_empty_votes():
    # 沒有任何筆記對得上目前地圖（老草稿）→ 空清單
    assert classify_draft_domains({}) == []


def test_tie_is_deterministic_and_both_included():
    # 五五波：兩邊都過門檻，順序穩定
    assert classify_draft_domains({9: 10, 2: 10}) == [2, 9]
