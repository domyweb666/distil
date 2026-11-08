"""
Thin wrapper around Claude Agent SDK for Claude Code subscription-based LLM calls.
Replaces direct Anthropic API (anthropic.AsyncAnthropic) — uses the local `claude` CLI
(Max/Pro subscription) so no API key is needed.

Public API:
  is_available()      → bool
  run_once(...)       → str           (non-streaming, for analyzer/connector/draft)
  run_stream(...)     → AsyncIterator (streaming, for chat SSE endpoint)
  _record_llm_tokens(token_stats, result_msg)  (shared util; also imported by draft_generator)
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from typing import AsyncIterator, Any

import anyio
from claude_agent_sdk import (
    query, ClaudeAgentOptions, AssistantMessage, ResultMessage, TextBlock, RateLimitEvent,
    StreamEvent,
)

logger = logging.getLogger(__name__)


class ClaudeUsageLimitError(RuntimeError):
    """Claude 訂閱用量達上限（rate limit status == rejected）。

    撞到時 CLI 不會回錯、只會無聲重試到天荒地老（長輸出呼叫因此像卡死，
    2026-07-08~11 自動生成零產出的真因）。改成立刻拋錯，讓上層跳過並冷卻。
    `resets_at`（unix ts，可為 None）給 worker 算精準冷卻用。"""

    def __init__(self, message: str, resets_at: int | None = None):
        super().__init__(message)
        self.resets_at = resets_at


# 最新一次 RateLimitEvent 的快照（跨 run_once / run_stream 共用）。
# CLI 每次呼叫都會回報額度狀態，這裡留最後一筆給 worker 做「撞牆前讓路」判斷、
# 給狀態端點做前台額度顯示。純記憶體，重啟歸零。
_latest_rate_limit: dict = {}


def _record_rate_limit(ri: Any) -> None:
    import time as _time
    _latest_rate_limit.update({
        "status": ri.status,
        "rate_limit_type": ri.rate_limit_type,
        "utilization": ri.utilization,
        "resets_at": ri.resets_at,
        "overage_status": ri.overage_status,
        "captured_at": _time.time(),
    })


def get_rate_limit_snapshot() -> dict:
    """最近一次 CLI 回報的額度狀態（空 dict＝本次啟動後還沒有任何 LLM 呼叫）。"""
    # Claude 的 warning 不能在使用者切到 Codex 後繼續擋住另一個額度池。
    from app.config import settings as _settings
    if _settings.ai_mode != "claude_code":
        return {}
    return dict(_latest_rate_limit)

# overage_status == "rejected" 的原因要分開對待：org_level_disabled 只是「帳號沒開
# 加購用量」的固定設定（每次呼叫都會回報，跟額度剩多少無關），當成耗盡來 warning
# 會整天誤報；真的燒完加購額度（2026-07-08~11 事故）才值得 warning。
# 兩者都只記一次，避免批次生成時洗版。
_OVERAGE_LOGGED: set[str] = set()


def _log_overage_rejected(reason: Any) -> None:
    key = str(reason or "unknown")
    if key in _OVERAGE_LOGGED:
        return
    _OVERAGE_LOGGED.add(key)
    if key == "org_level_disabled":
        logger.info(
            "[run_once] 帳號未啟用加購用量（overage rejected: org_level_disabled）— "
            "平時無影響；方案額度用完時呼叫會直接停止，額度重置後恢復"
        )
    else:
        logger.warning(
            "[run_once] 加購額度不可用（overage rejected: %s）— "
            "達方案上限後長輸出可能極慢或直接失敗", key,
        )


# SDK「Control request timeout: initialize」= CLI subprocess 起不來（併發搶資源），
# 發生在任何 token 產生之前，重試安全。實例：2026-07-02 風格潤飾在背景 worker
# 同時 spawn 5 個 claude.exe 時踩到，重試一次即成功。
_INIT_TIMEOUT_MARKER = "Control request timeout: initialize"
_INIT_TIMEOUT_RETRIES = 2

# 工具已全關（allowed_tools=[]），單一 assistant 回覆即一個 turn。長草稿（>~1萬字）
# 會被單 turn 的 output 上限截斷、需接續下一 turn 才寫得完；max_turns=1 在此時拋
# "Reached maximum number of turns (1)"（Leiden 大配對草稿 ~60% 失敗的根因）。
# 放寬讓長輸出跨 turn 續寫；因無工具，turn 僅為輸出接續、不會有 agentic 迴圈。
# 短呼叫（analyzer/connector）本來就 1 turn 自然結束，不受影響。
_MAX_TURNS = 12


def is_available() -> bool:
    """Return True if the claude CLI is reachable (Agent SDK requires it)."""
    from app.desktop_env import augment_path_for_gui
    # macOS/Windows：使用者可能開著 Distil 才去裝 claude，偵測前重掃 PATH 免重開 app
    augment_path_for_gui()
    return shutil.which("claude") is not None


def _record_llm_tokens(token_stats: dict | None, result_msg: Any) -> None:
    """
    Extract token usage from a ResultMessage into the token_stats accumulator.
    Falls back to a proxy counter when the SDK does not report token counts
    (e.g. subscription usage where cost tracking is not exposed).
    """
    if token_stats is None:
        return
    usage: dict = getattr(result_msg, "usage", None) or {}
    model_usage: dict = getattr(result_msg, "model_usage", None) or {}
    combined = {**model_usage, **usage}  # usage takes precedence over model_usage
    inp = combined.get("input_tokens")
    out = combined.get("output_tokens")
    if inp is not None:
        token_stats["api_in"] = token_stats.get("api_in", 0) + int(inp)
        token_stats["api_out"] = token_stats.get("api_out", 0) + int(out or 0)
    else:
        # Subscription mode — token counts not exposed; increment call counter
        token_stats["proxy"] = token_stats.get("proxy", 0) + 1


def _agent_options(
    system: str | None,
    model: str | None,
    max_thinking_tokens: int | None = None,
) -> ClaudeAgentOptions:
    """run_once / run_stream 共用的 SDK 選項：關掉所有工具、固定回合上限；
    max_thinking_tokens 有給才傳（None 維持 CLI 預設行為）。"""
    kwargs: dict = dict(
        system_prompt=system,
        model=model,
        allowed_tools=[],   # disable all agentic tool use
        max_turns=_MAX_TURNS,
    )
    if max_thinking_tokens is not None:
        kwargs["max_thinking_tokens"] = int(max_thinking_tokens)
    return ClaudeAgentOptions(**kwargs)


async def run_once(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    max_tokens: int | None = None,  # noqa: ARG001 — accepted for API compat, not enforced
    token_stats: dict | None = None,
    tier: str | None = None,
    timeout_seconds: float | None = None,
    max_thinking_tokens: int | None = None,
) -> str:
    """
    One-shot Claude query via Agent SDK. Returns complete response text.
    Used by: analyzer.py, connector.py, draft_generator.py

    `tier`（low/mid/high）僅在 api 模式進階時決定用哪一檔自訂模型；Claude Code 模式忽略。
    `max_thinking_tokens`：Claude Code 模式的 extended thinking 預算，0 = 關掉。CLI 預設會開
    thinking，一次「判 10 對筆記有沒有關聯」的小任務實測吐 8,600 個 thinking token、70 秒；
    關掉變 200 token、4 秒（2026-11-08）。結構化小任務（連結驗證、分類）請傳 0；
    寫文章這類要品質的留 None（跟 CLI 預設一樣）。api / codex 模式忽略此參數。

    Raises exceptions on SDK failure — callers should catch and fall back.
    """
    # api 模式：轉給自訂端點 client（OpenAI / Anthropic 相容）
    from app.config import settings as _settings
    if _settings.ai_mode == "api":
        from app.services.ai import custom_api_client
        return await custom_api_client.run_once(
            prompt, system=system, model=model, max_tokens=max_tokens,
            token_stats=token_stats, tier=tier,
        )
    if _settings.ai_mode == "codex_cli":
        from app.services.ai import codex_cli_client
        try:
            return await codex_cli_client.run_once(
                prompt, system=system, model=model, max_tokens=max_tokens,
                token_stats=token_stats, tier=tier, timeout_seconds=timeout_seconds,
            )
        except codex_cli_client.CodexUsageLimitError as exc:
            # Keep the existing public exception contract used by workers.
            raise ClaudeUsageLimitError(f"Codex 用量已達上限：{exc}") from exc

    opts = _agent_options(system, model, max_thinking_tokens)
    # 逾時：用 anyio.move_on_after（在當前 task 內裝 cancel scope，靠 anyio 原生取消），
    # 不用 asyncio.wait_for——後者把 query() 丟到另一個 task 再取消，會破壞 claude-agent-sdk
    # (anyio) 的 cancel scope / task group，當場 deadlock（2026-07-06 卡死真因，見 lessons）。
    # 逾時就放棄本次 → 上層 try/except 跳過該篇、下輪重試，卡住的 claude.exe 不再凍結整批。
    # 呼叫端傳了 timeout_seconds（如風格潤飾的 240s）就用它，否則吃全域預設；
    # 之前這個參數在 claude_code 模式被無聲忽略，潤飾單次呼叫最壞會跑到全域的 1800s。
    timeout = (
        timeout_seconds
        if timeout_seconds and timeout_seconds > 0
        else _settings.claude_call_timeout_seconds
    )
    for attempt in range(_INIT_TIMEOUT_RETRIES + 1):
        parts: list[str] = []
        try:
            with anyio.move_on_after(timeout if timeout > 0 else float("inf")) as scope:
                async for msg in query(prompt=prompt, options=opts):
                    if isinstance(msg, AssistantMessage):
                        for block in msg.content:
                            if isinstance(block, TextBlock):
                                parts.append(block.text)
                    elif isinstance(msg, RateLimitEvent):
                        ri = msg.rate_limit_info
                        _record_rate_limit(ri)
                        if ri.status == "rejected":
                            reset = ""
                            if ri.resets_at:
                                import datetime as _dt
                                reset = _dt.datetime.fromtimestamp(ri.resets_at).strftime(
                                    "，%m/%d %H:%M 重置")
                            raise ClaudeUsageLimitError(
                                f"Claude 用量已達上限（{ri.rate_limit_type or 'rate limit'}）{reset}",
                                resets_at=ri.resets_at,
                            )
                        if ri.overage_status == "rejected":
                            _log_overage_rejected(ri.overage_disabled_reason)
                    elif isinstance(msg, ResultMessage):
                        _record_llm_tokens(token_stats, msg)
                        if msg.is_error:
                            raise RuntimeError(
                                f"Claude Code SDK returned error: {msg.errors or msg.result}"
                            )
            if scope.cancelled_caught:
                raise TimeoutError(f"[run_once] Claude 呼叫超過 {timeout:.0f}s 未完成，放棄本次")
        except Exception as exc:
            # SDK init timeout 發生在 CLI subprocess spawn 階段（尚未燒 token），
            # 多為並發 claude.exe 搶資源的暫時性失敗 → 退避後重試
            if _INIT_TIMEOUT_MARKER in str(exc) and attempt < _INIT_TIMEOUT_RETRIES:
                delay = 2.0 * (attempt + 1)
                logger.warning(
                    "[run_once] SDK init timeout（第 %d/%d 次），%.0fs 後重試",
                    attempt + 1, _INIT_TIMEOUT_RETRIES, delay,
                )
                await asyncio.sleep(delay)
                continue
            # SDK's CLIConnectionError often wraps an OSError with empty __str__,
            # producing "Failed to start Claude Code: " — log full traceback + cause
            # so the real subprocess spawn error is visible.
            cause = exc.__cause__
            logger.error(
                "[run_once] %s: %r | cause=%s: %r",
                type(exc).__name__, exc, type(cause).__name__ if cause else None, cause,
                exc_info=True,
            )
            raise
        return "".join(parts)
    raise RuntimeError("unreachable")  # for 迴圈必 return 或 raise，此行僅安撫型別檢查


async def run_stream(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    history: list[dict] | None = None,
    tier: str | None = None,
) -> AsyncIterator[str]:
    """
    Streaming Claude query via Agent SDK. Yields text chunks as they arrive.
    Used by: chat.py SSE endpoint.

    `tier`（low/mid/high）僅在 api 模式進階時決定用哪一檔自訂模型；Claude Code 模式忽略。

    History serialisation: the Agent SDK query() is one-shot (stateless), so prior
    turns from the client are serialised into the prompt as a transcript.
    """
    # api 模式：轉給自訂端點 client（OpenAI / Anthropic 相容）
    from app.config import settings as _settings
    if _settings.ai_mode == "api":
        from app.services.ai import custom_api_client
        async for chunk in custom_api_client.run_stream(
            prompt, system=system, model=model, history=history, tier=tier,
        ):
            yield chunk
        return
    if _settings.ai_mode == "codex_cli":
        from app.services.ai import codex_cli_client
        try:
            async for chunk in codex_cli_client.run_stream(
                prompt, system=system, model=model, history=history, tier=tier,
            ):
                yield chunk
        except codex_cli_client.CodexUsageLimitError as exc:
            raise ClaudeUsageLimitError(f"Codex 用量已達上限：{exc}") from exc
        return

    full_prompt = prompt
    if history:
        turns = [
            f"[{'使用者' if m.get('role') == 'user' else '助理'}]: {m.get('content', '')}"
            for m in history
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        if turns:
            full_prompt = (
                "（前次對話）\n"
                + "\n".join(turns)
                + "\n\n（本次問題）\n"
                + prompt
            )

    opts = ClaudeAgentOptions(
        system_prompt=system,
        model=model,
        allowed_tools=[],
        # max_turns=1 會被 Opus 的 thinking 前置 turn 吃掉、正文全無就拋
        # "Reached maximum number of turns (1)"；工具全關時 turn 僅為輸出接續，
        # 比照 run_once 放寬（2026-07-26）。
        max_turns=_MAX_TURNS,
        # 逐字串流：沒開時 AssistantMessage 要等整段生成完才回來，
        # 前端會轉圈數十秒到數分鐘、看起來像卡死（2026-07-26）。
        include_partial_messages=True,
    )
    streamed_partial = False
    async for msg in query(prompt=full_prompt, options=opts):
        if isinstance(msg, StreamEvent):
            ev = msg.event
            if ev.get("type") == "content_block_delta":
                delta = ev.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    streamed_partial = True
                    yield delta["text"]
        elif isinstance(msg, AssistantMessage):
            # 已逐字吐過就不再重複整段（AssistantMessage 是同一內容的完成版）
            if not streamed_partial:
                for block in msg.content:
                    if isinstance(block, TextBlock):
                        yield block.text
        elif isinstance(msg, RateLimitEvent):
            # 聊天呼叫也更新額度快照（只記錄不攔截：串流失敗使用者當場看得到）
            _record_rate_limit(msg.rate_limit_info)
        elif isinstance(msg, ResultMessage) and msg.is_error:
            raise RuntimeError(
                f"Claude Code SDK returned error: {msg.errors or msg.result}"
            )
