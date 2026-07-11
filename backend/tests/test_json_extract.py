"""Smoke test：LLM 回應 JSON 擷取共用工具（收斂 analyzer/connector/writing_style 三份手刻）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.json_extract import extract_json


def test_clean_object():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_object_with_prose_around():
    assert extract_json('好的，這是結果：{"title": "x", "tags": []} 完成') == {"title": "x", "tags": []}


def test_array():
    assert extract_json("[1, 2, 3]", "array") == [1, 2, 3]


def test_array_with_noise():
    assert extract_json('結果如下 [{"i": 0}] 就這樣', "array") == [{"i": 0}]


def test_code_fence():
    assert extract_json('```json\n{"k": "v"}\n```') == {"k": "v"}


def test_garbage_returns_none():
    assert extract_json("完全沒有 JSON 的一段話") is None
    assert extract_json("") is None
    assert extract_json(None) is None


def test_wrong_kind_returns_none():
    # 要 array 卻只有 object → 抓不到 []，回 None（先直接 parse 會得到 dict，但呼叫端會 isinstance 擋掉）
    assert extract_json("只有物件 {\"a\": 1}", "array") is None
