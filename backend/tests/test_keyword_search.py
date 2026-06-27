"""
Smoke test for hybrid-recall fusion (CodeGraph-inspired keyword channel).

純函式測試，不需要資料庫。涵蓋連結器 _recall_candidates 依賴的 RRF 融合行為。
跑法： cd backend && .venv/Scripts/python -m pytest tests/test_keyword_search.py -q
"""
from app.services.keyword_search import reciprocal_rank_fusion


def test_rrf_rewards_agreement_between_channels():
    """同時出現在向量與關鍵字兩條清單的 id 應排在只出現一條的前面。"""
    vector = ["a", "b", "c"]
    keyword = ["b", "d", "a"]
    fused = reciprocal_rank_fusion([vector, keyword])
    ordered = sorted(fused, key=lambda i: fused[i], reverse=True)
    # b 在兩清單都很前面 → 應為第一
    assert ordered[0] == "b"
    # a 兩清單都有 → 應贏過只出現一次的 c / d
    assert ordered.index("a") < ordered.index("c")
    assert ordered.index("a") < ordered.index("d")


def test_rrf_rank_position_matters():
    """同一清單內，排越前面貢獻越高分。"""
    fused = reciprocal_rank_fusion([["x", "y", "z"]])
    assert fused["x"] > fused["y"] > fused["z"]


def test_rrf_weights_bias_channel():
    """給向量通道較高權重時，僅向量命中者可超越僅關鍵字命中者。"""
    vector = ["v"]
    keyword = ["k"]
    fused = reciprocal_rank_fusion([vector, keyword], weights=[5.0, 1.0])
    assert fused["v"] > fused["k"]


def test_rrf_empty_lists():
    assert reciprocal_rank_fusion([]) == {}
    assert reciprocal_rank_fusion([[], []]) == {}
