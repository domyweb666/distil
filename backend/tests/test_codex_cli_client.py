"""Smoke tests for the ChatGPT-subscription Codex CLI provider."""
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

    async def wait(self):
        self.returncode = self._final_returncode
        return self.returncode

    def kill(self):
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

    async def fake_argv(tier):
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
