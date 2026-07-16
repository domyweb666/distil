"""風格畫像、真實舊文取樣、草稿改寫與內容保護。"""

from collections import Counter
import logging
import re

from app.config import settings
from app.services.ai.claude_code_client import run_once
from app.services.ai.json_extract import extract_json
from app.services.ai.writing_style_prompts import (
    STYLE_EXTRACTION_PROMPT,
    build_polish_prompt,
    build_voice_review_prompt,
)

logger = logging.getLogger(__name__)


def _parse_json_object(text: str) -> dict | None:
    """從 LLM 回應中抽出第一個 JSON 物件。"""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)
    result = extract_json(cleaned, "object")
    return result if isinstance(result, dict) else None


def compute_readiness(sample_char_count: int, confidence: float) -> float:
    """綜合進度 = 樣本量分與模型信心分各半。"""
    target = max(1, settings.writing_style_target_chars)
    quantity = min(100.0, sample_char_count / target * 100.0)
    conf = max(0.0, min(100.0, float(confidence or 0.0)))
    return round(0.5 * quantity + 0.5 * conf, 1)


def profile_to_text(profile: dict) -> str:
    """把風格畫像攤平成改寫 prompt 可讀文字。"""
    if not profile:
        return "（尚無風格畫像）"
    labels = {
        "tone": "語氣",
        "sentence_style": "句式",
        "reasoning_cadence": "推演節奏",
        "vocabulary": "高頻語氣零件",
        "punctuation_habits": "標點習慣",
        "opening_habits": "開頭習慣",
        "ending_habits": "收尾習慣",
        "signature_moves": "招牌手法",
        "person_and_stance": "人稱與立場",
        "unlike_author": "不像作者的寫法（避免）",
        "verbatim_anchors": "逐字模仿錨點",
        "user_rules": "使用者固定規則",
    }
    lines: list[str] = []
    for key, label in labels.items():
        value = profile.get(key)
        if not value:
            continue
        if isinstance(value, list):
            value = "、".join(str(item) for item in value)
        lines.append(f"- {label}：{value}")
    return "\n".join(lines) if lines else "（風格畫像為空）"


