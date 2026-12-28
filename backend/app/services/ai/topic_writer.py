"""Topic-led writing: expand a brief, retrieve notes, propose angles, and draft."""

from __future__ import annotations

import asyncio
import html
import logging
import uuid
from collections import defaultdict
from datetime import datetime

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
# 外部材料進 prompt 的上限。輸入框收 30k 字，但只有前 MAX_SOURCE_CHARS 字會餵給
# 角度分析與文章生成（前端有同步標註，別讓截斷變成靜默行為）。
# 搜尋短語展開只需要題意，取更短的前段就夠（省 token）。
MAX_SOURCE_CHARS = 10_000
MAX_SOURCE_CHARS_FOR_QUERIES = 5_000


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
note_ids 只能使用上方提供的 ID（照抄數字即可），每個角度選 3 到 12 則。若材料不足，可以少選，但不要虛構。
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


def _parse_angles(
    raw: str | None,
    allowed_note_ids: set[str],
    alias_map: dict[str, str] | None = None,
) -> list[dict]:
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
            # prompt 給 LLM 的是短編號（抄錯率遠低於 36 字元 UUID），這裡換回真實 ID；
            # 也容忍 LLM 直接回真實 ID
            sid = str(note_id).strip()
            if alias_map and sid in alias_map:
                sid = alias_map[sid]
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
        source_text=_clean_text(source_text, MAX_SOURCE_CHARS_FOR_QUERIES) or "（無）",
    )
    # 拆搜尋短語是純機械任務，api 模式走 low 檔就夠（Claude Code 模式忽略 tier）
    raw = await run_once(
        prompt,
        model=None,
        tier="low",
        max_tokens=900,
        token_stats=token_stats,
    )
    return _parse_search_queries(raw, topic)


async def _retrieve_notes(db: AsyncSession, queries: list[str]) -> list[dict]:
    from app.services.ai.embedding_switch import engine_gate
    async with engine_gate.shared(brief=True):      # 算查詢向量到查完之間，語意引擎不能換
        return await _retrieve_notes_inner(db, queries)


