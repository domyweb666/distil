"""
Claude-powered article draft generation from a topic cluster.
"""
import logging
import anthropic

from app.config import settings
from app.services.ai.analyzer import _record_llm_tokens
from app.services.ai.llm_prompts import (
    DRAFT_GENERATION_PROMPT,
    GAP_ANALYSIS_PROMPT,
    CONTRADICTION_ANALYSIS_PROMPT,
    MAX_NOTES_IN_PROMPT,
    _length_hints,
    _truncate_for_draft,
)

logger = logging.getLogger(__name__)


async def generate_draft(notes: list[dict], token_stats: dict | None = None) -> dict | None:
    if not settings.anthropic_api_key:
        return None

    cap = min(len(notes), MAX_NOTES_IN_PROMPT)
    notes_slice = notes[:cap]
    hints = _length_hints(len(notes_slice))

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    body_cap = settings.draft_max_chars_per_note
    notes_text = "\n\n---\n\n".join(
        f"【筆記 {i+1}】{n.get('title', '')}\n"
        f"{_truncate_for_draft(n.get('raw_content') or n.get('processed_text') or n.get('summary', '') or '', body_cap)}"
        for i, n in enumerate(notes_slice)
    )

    # 生成完整草稿
    try:
        prompt = DRAFT_GENERATION_PROMPT.replace("{notes_text}", notes_text)
        for k, v in hints.items():
            prompt = prompt.replace("{" + k + "}", str(v))
        draft_msg = await client.messages.create(
            model=settings.draft_model,
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}],
        )
        content = draft_msg.content[0].text.strip()
        _record_llm_tokens(token_stats, prompt, content, draft_msg)

        # 從 Markdown 中提取標題
        lines = content.split("\n")
        title = None
        for line in lines:
            if line.startswith("# "):
                title = line.lstrip("# ").strip()
                break

        if not title:
            title = content[:30].replace("\n", " ").strip() + "…"

        logger.info("Draft generated: %s (notes_in_prompt=%d)", title, len(notes_slice))
        return {"title": title, "content": content}
    except Exception as exc:
        logger.error(f"Draft generation failed: {exc}")
        return None


async def _generate_with_prompt(prompt_template: str, label: str, notes: list[dict], token_stats: dict | None = None) -> dict | None:
    """Shared generation logic for gap/contradiction analysis."""
    if not settings.anthropic_api_key:
        return None

    cap = min(len(notes), MAX_NOTES_IN_PROMPT)
    notes_slice = notes[:cap]
    hints = _length_hints(len(notes_slice))

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    body_cap = settings.draft_max_chars_per_note
    notes_text = "\n\n---\n\n".join(
        f"【筆記 {i+1}】{n.get('title', '')}\n"
        f"{_truncate_for_draft(n.get('raw_content') or n.get('processed_text') or n.get('summary', '') or '', body_cap)}"
        for i, n in enumerate(notes_slice)
    )

    try:
        prompt = prompt_template.replace("{notes_text}", notes_text)
        for k, v in hints.items():
            prompt = prompt.replace("{" + k + "}", str(v))
        msg = await client.messages.create(
            model=settings.draft_model,
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}],
        )
        content = msg.content[0].text.strip()
        _record_llm_tokens(token_stats, prompt, content, msg)

        lines = content.split("\n")
        title = None
        for line in lines:
            if line.startswith("# "):
                title = line.lstrip("# ").strip()
                break
        if not title:
            title = content[:30].replace("\n", " ").strip() + "…"

        logger.info("%s generated: %s (notes_in_prompt=%d)", label, title, len(notes_slice))
        return {"title": title, "content": content}
    except Exception as exc:
        logger.error(f"{label} generation failed: {exc}")
        return None


async def generate_gap_analysis(notes: list[dict], token_stats: dict | None = None) -> dict | None:
    return await _generate_with_prompt(GAP_ANALYSIS_PROMPT, "Gap analysis", notes, token_stats)


async def generate_contradiction_analysis(notes: list[dict], token_stats: dict | None = None) -> dict | None:
    return await _generate_with_prompt(CONTRADICTION_ANALYSIS_PROMPT, "Contradiction analysis", notes, token_stats)
