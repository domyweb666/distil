"""
Smoke test：覆蓋盤點的 Claude 回傳解析（_parse_coverage_json）純函式邏輯。

只測不需 DB / 不需真 LLM 的純函式：圍欄剝除、bare string 容錯、空值回 None。

註：原本一併測的 _build_domain_edges（領域鳥瞰圖 centroid 連邊）已隨「砍圖譜視覺層」
移除——領域鳥瞰圖與 note 級知識圖譜皆為純展示，對核心資料流無貢獻。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.tasks.coverage_audit import _parse_coverage_json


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
