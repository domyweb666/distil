"""
結構化小任務關 extended thinking（2026-11-09）：Leiden 命名、撞名重命名、analyzer 都要傳
max_thinking_tokens=0，名字回覆要清乾淨。monkeypatch 掉 run_once，不碰 DB、不呼叫 LLM。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_thinking_off_small_tasks.py -q`
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import analyzer, leiden_name  # noqa: E402


def _capture(calls: list, reply: str):
    async def fake_run_once(prompt, **kwargs):
        calls.append({"prompt": prompt, **kwargs})
        return reply
    return fake_run_once


def test_clean_name_strips_newline_zero_width_and_quotes():
    assert leiden_name._clean_name("學習認知內化\n‌") == "學習認知內化"
    assert leiden_name._clean_name("\n「知識內化與實踐」\n說明文字") == "知識內化與實踐"
    assert leiden_name._clean_name("**私域流量**") == "私域流量"
    assert leiden_name._clean_name("学习方法") == "學習方法"  # 轉繁體
    assert leiden_name._clean_name("社羣經營與峯終定律") == "社群經營與峰終定律"  # 台灣用字，不是 zh-hant 的異體
    assert leiden_name._clean_name(None) == ""
    assert leiden_name._clean_name("  \n ") == ""


def test_name_prompt_asks_for_common_theme():
    p = leiden_name._name_prompt("subtopic", ["- a: x", "- b: y"])
    assert "概括多數筆記共同的主題" in p
    assert "子題" in p and p.endswith("- a: x\n- b: y")


def test_parse_numbered_names_cleans_values():
    raw = '{"1": "信件成交術​", "2": "診斷銷售"}'
    assert leiden_name._parse_numbered_names(raw) == {1: "信件成交術", 2: "診斷銷售"}


def test_rename_group_turns_thinking_off(monkeypatch):
    calls: list = []
    monkeypatch.setattr(leiden_name, "run_once", _capture(calls, '{"1": "甲群", "2": "乙群"}'))
    members = [{"idx": 1, "domain_idx": 0, "samples": ["- t: s"]},
               {"idx": 2, "domain_idx": 0, "samples": ["- u: v"]}]
    out = asyncio.run(leiden_name._rename_group("subtopic", "舊名", members))
    assert out == {1: "甲群", 2: "乙群"}
    assert calls[0]["max_thinking_tokens"] == 0


def test_analyzer_turns_thinking_off(monkeypatch):
    calls: list = []
    reply = ('{"is_junk": false, "title": "標題", "concept_count": 3, "abstract_weight": 0.6, '
             '"summary": "摘要", "tags": ["甲", "乙"]}')
    monkeypatch.setattr(analyzer, "run_once", _capture(calls, reply))
    res = asyncio.run(analyzer.analyze_note("這是一段夠長的筆記內容，" * 12))
    assert res["title"] == "標題" and res["tags"] == ["甲", "乙"]
    assert calls[0]["max_thinking_tokens"] == 0


def test_analyzer_short_note_skips_llm(monkeypatch):
    calls: list = []
    monkeypatch.setattr(analyzer, "run_once", _capture(calls, "{}"))
    asyncio.run(analyzer.analyze_note("太短"))
    assert calls == []  # 短筆記走規則式，不能被這次改動影響（風格鐵律 #3）
