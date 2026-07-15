"""
Smoke test：設定頁「測試連線」端點（POST /api/v1/settings/test-connection）。

不需 DB / 不需真 LLM：用假 settings 物件 + monkeypatch 掉 run_once 與可用性預檢，
只驗證 兩種模式的預檢分支、成功/失敗/空回覆/額度上限 的組裝邏輯。

註：ai_mode / anthropic_api_key 是 Settings 的 property，無法在 instance 上覆寫，
故整顆 app.config.settings 換成假物件（端點在呼叫時才 import settings，蓋得到）。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import settings as settings_api
from app.services.ai import claude_code_client
from app.services.ai.claude_code_client import ClaudeUsageLimitError


class _FakeSettings:
    def __init__(self, ai_mode="claude_code", model="", key="", codex_model=""):
        self.ai_mode = ai_mode
        self._model = model
        self.anthropic_api_key = key
        self.codex_model = codex_model

    def api_model_for_tier(self, tier=None):
        return self._model

    def codex_model_for_tier(self, tier=None):
        return self.codex_model


def _run():
    return asyncio.run(settings_api.test_connection())


def _patch(monkeypatch, *, fake, cli=True, codex=True, run_once=None):
    monkeypatch.setattr("app.config.settings", fake)
    monkeypatch.setattr("app.config.claude_code_available", lambda: cli)
    monkeypatch.setattr("app.config.codex_cli_available", lambda: codex)
    if run_once is not None:
        monkeypatch.setattr(claude_code_client, "run_once", run_once)


async def _ok(prompt, **kw):
    return "OK"


# ── claude_code 模式 ────────────────────────────────────────

def test_claude_code_missing_cli(monkeypatch):
    _patch(monkeypatch, fake=_FakeSettings("claude_code"), cli=False)
    out = _run()
    assert out.ok is False and out.mode == "claude_code"
    assert "claude" in out.error


def test_claude_code_success(monkeypatch):
    _patch(monkeypatch, fake=_FakeSettings("claude_code"), cli=True, run_once=_ok)
    out = _run()
    assert out.ok is True and out.reply == "OK"


def test_claude_code_usage_limit(monkeypatch):
    async def _boom(prompt, **kw):
        raise ClaudeUsageLimitError("Claude 用量已達上限")
    _patch(monkeypatch, fake=_FakeSettings("claude_code"), cli=True, run_once=_boom)
    out = _run()
    assert out.ok is False and "額度" in out.error


def test_empty_reply_is_failure(monkeypatch):
    async def _blank(prompt, **kw):
        return "   "
    _patch(monkeypatch, fake=_FakeSettings("claude_code"), cli=True, run_once=_blank)
    out = _run()
    assert out.ok is False and "空" in out.error


# ── codex_cli 模式 ─────────────────────────────────────────

def test_codex_cli_missing(monkeypatch):
    _patch(monkeypatch, fake=_FakeSettings("codex_cli"), codex=False)
    out = _run()
    assert out.ok is False and out.mode == "codex_cli"
    assert "codex" in out.error


def test_codex_cli_success(monkeypatch):
    captured = {}

    async def _codex_ok(prompt, **kwargs):
        captured.update(kwargs)
        return "OK"

    _patch(
        monkeypatch,
        fake=_FakeSettings("codex_cli", codex_model="gpt-test"),
        codex=True,
        run_once=_codex_ok,
    )
    out = _run()
    assert out.ok is True and out.model == "gpt-test" and out.reply == "OK"
    assert captured["tier"] == "low"
    assert captured["timeout_seconds"] == 30


# ── api 模式 ────────────────────────────────────────────────

def test_api_missing_model(monkeypatch):
    _patch(monkeypatch, fake=_FakeSettings("api", model="", key="sk-x"))
    out = _run()
    assert out.ok is False and out.mode == "api"
    assert "Model" in out.error


def test_api_missing_key(monkeypatch):
    _patch(monkeypatch, fake=_FakeSettings("api", model="deepseek-chat", key=""))
    out = _run()
    assert out.ok is False and "Key" in out.error


def test_api_success_reports_model(monkeypatch):
    _patch(
        monkeypatch,
        fake=_FakeSettings("api", model="deepseek-chat", key="sk-x"),
        run_once=_ok,
    )
    out = _run()
    assert out.ok is True and out.model == "deepseek-chat"
