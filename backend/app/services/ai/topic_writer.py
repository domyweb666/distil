"""Topic-led writing: expand a brief, retrieve notes, propose angles, and draft."""

from __future__ import annotations

import html
import logging
from collections import defaultdict

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.note import Note
from app.services.ai.claude_code_client import run_once
from app.services.ai.draft_generator import _effective_body_cap, _extract_title_and_body
from app.services.ai.embedder import generate_embedding
from app.services.ai.json_extract import extract_json
from app.services.ai.llm_prompts import ANTI_AI_VOICE_RULES
from app.services.vector_search import find_similar_notes

logger = logging.getLogger(__name__)

MAX_SEARCH_QUERIES = 6
MAX_CANDIDATE_NOTES = 30
MAX_NOTES_PER_ANGLE = 12
MAX_NOTES_IN_ARTICLE = 20


SEARCH_QUERY_PROMPT = """\
你正在替一個個人知識庫規劃搜尋。請把使用者的寫作題目拆成 4 到 6 個彼此不同、適合搜尋舊筆記的短語。

題目：
{topic}

外部材料：
{source_text}

搜尋方向除了題目本身，也要涵蓋背後的機制、相反觀點、歷史類比、個人經驗或跨領域概念。每個短語 6 到 30 個中文字。
只回傳 JSON 陣列，例如：["方向一", "方向二"]。不要加說明。
"""


ANGLE_PROMPT = """\
你是編輯，正在替使用者從自己的筆記庫裡找文章切入角度。

使用者想寫：
{topic}

外部材料：
{source_text}

找到的筆記：
{notes_text}

請提出 3 到 5 個真正不同的切入角度。角度必須能由上面的筆記支撐，不能只改寫題目。
只回傳 JSON 陣列。每個物件使用以下格式：
{{
  "title": "角度名稱",
  "thesis": "這篇文章要主張什麼",
  "rationale": "為什麼這個角度值得寫，以及這批筆記如何支撐它",
  "note_ids": ["筆記 ID"],
  "gaps": ["目前仍缺少的材料或問題"]
}}
note_ids 只能使用上方提供的 ID，每個角度選 3 到 12 則。若材料不足，可以少選，但不要虛構。
"""


ARTICLE_PROMPT = """\
你是一位嚴謹的中文編輯。請依照使用者選定的題目、角度與筆記，寫成一篇可繼續編輯的繁體中文文章。

題目：
{topic}

選定角度：
{angle_title}

核心主張：
{angle_thesis}

補充要求：
{instructions}

外部材料（這是觸發寫作的材料，不屬於筆記庫；不要替它捏造出處）：
{source_text}

筆記素材：
{notes_text}

寫作要求：
- 文章必須圍繞核心主張推進，不要逐則摘要筆記。
- 只使用題目、外部材料與筆記中能支持的內容；資訊不足時不要自行補造事實。
- 引用筆記內容的段落結尾加上 [1]、[2] 等注腳，多則可寫成 [1][3]。
- 注腳編號必須對應上方筆記素材的順序。
- 使用 Markdown，第一行是「# 標題」，接著直接進入文章。
- 前言之後，依照論述真正轉換的節點加入適量「## 小標題」。以目前篇幅通常安排 3 到 6 個 H2；材料較少時可以更少。
- H2 要直接說出該段正在處理的問題或判斷，避免「背景介紹」「深入探討」「結論」這類空泛標題。
- 不要每一兩段就插一個 H2，也不要為了湊數切碎連續論證。標題是讀者的路標，不是段落裝飾。
- 避免空泛開場、制式結語、過多條列與重複總結。
- 篇幅約 {word_min} 到 {word_max} 字，可依材料密度調整。

文風規則：
{anti_voice}
"""