def _stratified_excerpt(text: str, budget: int) -> str:
    """從單篇文章的開頭、中段與結尾平均取樣，避免只學到開場。"""
    text = text.strip()
    if not text or budget <= 0:
        return ""
    if len(text) <= budget:
        return text
    if budget < 12:
        return text[:budget]

    marker = "\n…\n"
    usable = max(3, budget - len(marker) * 2)
    first = usable // 3
    middle = usable // 3
    last = usable - first - middle
    center = len(text) // 2
    middle_start = max(first, center - middle // 2)
    middle_start = min(middle_start, len(text) - last - middle)
    return marker.join((text[:first], text[middle_start:middle_start + middle], text[-last:]))


def sample_voice_excerpts(sample_text: str, max_chars: int = 6000) -> str:
    """在多篇舊文之間分配額度，每篇再取開頭、中段與結尾。"""
    raw = (sample_text or "").strip()
    if not raw or max_chars <= 0:
        return ""
    if len(raw) <= max_chars:
        return raw

    documents = [part.strip() for part in re.split(r"\n\s*---+\s*\n", raw) if part.strip()]
    if not documents:
        documents = [raw]
    separator = "\n\n---\n\n"
    content_budget = max(1, max_chars - len(separator) * (len(documents) - 1))
    base, remainder = divmod(content_budget, len(documents))
    excerpts = [
        _stratified_excerpt(doc, base + (1 if index < remainder else 0))
        for index, doc in enumerate(documents)
    ]
    return separator.join(excerpts)[:max_chars]


async def extract_style_profile(
    sample_text: str,
    token_stats: dict | None = None,
) -> dict | None:
    """讀分層取樣後的舊文，產出完整風格畫像。"""
    sample = sample_voice_excerpts(sample_text, settings.writing_style_max_chars)
    if not sample:
        return None
    prompt = STYLE_EXTRACTION_PROMPT.replace("{sample_text}", sample)
    try:
        raw = await run_once(
            prompt,
            model=settings.writing_style_model,
            max_tokens=3000,
            token_stats=token_stats,
        )
    except Exception as exc:
        logger.error("風格萃取 LLM 呼叫失敗: %s", exc)
        return None
    profile = _parse_json_object(raw)
    if not isinstance(profile, dict):
        logger.error("風格萃取回傳非 JSON: %r", (raw or "")[:200])
        return None
    return profile


def _protected_items(text: str) -> dict[str, Counter[str]]:
    patterns = {
        "網址": r"https?://[^\s<>)]+",
        "書名": r"《[^》\n]+》",
        "行內程式碼": r"(?<!`)`[^`\n]+`(?!`)",
        "註腳": r"\[(?:\^)?\d+\]",
        "數字或百分比": r"(?<![\w\[])\d+(?:[,.]\d+)*(?:\s*%)?",
    }
    return {name: Counter(re.findall(pattern, text)) for name, pattern in patterns.items()}


def _heading_levels(text: str) -> list[int]:
    return [len(match.group(1)) for match in re.finditer(r"(?m)^(#{1,6})\s+\S", text)]


def _list_item_count(text: str) -> int:
    return len(re.findall(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+\S", text))


def validate_polished_draft(original: str, candidate: str) -> list[str]:
    """回傳會阻止覆寫原文的具體問題；空陣列代表通過。"""
    issues: list[str] = []
    original = (original or "").strip()
    candidate = (candidate or "").strip()
    if not candidate:
        return ["輸出為空"]
    minimum = max(40, int(len(original) * 0.5))
    if len(candidate) < minimum:
        issues.append(f"輸出異常截短：{len(candidate)} 字，至少應有 {minimum} 字")

    original_items = _protected_items(original)
    candidate_items = _protected_items(candidate)
    for label, expected in original_items.items():
        if expected != candidate_items[label]:
            missing = list((expected - candidate_items[label]).elements())
            added = list((candidate_items[label] - expected).elements())
            detail = []
            if missing:
                detail.append("遺失 " + "、".join(missing[:5]))
            if added:
                detail.append("新增或改動 " + "、".join(added[:5]))
            issues.append(f"{label}不一致：{'；'.join(detail)}")

    expected_headings = _heading_levels(original)
    actual_headings = _heading_levels(candidate)
    if expected_headings != actual_headings:
        issues.append(f"Markdown 標題層級不一致：原文 {expected_headings}，輸出 {actual_headings}")
    expected_lists = _list_item_count(original)
    actual_lists = _list_item_count(candidate)
    if expected_lists != actual_lists:
        issues.append(f"清單數量不一致：原文 {expected_lists}，輸出 {actual_lists}")
    return issues


def _clean_markdown_output(value: str | None) -> str:
    output = (value or "").strip()
    output = re.sub(r"^```(?:markdown)?\s*", "", output)
    output = re.sub(r"\s*```$", "", output)
    return output.strip()


async def polish_draft(
    style_profile: dict,
    draft_content: str,
    sample_text: str = "",
    mode: str = "faithful",
    token_stats: dict | None = None,
) -> str | None:
    """以忠實或強風格模式改寫；保護檢查兩次失敗就回 None。"""
    content = (draft_content or "").strip()
    if not content or mode not in {"faithful", "strong"}:
        return None
    if len(content) > settings.writing_style_max_chars:
        logger.warning("草稿長度 %d 超過潤飾上限，拒絕", len(content))
        return None

    profile_text = profile_to_text(style_profile)
    examples = sample_voice_excerpts(sample_text, 6000) or "（沒有可用的舊文節錄）"
    max_out = min(32000, int(len(content) * 1.8) + 1200)

    async def call(prompt: str) -> str:
        result = await run_once(
            prompt,
            model=settings.writing_style_model,
            max_tokens=max_out,
            token_stats=token_stats,
        )
        return _clean_markdown_output(result)

    candidate = ""
    try:
        candidate = await call(build_polish_prompt(profile_text, content, examples, mode))
    except Exception as exc:
        logger.error("風格潤飾第一次呼叫失敗: %s", exc)

    if mode == "strong" and candidate:
        try:
            reviewed = await call(
                build_voice_review_prompt(profile_text, examples, content, candidate)
            )
            if reviewed:
                candidate = reviewed
        except Exception as exc:
            logger.error("強風格聲音校對失敗，改驗證第一次改寫: %s", exc)

    issues = validate_polished_draft(content, candidate)
    if not issues:
        return candidate

    logger.warning("風格潤飾未通過內容保護，重試一次：%s", "；".join(issues))
    try:
        retried = await call(
            build_polish_prompt(profile_text, content, examples, mode, retry_issues=issues)
        )
    except Exception as exc:
        logger.error("風格潤飾保護性重試失敗: %s", exc)
        return None
    retry_issues = validate_polished_draft(content, retried)
    if retry_issues:
        logger.error("風格潤飾重試仍未通過，保留原文：%s", "；".join(retry_issues))
        return None
    return retried
