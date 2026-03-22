"""
Claude-powered note analysis.
Returns: concept_count, abstract_weight, summary.
"""
import json
import logging
import anthropic

from app.config import settings

logger = logging.getLogger(__name__)

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    return _client


ANALYSIS_PROMPT = """\
Analyze the following note content and return a JSON object with exactly these fields:

{
  "is_junk": <true if content is gibberish, raw HTML/CSS, timestamp-only, or has no meaningful information; false otherwise>,
  "junk_reason": "<brief reason if is_junk is true, else null>",
  "title": "<5-12 word title capturing the core idea; null if is_junk>",
  "concept_count": <integer, number of distinct substantive concepts>,
  "abstract_weight": <float 0.0-1.0, how abstract and article-worthy these concepts are>,
  "summary": "<1-2 sentences of GENUINE INSIGHT — synthesize the key idea in your own words, do NOT copy or paraphrase the opening sentences; null if is_junk>"
}

Rules:
- is_junk = true when content is: raw HTML/CSS code, timestamps with no text, repeated symbols, encoding errors, less than 10 meaningful words, a single URL with no surrounding explanation, or social media share links with no readable content
- title: concise, no quotes, captures the single most important takeaway. ALWAYS use Traditional Chinese (繁體中文). Example: "辨識文風的關鍵在於大量閱讀", "謠言傳播速度遠超真相的科學證據"
- concept_count: 0 if is_junk
- abstract_weight: 0.0 if is_junk
- summary: Write a genuine 1-2 sentence synthesis that captures WHY this note matters or what insight it contains. Never start with the same words as the note. ALWAYS respond in Traditional Chinese (繁體中文).

Note content:
---
{text}
---

Respond with ONLY the JSON object, no markdown, no explanation."""


async def analyze_note(text: str) -> dict:
    key = settings.anthropic_api_key
    logger.info(f"[analyze_note] key={'SET('+key[:8]+')' if key else 'EMPTY'} text_len={len(text)}")

    if not key:
        logger.warning("[analyze_note] No API key → fallback")
        return _fallback_analysis(text)

    try:
        client = _get_client()
        # 用 replace 而非 .format()，避免 prompt 中的 JSON 大括號被誤判為 format 佔位符
        prompt = ANALYSIS_PROMPT.replace("{text}", text[:4000])
        logger.info("[analyze_note] Calling Claude API...")
        message = await client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = message.content[0].text.strip()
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

        logger.info(f"[analyze_note] OK title={result.get('title')}")
        return {
            "is_junk": bool(result.get("is_junk", False)),
            "junk_reason": result.get("junk_reason"),
            "title": result.get("title"),
            "concept_count": int(result.get("concept_count", 1)),
            "abstract_weight": float(result.get("abstract_weight", 0.5)),
            "summary": result.get("summary", text[:200]),
        }
    except Exception as exc:
        logger.error(f"[analyze_note] Exception: {type(exc).__name__}: {exc}")
        return _fallback_analysis(text, error=str(exc))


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
        "api_failed": True,
        "api_error": error,
    }
