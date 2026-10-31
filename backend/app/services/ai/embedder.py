"""
OpenAI text-embedding-3-small for vector similarity.
Uses the smaller/cheaper model (1536 dims) which is sufficient for note linking.
"""
import logging
import time
from app.config import settings

logger = logging.getLogger(__name__)

_client = None
_disabled = False
_disable_reason = ""
_consecutive_failures = 0
_cooldown_until = 0.0

# 連續失敗到這個次數就進冷卻，之後自動恢復（非致命錯誤多半是網路／5xx／逾時）
_FAILURE_THRESHOLD = 3
_FAILURE_COOLDOWN_SECONDS = 120.0


def _get_client():
    global _client
    if _client is None:
        from openai import AsyncOpenAI
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def reset():
    """Reset disabled state — call after API key changes."""
    global _disabled, _client, _disable_reason, _consecutive_failures, _cooldown_until
    _disabled = False
    _client = None
    _disable_reason = ""
    _consecutive_failures = 0
    _cooldown_until = 0.0
    logger.info("OpenAI embedding client reset")


def embedding_service_paused() -> bool:
    """embedding 目前不可用（缺金鑰／金鑰失效／連續失敗冷卻中）。

    linking worker 靠這個旗標讓路。缺金鑰過去不算「暫停」，但拿不到向量的筆記在
    Stage 2 會照樣被放行成 ready 且 embedding 留 NULL，而 _pick_one_unlinked 正好
    把「ready 且無 embedding」當舊版待連結重撿——於是零間隔熱迴圈：筆記永遠顯示
    「連結中」、每輪再噴 4 個 note_status_changed SSE 把前端通知洗版
    （2026-08-16，codex/api 模式沒填 OpenAI 金鑰時必踩）。
    """
    if not settings.openai_api_key:
        return True
    if time.monotonic() < _cooldown_until:
        return True
    return _disabled


def embedding_pause_reason() -> str:
    if not settings.openai_api_key:
        return "未設定 OpenAI API key（筆記連結與語意搜尋需要它）"
    remaining = _cooldown_until - time.monotonic()
    if remaining > 0:
        return f"連續呼叫失敗，冷卻中（約 {max(1, int(remaining))} 秒後自動重試）"
    return _disable_reason or ""


def embedding_paused_by_error() -> bool:
    """只算「呼叫失敗被停用」。缺金鑰不算——那要去設定頁填金鑰，reset() 救不了。"""
    return _disabled


def _note_failure(reason: str) -> None:
    """非致命失敗計數；連續失敗到門檻就進冷卻，避免 worker 熱迴圈重試同一批筆記。"""
    global _consecutive_failures, _cooldown_until
    _consecutive_failures += 1
    if _consecutive_failures >= _FAILURE_THRESHOLD:
        _cooldown_until = time.monotonic() + _FAILURE_COOLDOWN_SECONDS
        logger.warning(
            "OpenAI embedding 連續失敗 %d 次，冷卻 %.0f 秒：%s",
            _consecutive_failures, _FAILURE_COOLDOWN_SECONDS, reason,
        )


async def generate_embedding(text: str) -> list[float] | None:
    global _disabled, _disable_reason, _consecutive_failures, _cooldown_until

    if not settings.openai_api_key:
        logger.debug("OpenAI embedding 跳過：未設定 API key")
        return None

    if not text:
        return None

    if _disabled:
        logger.debug(f"OpenAI embedding 跳過（已停用）：{_disable_reason}")
        return None

    if time.monotonic() < _cooldown_until:
        logger.debug("OpenAI embedding 跳過：連續失敗冷卻中")
        return None

    try:
        client = _get_client()
        response = await client.embeddings.create(
            model="text-embedding-3-small",
            input=text[:5000],
            dimensions=1536,
        )
        logger.info(f"OpenAI embedding 成功，向量長度={len(response.data[0].embedding)}")
        _consecutive_failures = 0
        _cooldown_until = 0.0
        return response.data[0].embedding
    except Exception as exc:
        err_str = str(exc)
        if "401" in err_str or "invalid_api_key" in err_str:
            _disabled = True
            _disable_reason = "API key 無效"
            logger.warning("OpenAI embedding 停用：API key 無效。請在設定頁面更新 OpenAI API key。")
        elif "403" in err_str:
            _disabled = True
            _disable_reason = "無此模型權限"
            logger.warning("OpenAI embedding 停用：帳號無權限。請確認 OpenAI 帳號已加值並有 API 使用額度。")
        elif "model_not_found" in err_str:
            _disabled = True
            _disable_reason = "找不到模型"
            logger.warning("OpenAI embedding 停用：模型不存在。")
        elif "insufficient_quota" in err_str or "billing" in err_str:
            _disabled = True
            _disable_reason = "額度不足"
            logger.warning("OpenAI embedding 停用：額度不足。請在 OpenAI 加值。")
        else:
            logger.error(f"OpenAI embedding 失敗：{exc}")
            _note_failure(err_str[:200])
        return None
