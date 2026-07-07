"""
自訂 API 端點 client（ai_mode == "api" 時使用）。

讓使用者自行填 Base URL / Model / API Key，接任何第三方端點：
  - protocol == "openai"    → AsyncOpenAI（DeepSeek、OpenRouter、Groq、Ollama、LM Studio…）
  - protocol == "anthropic" → AsyncAnthropic（Anthropic 相容中轉站）

由 claude_code_client.run_once / run_stream 在 api 模式時轉發進來，
所以呼叫端（analyzer/connector/draft/chat）完全不用改，仍從統一入口走。

模型選擇：預設所有工作共用 settings.api_model（單一模型）。
若使用者開啟「進階模式」（api_advanced），則依呼叫端傳入的 tier（low/mid/high）
分別取 api_model_low/mid/high；該檔留空時自動退回 api_model。詳見 settings 頁說明。
"""
from __future__ import annotations

import logging
from typing import AsyncIterator

from app.config import settings

logger = logging.getLogger(__name__)

_DEFAULT_MAX_TOKENS = 4096


def _resolve(tier: str | None = None) -> tuple[str, str, str, str]:
    """回傳 (protocol, base_url, model, api_key)；缺 model / key 時丟出明確錯誤。
    tier（low/mid/high）在進階模式下決定用哪一檔模型，未開進階時退回單一 api_model。"""
    protocol = settings.api_protocol
    base_url = settings.api_base_url
    model = settings.api_model_for_tier(tier)
    api_key = settings.anthropic_api_key  # 共用既有的金鑰欄位
    if not model:
        raise RuntimeError("自訂 API 模式未設定 Model name，請到設定頁填寫")
    if not api_key:
        raise RuntimeError("自訂 API 模式未設定 API Key，請到設定頁填寫")
    return protocol, base_url, model, api_key


def _record_usage(token_stats: dict | None, usage) -> None:
    """把 OpenAI / Anthropic 的 usage 物件寫進 token_stats（api_in / api_out）。"""
    if token_stats is None or usage is None:
        return
    inp = getattr(usage, "prompt_tokens", None)
    if inp is None:
        inp = getattr(usage, "input_tokens", None)
    out = getattr(usage, "completion_tokens", None)
    if out is None:
        out = getattr(usage, "output_tokens", None)
    if inp is not None or out is not None:
        token_stats["api_in"] = token_stats.get("api_in", 0) + int(inp or 0)
        token_stats["api_out"] = token_stats.get("api_out", 0) + int(out or 0)


# ── Anthropic 相容 ─────────────────────────────────────────

def _anthropic_client(base_url: str, api_key: str):
    from anthropic import AsyncAnthropic
    return AsyncAnthropic(api_key=api_key, base_url=base_url or None)


async def _anthropic_once(prompt, system, model, max_tokens, base_url, api_key, token_stats) -> str:
    client = _anthropic_client(base_url, api_key)
    kwargs = {
        "model": model,
        "max_tokens": max_tokens or _DEFAULT_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        kwargs["system"] = system
    msg = await client.messages.create(**kwargs)
    _record_usage(token_stats, getattr(msg, "usage", None))
    return "".join(
        getattr(b, "text", "") for b in (msg.content or []) if getattr(b, "type", None) == "text"
    )


async def _anthropic_stream(prompt, system, model, base_url, api_key) -> AsyncIterator[str]:
    client = _anthropic_client(base_url, api_key)
    kwargs = {
        "model": model,
        "max_tokens": _DEFAULT_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        kwargs["system"] = system
    async with client.messages.stream(**kwargs) as stream:
        async for text in stream.text_stream:
            if text:
                yield text


# ── OpenAI 相容（含 DeepSeek 等）─────────────────────────────

def _openai_client(base_url: str, api_key: str):
    from openai import AsyncOpenAI
    return AsyncOpenAI(api_key=api_key, base_url=base_url or None)


def _openai_messages(prompt: str, system: str | None) -> list[dict]:
    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    return msgs


async def _openai_once(prompt, system, model, max_tokens, base_url, api_key, token_stats) -> str:
    client = _openai_client(base_url, api_key)
    resp = await client.chat.completions.create(
        model=model,
        messages=_openai_messages(prompt, system),
        max_tokens=max_tokens or _DEFAULT_MAX_TOKENS,
    )
    _record_usage(token_stats, getattr(resp, "usage", None))
    return (resp.choices[0].message.content or "") if resp.choices else ""


async def _openai_stream(prompt, system, model, base_url, api_key) -> AsyncIterator[str]:
    client = _openai_client(base_url, api_key)
    stream = await client.chat.completions.create(
        model=model,
        messages=_openai_messages(prompt, system),
        max_tokens=_DEFAULT_MAX_TOKENS,
        stream=True,
    )
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        text = getattr(delta, "content", None)
        if text:
            yield text


# ── 公開入口（簽名對齊 claude_code_client）─────────────────────

async def run_once(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,  # noqa: ARG001 — api 模式改用 tier 選模型，不吃 Claude 模型 id
    max_tokens: int | None = None,
    token_stats: dict | None = None,
    tier: str | None = None,
) -> str:
    protocol, base_url, mdl, api_key = _resolve(tier)
    try:
        if protocol == "anthropic":
            return await _anthropic_once(prompt, system, mdl, max_tokens, base_url, api_key, token_stats)
        return await _openai_once(prompt, system, mdl, max_tokens, base_url, api_key, token_stats)
    except Exception as exc:
        logger.error("[custom_api run_once] %s 端點呼叫失敗：%r", protocol, exc, exc_info=True)
        raise


async def run_stream(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,  # noqa: ARG001 — api 模式改用 tier 選模型，不吃 Claude 模型 id
    history: list[dict] | None = None,
    tier: str | None = None,
) -> AsyncIterator[str]:
    protocol, base_url, mdl, api_key = _resolve(tier)
    # 把歷史對話序列化進 prompt（與 claude_code_client.run_stream 同策略）
    full_prompt = prompt
    if history:
        turns = [
            f"[{'使用者' if m.get('role') == 'user' else '助理'}]: {m.get('content', '')}"
            for m in history
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        if turns:
            full_prompt = "（前次對話）\n" + "\n".join(turns) + "\n\n（本次問題）\n" + prompt

    if protocol == "anthropic":
        async for t in _anthropic_stream(full_prompt, system, mdl, base_url, api_key):
            yield t
    else:
        async for t in _openai_stream(full_prompt, system, mdl, base_url, api_key):
            yield t
