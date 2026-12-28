"""
語意向量的唯一入口。兩個引擎二選一（settings.embedding_provider）：
- openai：text-embedding-3-small，1536 維，需要金鑰
- local ：gte-multilingual-base，768 維，在使用者電腦上跑（見 local_embedder.py）

同一個筆記庫只能用一種：維度不同時 sqlite-vec 直接報錯，維度相同分數也沒有意義。
換引擎要全庫重算，走 embedding_switch.py。這個檔案裡的 _disabled 等狀態只屬於 OpenAI。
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

DIMS = {"openai": 1536, "local": 768}
MODEL_LABELS = {"openai": "text-embedding-3-small", "local": "gte-multilingual-base"}
MAX_CHARS = 5000

# 本機引擎的連續失敗冷卻（檔案損壞、記憶體不足），跟 OpenAI 的分開算
_local_failures = 0
_local_cooldown_until = 0.0


def _get_client():
    global _client
    if _client is None:
        from openai import AsyncOpenAI
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def reset():
    """Reset disabled state — call after API key changes."""
    global _disabled, _client, _disable_reason, _consecutive_failures, _cooldown_until
    global _local_failures, _local_cooldown_until
    _local_failures = 0
    _local_cooldown_until = 0.0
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
    return provider_paused(settings.embedding_provider)


def provider_paused(provider: str) -> bool:
    if provider == "local":
        from app.services.ai import local_embedder
        return not local_embedder.is_installed() or time.monotonic() < _local_cooldown_until
    if not settings.openai_api_key:
        return True
    if time.monotonic() < _cooldown_until:
        return True
    return _disabled


def provider_hard_paused(provider: str) -> bool:
    """等待也不會好的暫停：缺金鑰、金鑰失效、額度不足、模型沒下載。冷卻不算。"""
    if provider == "local":
        from app.services.ai import local_embedder
        return not local_embedder.is_installed()
    return not settings.openai_api_key or _disabled


def embedding_pause_reason() -> str:
    return provider_pause_reason(settings.embedding_provider)


def provider_pause_reason(provider: str) -> str:
    if provider == "local":
        from app.services.ai import local_embedder
        if not local_embedder.is_installed():
            return "本機語意模型還沒下載（到設定頁下載，或改用 OpenAI）"
        remaining = _local_cooldown_until - time.monotonic()
        return f"本機模型連續失敗，約 {max(1, int(remaining))} 秒後自動重試" if remaining > 0 else ""
    if not settings.openai_api_key:
        return "未設定 OpenAI API key（筆記連結與語意搜尋需要它）"
    remaining = _cooldown_until - time.monotonic()
    if remaining > 0:
        return f"連續呼叫失敗，冷卻中（約 {max(1, int(remaining))} 秒後自動重試）"
    return _disable_reason or ""


def embedding_paused_by_error() -> bool:
    """只算「呼叫失敗被停用」。缺金鑰不算——那要去設定頁填金鑰，reset() 救不了。"""
    return settings.embedding_provider == "openai" and _disabled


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
    """用目前的引擎算向量；引擎不可用或呼叫失敗回 None。"""
    return await embed_with(settings.embedding_provider, text)


async def embed_with(provider: str, text: str) -> list[float] | None:
    """指定引擎算向量。只有換引擎的重算工作需要指定，其他地方一律走 generate_embedding。"""
    if provider == "local":
        return await _embed_local(text)
    return await _embed_openai(text)


async def _embed_local(text: str) -> list[float] | None:
    global _local_failures, _local_cooldown_until
    if not text or provider_paused("local"):
        return None
    from app.services.ai import local_embedder
    try:
        vec = await local_embedder.embed(text[:MAX_CHARS])
        _local_failures = 0
        return vec
    except Exception as exc:
        logger.error("本機 embedding 失敗：%s", exc)
        _local_failures += 1
        if _local_failures >= _FAILURE_THRESHOLD:
            _local_cooldown_until = time.monotonic() + _FAILURE_COOLDOWN_SECONDS
            _local_failures = 0
        return None


async def _embed_openai(text: str) -> list[float] | None:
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
            input=text[:MAX_CHARS],
            dimensions=DIMS["openai"],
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