async def _retrieve_notes_inner(db: AsyncSession, queries: list[str]) -> list[dict]:
    scores: dict[str, float] = defaultdict(float)
    hits: dict[str, int] = defaultdict(int)

    # embedding 是外部 API 呼叫、佔掉檢索的大半延遲，先一次並行取完；
    # DB 查詢共用同一個 AsyncSession，不能並行，維持逐一執行（本地 SQLite 很快）。
    embeddings = await asyncio.gather(*(generate_embedding(query) for query in queries))

    for query, embedding in zip(queries, embeddings):
        if embedding:
            similar = await find_similar_notes(
                db,
                embedding=embedding,
                threshold=settings.topic_retrieval_threshold,
                top_k=10,
            )
            for item in similar:
                note_id = str(item["id"])
                scores[note_id] = max(scores[note_id], float(item.get("similarity") or 0.0))
                hits[note_id] += 1

        # 關鍵字補位只掃 title/summary：raw_content 的 %整句% 全表掃描幾乎不會命中，
        # 筆記多的時候每個 query 都是一次全表掃，純付出沒回報
        keyword = query.strip()[:100]
        if keyword:
            result = await db.execute(
                select(Note.id)
                .where(Note.status == "ready")
                .where(or_(
                    Note.title.ilike(f"%{keyword}%"),
                    Note.summary.ilike(f"%{keyword}%"),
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

    prompt_notes = notes[:24]
    alias_map = {str(idx): note["id"] for idx, note in enumerate(prompt_notes, 1)}
    notes_text = "\n\n".join(
        f"ID: {idx}\n標題：{note['title']}\n摘要：{note['summary'] or note['preview']}"
        for idx, note in enumerate(prompt_notes, 1)
    )
    angle_stats: dict = {}
    raw = await run_once(
        ANGLE_PROMPT.format(
            topic=_clean_text(topic, 1000),
            source_text=_clean_text(source_text, MAX_SOURCE_CHARS) or "（無）",
            notes_text=notes_text,
        ),
        model=None,
        tier="high",
        max_tokens=3000,
        token_stats=angle_stats,
    )
    angles = _parse_angles(raw, {note["id"] for note in notes}, alias_map)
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
        source_text=_clean_text(source_text, MAX_SOURCE_CHARS) or "（無）",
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


# ──────────────────────────────────────────────
# 背景生成 job（與其他 draft pipeline 一致：asyncio task + SSE 通知）
# ──────────────────────────────────────────────
#
# API 端點入列即回，長時間的 LLM 呼叫在背景跑完後：
#   成功 → 廣播 article_ready（沿用既有 toast/banner），附 job_id 讓寫作頁對得上號
#   失敗 → 廣播 topic_draft_failed，附人話錯誤訊息
# job 註冊表純記憶體、重啟歸零 — 只為讓前端輪詢兜底（SSE 斷線時），不是持久統計。

_JOBS: dict[str, dict] = {}
_MAX_JOBS = 50


def create_generation_job(label: str) -> str:
    job_id = uuid.uuid4().hex
    _JOBS[job_id] = {
        "status": "running",
        "label": label,
        "draft_id": None,
        "title": None,
        "error": None,
        "created_at": datetime.utcnow().isoformat(),
    }
    # 只留最近 _MAX_JOBS 筆，避免長期執行下無限成長
    while len(_JOBS) > _MAX_JOBS:
        _JOBS.pop(next(iter(_JOBS)))
    return job_id


def get_generation_job(job_id: str) -> dict | None:
    job = _JOBS.get(job_id)
    return dict(job) if job else None


async def _persist_topic_draft(
    *,
    generated: dict,
    topic: str,
    source_text: str,
    angle_title: str,
    angle_thesis: str,
    notes: list[dict],
) -> tuple[str, str]:
    """把生成結果寫成 Draft + DraftVersion，回傳 (draft_id, title)。"""
    from app.db.session import AsyncSessionLocal
    from app.models.draft import Draft
    from app.models.draft_version import DraftVersion

    now = datetime.utcnow().isoformat()
    content = generated["content"] + "\n\n" + build_source_section(notes)
    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=None,
            title=generated["title"],
            content=content,
            draft_type="article",
            status="generated",
            meta={
                "origin": "topic_writer",
                "topic": topic,
                "source_text": source_text[:10_000],
                "angle_title": angle_title,
                "angle_thesis": angle_thesis,
                "note_ids": [note["id"] for note in notes],
            },
            created_at=now,
            updated_at=now,
        )
        db.add(draft)
        await db.flush()
        db.add(DraftVersion(
            draft_id=draft.id,
            title=draft.title,
            content=draft.content,
            version_type="ai_generated",
        ))
        await db.commit()
        return str(draft.id), draft.title


async def run_generation_job(
    job_id: str,
    *,
    topic: str,
    source_text: str,
    angle_title: str,
    angle_thesis: str,
    instructions: str,
    notes: list[dict],
) -> None:
    """背景生成一篇主題文章。所有例外在此收斂成 job 狀態 + SSE 事件，不往外拋。"""
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.notifications import notification_manager
    from app.services.token_tracker import token_tracker
    from app.workers import queue_manager

    marker = f"topic-writer:{job_id}"
    queue_manager.mark_topic_generating(marker, angle_title or topic)
    error_message: str | None = None
    try:
        stats: dict = {}
        generated = await generate_topic_article(
            topic=topic,
            source_text=source_text,
            angle_title=angle_title,
            angle_thesis=angle_thesis,
            instructions=instructions,
            notes=notes,
            token_stats=stats,
        )
        if stats:
            token_tracker.record("draft", stats)
        if not generated or not (generated.get("content") or "").strip():
            error_message = "文章生成失敗：AI 沒有回傳內容，請稍後再試"
        else:
            draft_id, title = await _persist_topic_draft(
                generated=generated,
                topic=topic,
                source_text=source_text,
                angle_title=angle_title,
                angle_thesis=angle_thesis,
                notes=notes,
            )
            job = _JOBS.get(job_id)
            if job is not None:
                job.update(status="done", draft_id=draft_id, title=title)
            queue_manager.bump_generated_session(1)
            await notification_manager.broadcast({
                "type": "article_ready",
                "draft_id": draft_id,
                "draft_type": "article",
                "title": title,
                "note_count": len(notes),
                "origin": "topic_writer",
                "job_id": job_id,
            })
            return
    except ClaudeUsageLimitError:
        error_message = "AI 額度已達上限，草稿沒有生成。請等額度重置後再試一次。"
    except TimeoutError:
        error_message = "生成超過時限而中止，草稿沒有生成。請稍後再試一次。"
    except Exception as exc:  # noqa: BLE001 — 背景 task 不往外拋，全部收斂成 job 錯誤
        logger.error("Topic writing job %s failed: %s", job_id, exc)
        error_message = f"文章生成失敗：{exc}"
    finally:
        queue_manager.clear_topic_generating(marker)

    job = _JOBS.get(job_id)
    if job is not None:
        job.update(status="failed", error=error_message)
    await notification_manager.broadcast({
        "type": "topic_draft_failed",
        "job_id": job_id,
        "message": error_message,
    })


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
