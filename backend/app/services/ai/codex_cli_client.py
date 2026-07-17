"""Subscription-backed Codex CLI adapter.

The CLI reuses ``codex login`` credentials.  API-key environment variables are
removed from the child process deliberately so this mode cannot silently fall
back to usage-based API billing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_USAGE_LIMIT_MARKERS = (
    "usage limit",
    "rate limit",
    "quota",
    "credits exhausted",
    "out of credits",
    "用量已達上限",
)


class CodexUsageLimitError(RuntimeError):
    """The ChatGPT-managed Codex allowance is currently unavailable."""


def _npm_native_binary(cmd_path: Path) -> Path | None:
    """Resolve the native executable behind npm's codex.cmd shim on Windows."""
    package = cmd_path.parent / "node_modules" / "@openai" / "codex"
    candidates = sorted(package.glob("vendor/*/codex/codex.exe"))
    if not candidates:
        return None
    for candidate in candidates:
        if "x86_64" in str(candidate).lower():
            return candidate
    return candidates[0]


def resolve_command() -> list[str] | None:
    """Return a directly executable Codex command, avoiding Windows app aliases."""
    from app.desktop_env import augment_path_for_gui
    # GUI 進程的 PATH 是啟動快照（macOS 缺 shell PATH、Windows 缺裝到一半的新目錄），
    # 偵測與解析前先補齊（其他平台為 no-op）
    augment_path_for_gui()
    override = os.environ.get("CODEX_CLI_PATH", "").strip()
    npm_shim = ""
    if os.name == "nt" and os.environ.get("APPDATA"):
        candidate = Path(os.environ["APPDATA"]) / "npm" / "codex.cmd"
        if candidate.exists():
            npm_shim = str(candidate)
    raw = override or npm_shim or shutil.which("codex") or ""
    if not raw:
        return None

    path = Path(raw)
    low = str(path).lower()
    # The Microsoft Store execution alias is visible to shutil.which but cannot
    # be launched by the packaged backend process.  A standalone CLI is needed.
    if not override and "\\windowsapps\\" in low:
        return None
    if path.suffix.lower() in (".cmd", ".bat"):
        native = _npm_native_binary(path)
        if native:
            return [str(native)]
        script = path.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node")
        if script.exists() and node:
            return [node, str(script)]
        return None
    if path.suffix.lower() in (".js", ".mjs"):
        node = shutil.which("node")
        return [node, str(path)] if node else None
    return [str(path)]


def is_available() -> bool:
    return resolve_command() is not None


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    # Subscription mode must never inherit credentials that switch codex exec
    # to usage-based API billing.  Cached ChatGPT auth lives outside env vars.
    for key in ("CODEX_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        env.pop(key, None)
    return env


def _full_prompt(prompt: str, system: str | None, history: list[dict] | None = None) -> str:
    sections = [
        "你是 Distil 的文字生成引擎。只完成指定的文字任務並直接輸出結果。",
        "不要使用 shell、網路、MCP、檔案或任何其他工具，也不要解釋執行過程。",
    ]
    if system:
        sections.extend(("\n【系統指示】", system))
    if history:
        turns = [
            f"[{'使用者' if item.get('role') == 'user' else '助理'}]：{item.get('content', '')}"
            for item in history
            if item.get("role") in ("user", "assistant") and item.get("content")
        ]
        if turns:
            sections.extend(("\n【先前對話】", "\n".join(turns)))
    sections.extend(("\n【本次任務】", prompt))
    return "\n".join(sections)


def _workload_tier(tier: str | None, source_model: str | None) -> str:
    """Map Claude model class to its Codex equivalent, then fall back to tier."""
    source = (source_model or "").lower()
    if "haiku" in source:
        return "low"
    if "sonnet" in source:
        return "mid"
    if "opus" in source:
        return "high"
    if tier in ("low", "mid", "high"):
        return tier
    return "mid"


async def _argv(tier: str | None, source_model: str | None) -> tuple[list[str], Path]:
    from app.config import settings

    command = resolve_command()
    if command is None:
        raise RuntimeError("找不到可執行的 Codex CLI，請先執行 npm install -g @openai/codex")

    workdir = Path(tempfile.gettempdir()) / "distil-codex"
    await asyncio.to_thread(workdir.mkdir, parents=True, exist_ok=True)
    workload_tier = _workload_tier(tier, source_model)
    # Reasoning effort stays conservative: model class controls capability,
    # while medium is the balanced default for Sonnet/Terra and Opus/Sol work.
    effort = {"low": "low", "mid": "medium", "high": "medium"}[workload_tier]
    args = command + [
        "-a", "never",
        "-s", "read-only",
        "-C", str(workdir),
        "-c", 'web_search="disabled"',
        "-c", f'model_reasoning_effort="{effort}"',
    ]
    model = settings.codex_model_for_tier(workload_tier)
    if model:
        args.extend(("-m", model))
    args.extend((
        "exec", "--json", "--ephemeral", "--skip-git-repo-check",
        "--ignore-user-config", "--ignore-rules", "-",
    ))
    return args, workdir


def _event_error(event: dict[str, Any]) -> str:
    error = event.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error)
    return str(event.get("message") or error or "")


