"""
OpenAI text-embedding-3-small for vector similarity.
Uses the smaller/cheaper model (1536 dims) which is sufficient for note linking.
"""
import logging
from app.config import settings

logger = logging.getLogger(__name__)

_client = None
_disabled = False
_disable_reason = ""


def _get_client():
    global _client
    if _client is None:
        from openai import AsyncOpenAI
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def reset():
    """Reset disabled state — call after API key changes."""
    global _disabled, _client, _disable_reason
    _disabled = False
    _client = None
    _disable_reason = ""
    logger.info("OpenAI embedding client reset")


def embedding_service_paused() -> bool:
    """因金鑰／額度等已停用 embedding（避免連結 worker 空轉同一批筆記）。"""
    return _disabled


def embedding_pause_reason() -> str:
    return _disable_reason or ""


async def generate_embedding(text: str) -> list[float] | None:
    global _disabled, _disable_reason

    if not settings.openai_api_key:
        logger.debug("OpenAI embedding 跳過：未設定 API key")
        return None

    if not text:
        return None

    if _disabled:
        logger.debug(f"OpenAI embedding 跳過（已停用）：{_disable_reason}")
        return None

    try:
        client = _get_client()
        response = await client.embeddings.create(
            model="text-embedding-3-small",
            input=text[:5000],
            dimensions=1536,
        )
        logger.info(f"OpenAI embedding 成功，向量長度={len(response.data[0].embedding)}")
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
        return None
