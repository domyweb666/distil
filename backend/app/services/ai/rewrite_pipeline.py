"""改稿流水線前兩站：古典風格改寫、反 AI 味＋刪字。

每站一次 LLM 呼叫＋內容保護驗收；沒過帶著問題清單重試一次，再沒過回 None
（呼叫端據此中止整條流水線，草稿不落任何變更）。第三站「套風格」直接復用
writing_style_service.polish_draft，不在此檔重寫。
"""

import logging

from app.config import settings
from app.services.ai.claude_code_client import run_once
from app.services.ai.rewrite_pipeline_prompts import build_classic_prompt, build_deai_trim_prompt
from app.services.ai.writing_style_service import _clean_markdown_output, validate_polished_draft

logger = logging.getLogger(__name__)


async def _rewrite_call(prompt: str, reference_length: int, token_stats: dict | None) -> str:
    """單站呼叫：與風格潤飾同一顆模型與逾時上限（同屬整篇改寫）。"""
    max_out = min(32000, int(reference_length * 1.8) + 1200)
    result = await run_once(
        prompt,
        model=settings.writing_style_model,
        max_tokens=max_out,
        token_stats=token_stats,
        timeout_seconds=settings.writing_style_call_timeout_seconds,
    )
    return _clean_markdown_output(result)


async def _guarded_pass(
    label: str,
    build_prompt,
    validate_against: str,
    reference_length: int,
    token_stats: dict | None,
) -> str | None:
    """跑一站：驗收沒過就帶問題清單重試一次，仍沒過回 None。"""
    try:
        candidate = await _rewrite_call(build_prompt(None), reference_length, token_stats)
    except Exception as exc:
        logger.error("%s第一次呼叫失敗: %s", label, exc)
        candidate = ""

    issues = validate_polished_draft(validate_against, candidate)
    if not issues:
        return candidate

    logger.warning("%s未通過內容保護，重試一次：%s", label, "；".join(issues))
    try:
        retried = await _rewrite_call(build_prompt(issues), reference_length, token_stats)
    except Exception as exc:
        logger.error("%s保護性重試失敗: %s", label, exc)
        return None
    retry_issues = validate_polished_draft(validate_against, retried)
    if retry_issues:
        logger.error("%s重試仍未通過，中止：%s", label, "；".join(retry_issues))
        return None
    return retried


async def classic_pass(content: str, token_stats: dict | None = None) -> str | None:
    """第一站：A 稿改 B 稿（對象感、口語化、補邏輯、具體化、語氣校準）。"""
    content = (content or "").strip()
    if not content:
        return None
    if len(content) > settings.writing_style_max_chars:
        logger.warning("草稿長度 %d 超過改稿上限，拒絕", len(content))
        return None
    return await _guarded_pass(
        "古典風格改寫",
        lambda issues: build_classic_prompt(content, retry_issues=issues),
        validate_against=content,
        reference_length=len(content),
        token_stats=token_stats,
    )


async def deai_trim_pass(
    original: str, candidate: str, token_stats: dict | None = None
) -> str | None:
    """第二站：反 AI 味＋刪贅字，只減不加。

    `original` 是進流水線前的原稿——守則 F 區「原稿有的對仗是作者聲音」
    的對照基準；`candidate` 是上一站的產物。驗收拿 candidate 當基準
    （保護項目經第一站驗收後與原稿等價，鏈式傳遞）。
    """
    original = (original or "").strip()
    candidate = (candidate or "").strip()
    if not candidate:
        return None
    return await _guarded_pass(
        "反AI刪字",
        lambda issues: build_deai_trim_prompt(original, candidate, retry_issues=issues),
        validate_against=candidate,
        reference_length=len(candidate),
        token_stats=token_stats,
    )
