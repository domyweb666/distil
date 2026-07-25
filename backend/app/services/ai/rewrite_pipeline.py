"""改稿流水線前兩站：古典風格改寫、反 AI 味＋刪字。

每站一次 LLM 呼叫＋內容保護驗收；沒過帶著問題清單重試一次，再沒過回
(None, 失敗原因)——呼叫端據此中止整條流水線並把原因交給使用者，草稿不落
任何變更。額度上限（ClaudeUsageLimitError）一律往外拋，讓 job 層翻成
「幾點恢復」的人話。第三站「套風格」直接復用 writing_style_service.polish_draft。
"""

import logging

from app.config import settings
from app.services.ai.claude_code_client import ClaudeUsageLimitError, run_once
from app.services.ai.rewrite_pipeline_prompts import build_classic_prompt, build_deai_trim_prompt
from app.services.ai.writing_style_service import _clean_markdown_output, validate_polished_draft

logger = logging.getLogger(__name__)


async def _rewrite_call(prompt: str, reference_length: int, token_stats: dict | None) -> str:
    """單站呼叫。逾時走流水線自己的旋鈕：背景 job 沒人在等，比同步潤飾的
    240s 寬鬆（4000 字正文的古典站實測 240s 跑不完）。"""
    max_out = min(32000, int(reference_length * 1.8) + 1200)
    result = await run_once(
        prompt,
        model=settings.writing_style_model,
        max_tokens=max_out,
        token_stats=token_stats,
        timeout_seconds=settings.rewrite_stage_timeout_seconds,
    )
    return _clean_markdown_output(result)


async def _guarded_pass(
    label: str,
    build_prompt,
    validate_against: str,
    reference_length: int,
    token_stats: dict | None,
) -> tuple[str | None, str]:
    """跑一站：驗收沒過就帶問題清單重試一次。

    回傳 (結果, 失敗原因)。成功時原因為空字串；失敗原因是給使用者看的
    人話（逾時就說逾時、保護項目掉了就列出來），別再讓人猜。
    """
    first_error = ""
    try:
        candidate = await _rewrite_call(build_prompt(None), reference_length, token_stats)
    except ClaudeUsageLimitError:
        raise  # 額度問題要讓使用者看到「幾點恢復」，不能吞成籠統的失敗
    except Exception as exc:
        logger.error("%s第一次呼叫失敗: %s", label, exc)
        first_error = str(exc)
        candidate = ""

    issues = validate_polished_draft(validate_against, candidate) if candidate else [first_error or "輸出為空"]
    if candidate and not issues:
        return candidate, ""

    logger.warning("%s未通過，重試一次：%s", label, "；".join(issues))
    try:
        retried = await _rewrite_call(build_prompt(issues if candidate else None), reference_length, token_stats)
    except ClaudeUsageLimitError:
        raise
    except Exception as exc:
        logger.error("%s保護性重試失敗: %s", label, exc)
        return None, f"{label}兩次呼叫都失敗（{exc}）"
    retry_issues = validate_polished_draft(validate_against, retried)
    if retry_issues:
        logger.error("%s重試仍未通過，中止：%s", label, "；".join(retry_issues))
        return None, f"{label}重試仍未通過內容保護：" + "；".join(retry_issues[:3])
    return retried, ""


async def classic_pass(content: str, token_stats: dict | None = None) -> tuple[str | None, str]:
    """第一站：A 稿改 B 稿（對象感、口語化、補邏輯、具體化、語氣校準）。"""
    content = (content or "").strip()
    if not content:
        return None, "沒有內容可改"
    if len(content) > settings.writing_style_max_chars:
        logger.warning("草稿長度 %d 超過改稿上限，拒絕", len(content))
        return None, f"草稿長度 {len(content)} 超過改稿上限 {settings.writing_style_max_chars}"
    return await _guarded_pass(
        "古典風格改寫",
        lambda issues: build_classic_prompt(content, retry_issues=issues),
        validate_against=content,
        reference_length=len(content),
        token_stats=token_stats,
    )


async def deai_trim_pass(
    original: str, candidate: str, token_stats: dict | None = None
) -> tuple[str | None, str]:
    """第二站：反 AI 味＋刪贅字，只減不加。

    `original` 是進流水線前的原稿——守則 F 區「原稿有的對仗是作者聲音」
    的對照基準；`candidate` 是上一站的產物。驗收拿 candidate 當基準
    （保護項目經第一站驗收後與原稿等價，鏈式傳遞）。
    """
    original = (original or "").strip()
    candidate = (candidate or "").strip()
    if not candidate:
        return None, "上一站沒有產出內容"
    return await _guarded_pass(
        "反AI刪字",
        lambda issues: build_deai_trim_prompt(original, candidate, retry_issues=issues),
        validate_against=candidate,
        reference_length=len(candidate),
        token_stats=token_stats,
    )
