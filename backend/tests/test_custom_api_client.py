"""
Smoke test：自訂 API 端點分流（ai_mode == "api"）。

驗證三件事，全部用假 client 注入，不需真連線：
  1. claude_code_client.run_once 在 api 模式時會轉發給 custom_api_client
  2. OpenAI 相容路徑正確組 messages、解析 content、記 token
  3. Anthropic 相容路徑正確解析 text block
  4. 缺 model / key 時丟出明確錯誤
"""
import sys
from pathlib import Path

import pytest

# 讓 `import app...` 可用（與專案其他執行方式一致）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import custom_api_client as cac
from app.services.ai import claude_code_client as ccc


# ── 假 OpenAI client ────────────────────────────────────────
class _FakeUsage:
    def __init__(self, pin, pout):
        self.prompt_tokens = pin
        self.completion_tokens = pout


class _FakeMsg:
    def __init__(self, content):
        self.message = type("M", (), {"content": content})()


class _FakeOpenAIResp:
    def __init__(self, content, usage):
        self.choices = [_FakeMsg(content)]
        self.usage = usage


class _FakeOpenAIClient:
    def __init__(self):
        self.captured = {}
        self.chat = type("C", (), {"completions": self})()

    async def create(self, **kwargs):
        self.captured = kwargs
        return _FakeOpenAIResp("OPENAI_OK", _FakeUsage(11, 7))


# ── 假 Anthropic client ─────────────────────────────────────
class _FakeBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _FakeAnthropicResp:
    def __init__(self):
        self.content = [_FakeBlock("ANTHROPIC_"), _FakeBlock("OK")]
        self.usage = type("U", (), {"input_tokens": 5, "output_tokens": 3})()


class _FakeAnthropicMessages:
    def __init__(self, parent):
        self.parent = parent

    async def create(self, **kwargs):
        self.parent.captured = kwargs
        return _FakeAnthropicResp()


class _FakeAnthropicClient:
    def __init__(self):
        self.captured = {}
        self.messages = _FakeAnthropicMessages(self)


def _set_api_mode(monkeypatch, protocol, model="m1", key="k1", base="https://x"):
    from app.config import settings
    monkeypatch.setattr(type(settings), "ai_mode", property(lambda self: "api"))
    monkeypatch.setattr(type(settings), "api_protocol", property(lambda self: protocol))
    monkeypatch.setattr(type(settings), "api_model", property(lambda self: model))
    monkeypatch.setattr(type(settings), "api_base_url", property(lambda self: base))
    monkeypatch.setattr(type(settings), "anthropic_api_key", property(lambda self: key))


@pytest.mark.asyncio
async def test_openai_path_and_dispatch(monkeypatch):
    _set_api_mode(monkeypatch, "openai")
    fake = _FakeOpenAIClient()
    monkeypatch.setattr(cac, "_openai_client", lambda base, key: fake)

    stats = {}
    # 透過統一入口 run_once 進來，驗證分流頭有作用
    out = await ccc.run_once("hello", system="sys", max_tokens=99, token_stats=stats)

    assert out == "OPENAI_OK"
    assert fake.captured["model"] == "m1"
    assert fake.captured["max_tokens"] == 99
    assert fake.captured["messages"][0] == {"role": "system", "content": "sys"}
    assert fake.captured["messages"][1] == {"role": "user", "content": "hello"}
    assert stats["api_in"] == 11 and stats["api_out"] == 7


@pytest.mark.asyncio
async def test_anthropic_path(monkeypatch):
    _set_api_mode(monkeypatch, "anthropic")
    fake = _FakeAnthropicClient()
    monkeypatch.setattr(cac, "_anthropic_client", lambda base, key: fake)

    stats = {}
    out = await ccc.run_once("hi", system="s", token_stats=stats)

    assert out == "ANTHROPIC_OK"
    assert fake.captured["system"] == "s"
    assert fake.captured["messages"] == [{"role": "user", "content": "hi"}]
    assert stats["api_in"] == 5 and stats["api_out"] == 3


@pytest.mark.asyncio
async def test_missing_model_raises(monkeypatch):
    _set_api_mode(monkeypatch, "openai", model="")
    with pytest.raises(RuntimeError, match="Model name"):
        await cac.run_once("x")


@pytest.mark.asyncio
async def test_missing_key_raises(monkeypatch):
    _set_api_mode(monkeypatch, "openai", key="")
    with pytest.raises(RuntimeError, match="API Key"):
        await cac.run_once("x")
