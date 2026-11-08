"""
連結層重做第 3 步：Leiden 邊權重（標籤 Jaccard）與參數解析純邏輯。不碰 DB、不碰 LLM。
"""
from app.services.ai import leiden_rebuild as lr


def test_tag_jaccard_basic():
    assert lr.tag_jaccard({"a", "b"}, {"b", "c"}) == 1 / 3
    assert lr.tag_jaccard({"a"}, {"a"}) == 1.0
    assert lr.tag_jaccard({"a"}, {"b"}) == 0.0
    assert lr.tag_jaccard(set(), {"b"}) == 0.0


def test_weight_edges_adds_scaled_jaccard():
    edges = [("x", "y", 0.7), ("y", "z", 0.8)]
    tags = {"x": frozenset({"t1", "t2"}), "y": frozenset({"t2"}), "z": frozenset({"t9"})}
    out = lr.weight_edges(edges, tags, tag_weight=1.0)
    assert out[0] == ("x", "y", 0.7 + 0.5)   # Jaccard {t1,t2} vs {t2} = 1/2
    assert out[1] == ("y", "z", 0.8)         # 沒共享標籤
    # 係數 0 → 原樣
    assert lr.weight_edges(edges, tags, tag_weight=0.0) == edges
    # 沒標籤表 → 原樣
    assert lr.weight_edges(edges, {}, tag_weight=1.0) == edges


def test_resolve_params_prefers_explicit_then_config(monkeypatch):
    class _S:
        leiden_coarse_resolution = 0.8
        leiden_fine_resolution = 3.0
        leiden_tag_weight = 0.5

    import app.config as cfg
    monkeypatch.setattr(cfg, "settings", _S())
    assert lr._resolve_params(None, None, None) == (0.8, 3.0, 0.5)
    assert lr._resolve_params(1.2, None, 0.0) == (1.2, 3.0, 0.0)
