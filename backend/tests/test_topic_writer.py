"""Smoke tests for topic-led writing helpers; no DB or real LLM calls."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.topic_writer import (
    _parse_angles,
    _parse_search_queries,
    build_source_section,
)
from app.services.ai import topic_writer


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


def test_parse_angles_maps_short_aliases_back_to_real_ids():
    # prompt 給 LLM 的是短編號，回傳的 "1"/"2"（甚至數字型別）要換回真實 UUID；
    # 直接回真實 ID 也要容忍
    raw = """[
      {
        "title": "角度",
        "thesis": "主張",
        "note_ids": [1, "2", "uuid-b", "99"]
      }
    ]"""
    alias_map = {"1": "uuid-a", "2": "uuid-b", "3": "uuid-c"}
    angles = _parse_angles(raw, {"uuid-a", "uuid-b", "uuid-c"}, alias_map)
    assert angles[0]["note_ids"] == ["uuid-a", "uuid-b"]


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


@pytest.mark.asyncio
async def test_explore_uses_sol_for_queries_and_angles(monkeypatch):
    calls = []

    async def fake_run(prompt, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return '["搜尋方向"]'
        return '[{"title":"角度","thesis":"主張","note_ids":["n1"],"gaps":[]}]'

    async def fake_retrieve(db, queries):
        return [{
            "id": "n1",
            "title": "筆記",
            "summary": "摘要",
            "preview": "摘要",
            "similarity": 0.8,
            "matched_queries": 1,
        }]

    monkeypatch.setattr(topic_writer, "run_once", fake_run)
    monkeypatch.setattr(topic_writer, "_retrieve_notes", fake_retrieve)
    result, _ = await topic_writer.explore_topic(object(), topic="題目")

    assert result["angles"][0]["title"] == "角度"
    # 拆搜尋短語是機械任務走 low 檔省 token；找角度是判斷活才用 high
    assert [(call["model"], call["tier"]) for call in calls] == [
        (None, "low"),
        (None, "high"),
    ]


@pytest.mark.asyncio
async def test_article_uses_terra_tier(monkeypatch):
    captured = {}

    async def fake_run(prompt, **kwargs):
        captured.update(prompt=prompt, **kwargs)
        return "# 標題\n\n內文"

    monkeypatch.setattr(topic_writer, "run_once", fake_run)
    generated = await topic_writer.generate_topic_article(
        topic="題目",
        source_text="",
        angle_title="角度",
        angle_thesis="主張",
        instructions="",
        notes=[{"id": "n1", "title": "筆記", "raw_content": "內容"}],
        token_stats={},
    )

    assert generated == {"title": "標題", "content": "內文"}
    assert captured["model"] == topic_writer.settings.draft_model
    assert captured["tier"] == "mid"
    assert "3 到 6 個 H2" in captured["prompt"]
    assert "不要每一兩段就插一個 H2" in captured["prompt"]


# ─── 背景生成 job（queue + SSE 路徑）────────────────────────────────


def _fake_notes():
    return [{"id": "n1", "title": "筆記", "raw_content": "內容",
             "processed_text": "", "summary": ""}]


@pytest.mark.asyncio
async def test_generation_job_success_broadcasts_article_ready(monkeypatch):
    events = []

    async def fake_generate(**kwargs):
        return {"title": "標題", "content": "內文"}

    async def fake_persist(**kwargs):
        return "draft-1", "標題"

    async def fake_broadcast(event):
        events.append(event)

    from app.services.notifications import notification_manager
    monkeypatch.setattr(topic_writer, "generate_topic_article", fake_generate)
    monkeypatch.setattr(topic_writer, "_persist_topic_draft", fake_persist)
    monkeypatch.setattr(notification_manager, "broadcast", fake_broadcast)

    job_id = topic_writer.create_generation_job("角度")
    await topic_writer.run_generation_job(
        job_id, topic="題目", source_text="", angle_title="角度",
        angle_thesis="主張", instructions="", notes=_fake_notes(),
    )

    job = topic_writer.get_generation_job(job_id)
    assert job["status"] == "done"
    assert job["draft_id"] == "draft-1"
    assert [e["type"] for e in events] == ["article_ready"]
    assert events[0]["job_id"] == job_id
    assert events[0]["origin"] == "topic_writer"


@pytest.mark.asyncio
async def test_generation_job_usage_limit_becomes_friendly_failure(monkeypatch):
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.notifications import notification_manager

    events = []

    async def fake_generate(**kwargs):
        raise ClaudeUsageLimitError("out of extra usage")

    async def fake_broadcast(event):
        events.append(event)

    monkeypatch.setattr(topic_writer, "generate_topic_article", fake_generate)
    monkeypatch.setattr(notification_manager, "broadcast", fake_broadcast)

    job_id = topic_writer.create_generation_job("角度")
    await topic_writer.run_generation_job(
        job_id, topic="題目", source_text="", angle_title="角度",
        angle_thesis="主張", instructions="", notes=_fake_notes(),
    )

    job = topic_writer.get_generation_job(job_id)
    assert job["status"] == "failed"
    assert "額度" in job["error"]
    assert [e["type"] for e in events] == ["topic_draft_failed"]
    assert events[0]["job_id"] == job_id
    assert "額度" in events[0]["message"]


@pytest.mark.asyncio
async def test_generation_job_empty_output_fails_without_draft(monkeypatch):
    from app.services.notifications import notification_manager

    events = []
    persisted = []

    async def fake_generate(**kwargs):
        return None

    async def fake_persist(**kwargs):
        persisted.append(kwargs)
        return "draft-x", "x"

    async def fake_broadcast(event):
        events.append(event)

    monkeypatch.setattr(topic_writer, "generate_topic_article", fake_generate)
    monkeypatch.setattr(topic_writer, "_persist_topic_draft", fake_persist)
    monkeypatch.setattr(notification_manager, "broadcast", fake_broadcast)

    job_id = topic_writer.create_generation_job("角度")
    await topic_writer.run_generation_job(
        job_id, topic="題目", source_text="", angle_title="角度",
        angle_thesis="主張", instructions="", notes=_fake_notes(),
    )

    assert persisted == []
    assert topic_writer.get_generation_job(job_id)["status"] == "failed"
    assert [e["type"] for e in events] == ["topic_draft_failed"]


def test_job_registry_caps_size():
    first = topic_writer.create_generation_job("最舊")
    for i in range(topic_writer._MAX_JOBS + 5):
        topic_writer.create_generation_job(f"job-{i}")
    assert topic_writer.get_generation_job(first) is None
    assert len(topic_writer._JOBS) <= topic_writer._MAX_JOBS
