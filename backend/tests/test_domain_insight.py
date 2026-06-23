"""
Smoke test：領域關係鳥瞰圖 + 缺口聚合 + 覆蓋盤點 三功能的純函式邏輯。

只測不需 DB / 不需真 LLM 的純函式：
  1. _build_domain_edges — centroid cosine 連邊（門檻、排序、對稱去重）
  2. _parse_coverage_json — Claude 回傳解析（圍欄、容錯、空值）
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1.graph import _build_domain_edges
from app.workers.tasks.coverage_audit import _parse_coverage_json


def _node(nid, vec):
    v = np.asarray(vec, dtype=float)
    return {"id": nid, "vec": v / np.linalg.norm(v)}


# ── _build_domain_edges ─────────────────────────────────────

def test_edges_threshold_filters_low_similarity():
    # a、b 幾乎同向（高相似），c 正交於 a（相似度 0）
    nodes = [
        _node("a", [1.0, 0.0]),
        _node("b", [0.99, 0.01]),
        _node("c", [0.0, 1.0]),
    ]
    edges = _build_domain_edges(nodes, threshold=0.5)
    pairs = {(e["source"], e["target"]) for e in edges}
    assert ("a", "b") in pairs          # 高相似 → 連
    assert ("a", "c") not in pairs      # 正交 → 不連
    assert ("b", "c") not in pairs


def test_edges_are_undirected_and_unique():
    nodes = [_node("a", [1.0, 0.0]), _node("b", [1.0, 0.0])]
    edges = _build_domain_edges(nodes, threshold=0.5)
    assert len(edges) == 1              # 對稱配對只出現一次


def test_edges_sorted_by_similarity_desc():
    nodes = [
        _node("a", [1.0, 0.0]),
        _node("b", [0.9, 0.1]),         # 與 a 較像
        _node("c", [0.6, 0.4]),         # 與 a 較不像但仍過門檻
    ]
    edges = _build_domain_edges(nodes, threshold=0.3)
    sims = [e["similarity"] for e in edges]
    assert sims == sorted(sims, reverse=True)


def test_edges_empty_when_single_node():
    assert _build_domain_edges([_node("a", [1.0, 0.0])], threshold=0.1) == []


# ── _parse_coverage_json ────────────────────────────────────

def test_parse_plain_json():
    raw = '{"summary": "還可以", "covered": ["A", "B"], "missing": [{"topic": "C", "why": "重要"}]}'
    out = _parse_coverage_json(raw)
    assert out["summary"] == "還可以"
    assert out["covered"] == ["A", "B"]
    assert out["missing"] == [{"topic": "C", "why": "重要"}]


def test_parse_strips_code_fence():
    raw = '```json\n{"summary": "x", "covered": [], "missing": []}\n```'
    out = _parse_coverage_json(raw)
    assert out["summary"] == "x"


def test_parse_missing_as_bare_strings():
    raw = '{"summary": "", "covered": [], "missing": ["缺這個"]}'
    out = _parse_coverage_json(raw)
    assert out["missing"] == [{"topic": "缺這個", "why": ""}]


def test_parse_garbage_returns_none():
    assert _parse_coverage_json("這不是 JSON") is None
    assert _parse_coverage_json("") is None
    assert _parse_coverage_json('{"summary":"","covered":[],"missing":[]}') is None
