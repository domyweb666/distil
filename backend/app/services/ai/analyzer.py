"""
Claude-powered note analysis.
Returns: concept_count, abstract_weight, summary.
"""
import json
import logging

from app.config import settings
from app.services.ai.llm_prompts import ANALYSIS_PROMPT
from app.services.ai.claude_code_client import run_once, ClaudeUsageLimitError

logger = logging.getLogger(__name__)


async def analyze_note(text: str, token_stats: dict | None = None) -> dict:
    logger.info(f"[analyze_note] text_len={len(text)}")

    # 短筆記（<100 字元，約 50 中文字）跳過 Claude，用本地 heuristic 省錢
    if len(text.strip()) < 100:
        logger.info("[analyze_note] 短筆記，跳過 Claude 改用本地分析")
        if token_stats is not None:
            token_stats["proxy"] = token_stats.get("proxy", 0) + len(text)
        return _short_note_analysis(text)

    try:
        # 用 replace 而非 .format()，避免 prompt 中的 JSON 大括號被誤判為 format 佔位符
        # 2000 字對 title/summary/tag 任務已夠；比 3000 省約 1/3 輸入 token
        prompt = ANALYSIS_PROMPT.replace("{text}", text[:2000])
        logger.info("[analyze_note] Calling Claude via Agent SDK...")
        raw = await run_once(
            prompt,
            model=settings.analyzer_model,
            tier="low",
            max_tokens=2048,
            token_stats=token_stats,
        )
        raw = raw.strip()
        logger.info(f"[analyze_note] Claude responded: {raw[:120]}")

        # 從回應中抓出第一個完整的 JSON 物件
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start == -1 or end <= start:
            logger.warning(f"[analyze_note] No JSON in response: {raw[:200]}")
            return _fallback_analysis(text)

        raw = raw[start:end]

        try:
            result = json.loads(raw)
        except json.JSONDecodeError as json_err:
            logger.error(f"[analyze_note] JSON parse error: {json_err} | raw={raw[:200]}")
            return _fallback_analysis(text)

        if not isinstance(result, dict):
            logger.warning(f"[analyze_note] Non-dict result: {type(result)}")
            return _fallback_analysis(text)

        raw_tags = result.get("tags")
        tags: list[str] = []
        if isinstance(raw_tags, list):
            tags = [t for t in raw_tags if isinstance(t, str) and t.strip()][:8]

        logger.info(f"[analyze_note] OK title={result.get('title')} tags={tags}")
        return {
            "is_junk": bool(result.get("is_junk", False)),
            "junk_reason": result.get("junk_reason"),
            "title": result.get("title"),
            "concept_count": int(result.get("concept_count", 1)),
            "abstract_weight": float(result.get("abstract_weight", 0.5)),
            "summary": result.get("summary", text[:200]),
            "tags": tags,
        }
    except (ClaudeUsageLimitError, TimeoutError):
        # 額度耗盡 / 呼叫逾時是暫時性系統狀態，不是這篇筆記的內容問題：
        # 往上拋，讓 process_note 擱置為 pending、熔斷器暫停佇列（不要吞成 fallback 靜默入庫）。
        raise
    except Exception as exc:
        logger.error(f"[analyze_note] Exception: {type(exc).__name__}: {exc}")
        if token_stats is not None:
            token_stats["proxy"] = token_stats.get("proxy", 0) + len(text)
        return _fallback_analysis(text, error=str(exc))


def _short_note_analysis(text: str) -> dict:
    """短筆記本地分析：不呼叫 Claude，直接用原文當摘要。"""
    import re
    chinese = len(re.findall(r'[\u4e00-\u9fff]', text))
    total_words = chinese + len(re.findall(r'\b[a-zA-Z]+\b', text))
    preview = text.strip()[:80]
    return {
        "is_junk": total_words < 3,
        "junk_reason": "內容過短" if total_words < 3 else None,
        "title": None,
        "concept_count": max(1, total_words // 20),
        "abstract_weight": 0.3,
        "summary": preview if total_words >= 3 else None,
        "tags": [],
    }


def _fallback_analysis(text: str, error: str = "") -> dict:
    import re
    chinese = len(re.findall(r'[\u4e00-\u9fff]', text))
    total_words = chinese + len(re.findall(r'\b[a-zA-Z]+\b', text))
    preview = text[:120].strip() + ("…" if len(text) > 120 else "")
    return {
        "is_junk": False,
        "junk_reason": None,
        "title": None,
        "concept_count": max(1, total_words // 50),
        "abstract_weight": 0.5,
        "summary": preview,
        "tags": [],
        "api_failed": True,
        "api_error": error,
    }
