"""Smoke tests for topic-led writing helpers; no DB or real LLM calls."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.topic_writer import (
    _parse_angles,
    _parse_search_queries,
    build_source_section,
)


def test_parse_search_queries_deduplicates_and_keeps_topic_first():
    raw = '```json\n["注意力經濟", "歷史類比", "注意力經濟"]\n```'
    assert _parse_search_queries(raw, "AI 與判斷力") == [
        "AI 與判斷力",
        "注意力經濟",
        "歷史類比",
    ]


def test_parse_search_queries_falls_back_on_invalid_json():
    assert _parse_search_queries("not json", "原始題目") == ["原始題目"]


def test_parse_angles_filters_unknown_note_ids():
    raw = """[
      {
        "title": "從記憶切入",
        "thesis": "工具會改變人怎麼記住事情",
        "rationale": "兩則筆記互相支撐",
        "note_ids": ["n1", "missing", "n2", "n1"],
        "gaps": ["缺少反例"]
      }
    ]"""
    angles = _parse_angles(raw, {"n1", "n2"})
    assert len(angles) == 1
    assert angles[0]["id"] == "angle-1"
    assert angles[0]["note_ids"] == ["n1", "n2"]
    assert angles[0]["gaps"] == ["缺少反例"]


def test_parse_angles_rejects_incomplete_items():
    raw = '[{"title":"只有標題"}, {"thesis":"只有主張"}]'
    assert _parse_angles(raw, set()) == []


def test_source_section_keeps_note_ids_and_escapes_html():
    section = build_source_section([{
        "id": 'note-1\" onclick=\"bad',
        "title": "A < B",
        "processed_text": "內容 <script>alert(1)</script>",
        "raw_content": "",
        "summary": "",
    }])
    assert 'data-note-id="note-1&amp;quot;' not in section
    assert 'data-note-id="note-1&quot; onclick=&quot;bad"' in section
    assert "A &lt; B" in section
    assert "&lt;script&gt;" in section
