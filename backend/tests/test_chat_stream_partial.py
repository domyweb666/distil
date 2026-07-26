"""run_stream 逐字串流 smoke tests（monkeypatch 掉 SDK query，不碰真 CLI）。

背景：include_partial_messages 沒開時，AssistantMessage 要等整段生成完才回來，
chat 前端會轉圈數分鐘、看起來像卡死。開了之後 StreamEvent 的 text_delta 逐字到，
AssistantMessage 完成版不得重複 yield。
"""
import pytest

from claude_agent_sdk import AssistantMessage, StreamEvent, TextBlock

from app.services.ai import claude_code_client as ccc


def _delta_event(text: str) -> StreamEvent:
    return StreamEvent(
        uuid="u1",
        session_id="s1",
        event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
    )


def _assistant(text: str) -> AssistantMessage:
    return AssistantMessage(content=[TextBlock(text=text)], model="claude-x")


def _claude_code_mode(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(type(settings), "ai_mode", property(lambda self: "claude_code"))


@pytest.mark.asyncio
async def test_run_stream_yields_partial_deltas_without_duplicating_final(monkeypatch):
    _claude_code_mode(monkeypatch)

    async def fake_query(prompt, options):
        assert options.include_partial_messages is True
        yield _delta_event("你")
        yield _delta_event("好")
        yield _assistant("你好")  # 完成版，內容同 deltas，不得重複

    monkeypatch.setattr(ccc, "query", fake_query)
    chunks = [c async for c in ccc.run_stream("hi")]
    assert chunks == ["你", "好"]


@pytest.mark.asyncio
async def test_run_stream_falls_back_to_assistant_message_when_no_deltas(monkeypatch):
    """StreamEvent 沒出現（舊 CLI / 特殊路徑）時退回整段輸出，不能整個沒回應。"""
    _claude_code_mode(monkeypatch)

    async def fake_query(prompt, options):
        yield _assistant("整段回覆")

    monkeypatch.setattr(ccc, "query", fake_query)
    chunks = [c async for c in ccc.run_stream("hi")]
    assert chunks == ["整段回覆"]


@pytest.mark.asyncio
async def test_run_stream_ignores_non_text_deltas(monkeypatch):
    """thinking_delta 等非文字 delta 不得混進聊天輸出。"""
    _claude_code_mode(monkeypatch)

    async def fake_query(prompt, options):
        yield StreamEvent(
            uuid="u1", session_id="s1",
            event={"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "…"}},
        )
        yield _delta_event("答案")
        yield _assistant("答案")

    monkeypatch.setattr(ccc, "query", fake_query)
    chunks = [c async for c in ccc.run_stream("hi")]
    assert chunks == ["答案"]