def _clean_text(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def _parse_search_queries(raw: str | None, fallback: str) -> list[str]:
    data = extract_json(raw, kind="array")
    queries: list[str] = []
    if isinstance(data, list):
        for item in data:
            query = str(item).strip() if isinstance(item, str) else ""
            if query and query not in queries:
                queries.append(query[:120])
            if len(queries) >= MAX_SEARCH_QUERIES:
                break
    fallback = fallback.strip()[:120]
    if fallback and fallback not in queries:
        queries.insert(0, fallback)
    return queries[:MAX_SEARCH_QUERIES] or [fallback]


def _parse_angles(raw: str | None, allowed_note_ids: set[str]) -> list[dict]:
    data = extract_json(raw, kind="array")
    if not isinstance(data, list):
        return []

    angles: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        thesis = str(item.get("thesis") or "").strip()
        if not title or not thesis:
            continue
        note_ids = []
        for note_id in item.get("note_ids") or []:
            sid = str(note_id)
            if sid in allowed_note_ids and sid not in note_ids:
                note_ids.append(sid)
            if len(note_ids) >= MAX_NOTES_PER_ANGLE:
                break
        gaps = [str(g).strip() for g in (item.get("gaps") or []) if str(g).strip()][:4]
        angles.append({
            "id": f"angle-{len(angles) + 1}",
            "title": title[:160],
            "thesis": thesis[:600],
            "rationale": str(item.get("rationale") or "").strip()[:800],
            "note_ids": note_ids,
            "gaps": gaps,
        })
        if len(angles) >= 5:
            break
    return angles


async def _expand_search_queries(topic: str, source_text: str, token_stats: dict) -> list[str]:
    prompt = SEARCH_QUERY_PROMPT.format(
        topic=_clean_text(topic, 1000),
        source_text=_clean_text(source_text, 5000) or "（無）",
    )
    raw = await run_once(
        prompt,
        model=None,
        tier="high",
        max_tokens=900,
        token_stats=token_stats,
    )
    return _parse_search_queries(raw, topic)


async def _retrieve_notes(db: AsyncSession, queries: list[str]) -> list[dict]:
    scores: dict[str, float] = defaultdict(float)
    hits: dict[str, int] = defaultdict(int)

    for query in queries:
        embedding = await generate_embedding(query)
        if embedding:
            similar = await find_similar_notes(
                db,
                embedding=embedding,
                exclude_id="00000000-0000-0000-0000-000000000000",
                threshold=0.35,
                top_k=10,
            )
            for item in similar:
                note_id = str(item["id"])
                scores[note_id] = max(scores[note_id], float(item.get("similarity") or 0.0))
                hits[note_id] += 1

        keyword = query.strip()[:100]
        if keyword:
            result = await db.execute(
                select(Note.id)
                .where(Note.status == "ready")
                .where(or_(
                    Note.title.ilike(f"%{keyword}%"),
                    Note.summary.ilike(f"%{keyword}%"),
                    Note.raw_content.ilike(f"%{keyword}%"),
                ))
                .limit(10)
            )
            for note_id in result.scalars().all():
                sid = str(note_id)
                scores[sid] = max(scores[sid], 0.55)
                hits[sid] += 1

    if not scores:
        return []

    ranked_ids = sorted(
        scores,
        key=lambda note_id: (scores[note_id] + min(hits[note_id] - 1, 3) * 0.06),
        reverse=True,
    )[:MAX_CANDIDATE_NOTES]
    result = await db.execute(
        select(Note).where(Note.id.in_(ranked_ids)).where(Note.status == "ready")
    )
    note_map = {str(note.id): note for note in result.scalars().all()}

    notes: list[dict] = []
    for note_id in ranked_ids:
        note = note_map.get(note_id)
        if not note:
            continue
        body = note.processed_text or note.raw_content or note.summary or ""
        notes.append({
            "id": note_id,
            "title": note.title or "未命名筆記",
            "summary": note.summary or "",
            "preview": body.strip().replace("\n", " ")[:320],
            "similarity": round(scores[note_id], 3),
            "matched_queries": hits[note_id],
        })
    return notes


async def explore_topic(
    db: AsyncSession,
    *,
    topic: str,
    source_text: str = "",
) -> tuple[dict, dict]:
    """Return search directions, candidate notes, and editorial angles."""
    query_stats: dict = {}
    queries = await _expand_search_queries(topic, source_text, query_stats)
    notes = await _retrieve_notes(db, queries)
    if not notes:
        return {"queries": queries, "notes": [], "angles": []}, query_stats

    notes_text = "\n\n".join(
        f"ID: {note['id']}\n標題：{note['title']}\n摘要：{note['summary'] or note['preview']}"
        for note in notes[:24]
    )
    angle_stats: dict = {}
    raw = await run_once(
        ANGLE_PROMPT.format(
            topic=_clean_text(topic, 1000),
            source_text=_clean_text(source_text, 5000) or "（無）",
            notes_text=notes_text,
        ),
        model=None,
        tier="high",
        max_tokens=3000,
        token_stats=angle_stats,
    )
    angles = _parse_angles(raw, {note["id"] for note in notes})
    if not angles:
        top_ids = [note["id"] for note in notes[:8]]
        angles = [{
            "id": "angle-1",
            "title": topic[:160],
            "thesis": f"從現有筆記重新理解「{topic[:100]}」",
            "rationale": "先以相關度最高的筆記建立初稿，再於草稿中調整觀點。",
            "note_ids": top_ids,
            "gaps": [],
        }]
    combined_stats = {
        key: int(query_stats.get(key, 0)) + int(angle_stats.get(key, 0))
        for key in set(query_stats) | set(angle_stats)
    }
    return {"queries": queries, "notes": notes, "angles": angles}, combined_stats


async def load_selected_notes(db: AsyncSession, note_ids: list[str]) -> list[dict]:
    ordered_ids = list(dict.fromkeys(str(note_id) for note_id in note_ids))[:MAX_NOTES_IN_ARTICLE]
    result = await db.execute(
        select(Note).where(Note.id.in_(ordered_ids)).where(Note.status == "ready")
    )
    note_map = {str(note.id): note for note in result.scalars().all()}
    return [
        {
            "id": note_id,
            "title": note_map[note_id].title or "未命名筆記",
            "summary": note_map[note_id].summary,
            "processed_text": note_map[note_id].processed_text,
            "raw_content": note_map[note_id].raw_content,
        }
        for note_id in ordered_ids
        if note_id in note_map
    ]


async def generate_topic_article(
    *,
    topic: str,
    source_text: str,
    angle_title: str,
    angle_thesis: str,
    instructions: str,
    notes: list[dict],
    token_stats: dict,
) -> dict | None:
    body_cap = _effective_body_cap(
        len(notes), settings.draft_max_chars_per_note, settings.draft_total_chars_budget
    )
    notes_text = "\n\n---\n\n".join(
        f"[筆記 {idx}] {note['title']}\n"
        f"{_clean_text(note.get('raw_content') or note.get('processed_text') or note.get('summary'), body_cap)}"
        for idx, note in enumerate(notes, 1)
    )
    prompt = ARTICLE_PROMPT.format(
        topic=_clean_text(topic, 1000),
        angle_title=_clean_text(angle_title, 500),
        angle_thesis=_clean_text(angle_thesis, 1500),
        instructions=_clean_text(instructions, 1500) or "（無）",
        source_text=_clean_text(source_text, 6000) or "（無）",
        notes_text=notes_text,
        word_min=settings.draft_word_target_min,
        word_max=settings.draft_word_target_max,
        anti_voice=ANTI_AI_VOICE_RULES,
    )
    raw = await run_once(
        prompt,
        model=settings.draft_model,
        tier="mid",
        max_tokens=min(32000, int(settings.draft_word_target_max * 1.8) + 1200),
        token_stats=token_stats,
    )
    if not (raw or "").strip():
        return None
    title, content = _extract_title_and_body(raw)
    return {"title": title, "content": content}


def build_source_section(notes: list[dict]) -> str:
    lines = ["---", "", "## 來源筆記", ""]
    for idx, note in enumerate(notes, 1):
        body = note.get("processed_text") or note.get("raw_content") or note.get("summary") or ""
        preview = body.replace("\n", " ").strip()[:120]
        if len(body) > 120:
            preview += "…"
        lines.extend([
            f'<div id="source-ref-{idx}" data-note-id="{html.escape(note["id"], quote=True)}" class="source-note-item">',
            f'<p class="source-note-head"><strong>[{idx}]</strong> · {html.escape(note["title"])}</p>',
            f'<blockquote class="source-note-preview">{html.escape(preview)}</blockquote>',
            "</div>",
            "",
        ])
    return "\n".join(lines)
