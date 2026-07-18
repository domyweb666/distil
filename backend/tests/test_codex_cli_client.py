"""Smoke tests for the ChatGPT-subscription Codex CLI provider."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import claude_code_client as facade
from app.services.ai import codex_cli_client as codex


class _FakeWriter:
    def __init__(self):
        self.data = b""

    def write(self, data):
        self.data += data

    async def drain(self):
        return None

    def close(self):
        return None


class _FakeReader:
    def __init__(self, lines=None, blob=b""):
        self.lines = list(lines or [])
        self.blob = blob

    async def readline(self):
        return self.lines.pop(0) if self.lines else b""

    async def read(self):
        return self.blob


class _FakeProcess:
    def __init__(self, stdout_lines, stderr=b"", returncode=0):
        self.stdin = _FakeWriter()
        self.stdout = _FakeReader(stdout_lines)
        self.stderr = _FakeReader(blob=stderr)
        self.returncode = None
        self._final_returncode = returncode
        self.killed = False

    async def wait(self):
        self.returncode = self._final_returncode
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def test_subscription_child_drops_api_keys(monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "paid-codex")
    monkeypatch.setenv("OPENAI_API_KEY", "paid-openai")
    monkeypatch.setenv("SAFE_VALUE", "kept")
    env = codex._child_env()
    assert "CODEX_API_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert env["SAFE_VALUE"] == "kept"


@pytest.mark.parametrize("store_path", [
    r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\codex.exe",
    r"C:\Program Files\WindowsApps\OpenAI.Codex_1.0_x64\app\resources\codex.exe",
])
def test_windows_store_alias_is_not_treated_as_cli(monkeypatch, store_path):
    monkeypatch.delenv("CODEX_CLI_PATH", raising=False)
    monkeypatch.setattr(
        codex.shutil,
        "which",
        lambda name: store_path if name == "codex" else None,
    )
    assert codex.resolve_command() is None


# 只能在真 Windows 跑：把全域 os.name patch 成 "nt" 後，POSIX 上任何 Path()
# 都會派發成 WindowsPath 直接 NotImplementedError，連 pytest 報告器都陪葬
# （整個 session INTERNALERROR 中止，CI 紅到看不出真兇，2026-07 踩過）。
@pytest.mark.skipif(sys.platform != "win32", reason="要 patch os.name='nt'，POSIX 跑不了")
def test_windows_prefers_npm_shim(monkeypatch, tmp_path):
    npm_dir = tmp_path / "npm"
    script = npm_dir / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    script.parent.mkdir(parents=True)
    script.write_text("// shim", encoding="utf-8")
    (npm_dir / "codex.cmd").write_text("@echo off", encoding="utf-8")
    monkeypatch.delenv("CODEX_CLI_PATH", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(codex.os, "name", "nt")
    monkeypatch.setattr(
        codex.shutil,
        "which",
        lambda name: r"C:\Program Files\nodejs\node.exe" if name == "node" else None,
    )
    assert codex.resolve_command() == [r"C:\Program Files\nodejs\node.exe", str(script)]


def test_prompt_is_isolated_and_keeps_history():
    text = codex._full_prompt(
        "這次問題", "只根據筆記回答", [{"role": "user", "content": "上一題"}]
    )
    assert "不要使用 shell" in text
    assert "只根據筆記回答" in text
    assert "[使用者]：上一題" in text
    assert text.endswith("這次問題")


def test_usage_event_records_tokens():
    stats = {}
    codex._record_usage(
        stats,
        {"usage": {"input_tokens": 12, "output_tokens": 7, "cached_input_tokens": 3}},
    )
    assert stats == {"api_in": 12, "api_out": 7}


@pytest.mark.asyncio
async def test_jsonl_process_returns_message_and_usage(monkeypatch, tmp_path):
    events = [
        b'{"type":"thread.started","thread_id":"t"}\n',
        b'{"type":"item.completed","item":{"type":"agent_message","text":"OK"}}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":9,"output_tokens":2}}\n',
    ]
    process = _FakeProcess(events)

    async def fake_argv(tier, source_model):
        return ["codex", "exec"], tmp_path

    async def fake_create(*args, **kwargs):
        return process

    monkeypatch.setattr(codex, "_argv", fake_argv)
    monkeypatch.setattr(codex.asyncio, "create_subprocess_exec", fake_create)
    stats = {}
    out = await codex.run_once("只回 OK", system="system", token_stats=stats)
    assert out == "OK"
    assert stats == {"api_in": 9, "api_out": 2}
    assert "只回 OK" in process.stdin.data.decode("utf-8")


@pytest.mark.asyncio
async def test_run_once_timeout_override_kills_process(monkeypatch, tmp_path):
    class _HangingReader(_FakeReader):
        async def readline(self):
            await asyncio.Event().wait()

    process = _FakeProcess([])
    process.stdout = _HangingReader()

    async def fake_argv(tier, source_model):
        return ["codex", "exec"], tmp_path

    async def fake_create(*args, **kwargs):
        return process

    monkeypatch.setattr(codex, "_argv", fake_argv)
    monkeypatch.setattr(codex.asyncio, "create_subprocess_exec", fake_create)

    with pytest.raises(TimeoutError, match="0 秒"):
        await codex.run_once("只回 OK", timeout_seconds=0.01)
    assert process.killed is True


@pytest.mark.parametrize(("explicit", "source", "expected"), [
    ("high", "claude-haiku-4-5-20251001", "low"),
    ("high", "claude-sonnet-4-6", "mid"),
    (None, "claude-haiku-4-5-20251001", "low"),
    (None, "claude-sonnet-4-6", "mid"),
    (None, "claude-opus-4-1", "high"),
    ("high", None, "high"),
    (None, None, "mid"),
])
def test_workload_tier_preserves_claude_intent(explicit, source, expected):
    assert codex._workload_tier(explicit, source) == expected


def test_default_codex_models_match_workload_tiers(monkeypatch):
    import app.config as config

    defaults = {
        "codex_model": "",
        "codex_model_low": "gpt-5.6-luna",
        "codex_model_mid": "gpt-5.6-terra",
        "codex_model_high": "gpt-5.6-sol",
    }
    monkeypatch.setattr(config, "get_setting", lambda key, default="": defaults.get(key, default))
    assert config.settings.codex_model_for_tier("low") == "gpt-5.6-luna"
    assert config.settings.codex_model_for_tier("mid") == "gpt-5.6-terra"
    assert config.settings.codex_model_for_tier("high") == "gpt-5.6-sol"
    assert config.settings.codex_model_for_tier(
        codex._workload_tier("high", "claude-sonnet-4-6")
    ) == "gpt-5.6-terra"


@pytest.mark.asyncio
async def test_facade_dispatches_to_codex(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(type(settings), "ai_mode", property(lambda self: "codex_cli"))
    captured = {}

    async def fake_run(prompt, **kwargs):
        captured.update(prompt=prompt, **kwargs)
        return "CODEX_OK"

    monkeypatch.setattr(codex, "run_once", fake_run)
    out = await facade.run_once("hello", system="system", tier="low")
    assert out == "CODEX_OK"
    assert captured["prompt"] == "hello"
    assert captured["system"] == "system"
    assert captured["tier"] == "low"


@pytest.mark.asyncio
async def test_facade_preserves_usage_limit_contract(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(type(settings), "ai_mode", property(lambda self: "codex_cli"))

    async def limited(*args, **kwargs):
        raise codex.CodexUsageLimitError("usage limit reached")

    monkeypatch.setattr(codex, "run_once", limited)
    with pytest.raises(facade.ClaudeUsageLimitError, match="Codex"):
        await facade.run_once("hello")