def _raise_cli_error(message: str) -> None:
    text = message.strip() or "Codex CLI 呼叫失敗"
    if any(marker in text.lower() for marker in _USAGE_LIMIT_MARKERS):
        raise CodexUsageLimitError(text)
    raise RuntimeError(text)


def _record_usage(token_stats: dict | None, event: dict[str, Any]) -> None:
    if token_stats is None:
        return
    usage = event.get("usage") or {}
    inp = usage.get("input_tokens")
    out = usage.get("output_tokens")
    if inp is None:
        token_stats["proxy"] = token_stats.get("proxy", 0) + 1
        return
    token_stats["api_in"] = token_stats.get("api_in", 0) + int(inp)
    token_stats["api_out"] = token_stats.get("api_out", 0) + int(out or 0)


async def _run_jsonl(
    prompt: str,
    *,
    system: str | None,
    history: list[dict] | None,
    tier: str | None,
    source_model: str | None,
    token_stats: dict | None,
    timeout_seconds: float | None = None,
) -> AsyncIterator[str]:
    from app.config import settings

    args, workdir = await _argv(tier, source_model)
    logger.debug("Starting Codex CLI: %s", args[0])
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(workdir),
        env=_child_env(),
        # A completed long-form agent_message is one JSONL record and can exceed
        # asyncio's 64 KiB default line limit.
        limit=16 * 1024 * 1024,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(_full_prompt(prompt, system, history).encode("utf-8"))
    await proc.stdin.drain()
    proc.stdin.close()

    stderr_task = asyncio.create_task(proc.stderr.read())
    explicit_error = ""
    saw_usage = False
    timeout = settings.codex_call_timeout_seconds if timeout_seconds is None else timeout_seconds
    deadline = asyncio.get_running_loop().time() + timeout if timeout > 0 else None

    async def before_deadline(awaitable):
        if deadline is None:
            return await awaitable
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            awaitable.close()
            raise TimeoutError
        return await asyncio.wait_for(awaitable, remaining)

    try:
        while line := await before_deadline(proc.stdout.readline()):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Codex CLI emitted non-JSON stdout: %r", line[:300])
                continue
            event_type = event.get("type")
            if event_type == "item.completed":
                item = event.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    yield str(item["text"])
            elif event_type == "turn.completed":
                _record_usage(token_stats, event)
                saw_usage = True
            elif event_type in ("turn.failed", "error"):
                explicit_error = _event_error(event) or explicit_error
        return_code = await before_deadline(proc.wait())
    except (TimeoutError, asyncio.TimeoutError):
        proc.kill()
        await proc.wait()
        raise TimeoutError(
            f"Codex CLI 呼叫超過 {timeout:.0f} 秒，已停止"
        ) from None
    except BaseException:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    finally:
        stderr = (await stderr_task).decode("utf-8", errors="replace").strip()

    if explicit_error:
        _raise_cli_error(explicit_error)
    if return_code != 0:
        _raise_cli_error(stderr[-2000:] or f"Codex CLI 結束代碼 {return_code}")
    if token_stats is not None and not saw_usage:
        token_stats["proxy"] = token_stats.get("proxy", 0) + 1


async def run_once(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,  # Claude model IDs are intentionally ignored.
    max_tokens: int | None = None,  # Codex CLI does not expose an output-token cap.
    token_stats: dict | None = None,
    tier: str | None = None,
    timeout_seconds: float | None = None,
) -> str:
    del max_tokens
    parts = [
        chunk
        async for chunk in _run_jsonl(
            prompt, system=system, history=None, tier=tier,
            source_model=model, token_stats=token_stats,
            timeout_seconds=timeout_seconds,
        )
    ]
    return "".join(parts)


async def run_stream(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    history: list[dict] | None = None,
    tier: str | None = None,
) -> AsyncIterator[str]:
    async for chunk in _run_jsonl(
        prompt, system=system, history=history, tier=tier,
        source_model=model, token_stats=None, timeout_seconds=None
    ):
        yield chunk
