"""
RAG retrieval for AI chat — combines vector search + keyword search
to find the most relevant notes for a given user query.
"""
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.note import Note
from app.config import settings
from app.services.ai.embedder import generate_embedding
from app.services.ai.embedding_switch import engine_gate
from app.services.vector_search import find_similar_notes

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 8000
MAX_NOTES = 15


async def retrieve_context(
    db: AsyncSession,
    query: str,
    max_notes: int = MAX_NOTES,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> tuple[str, list[dict]]:
    """
    Retrieve relevant notes for the chat query.
    Returns (context_text, referenced_notes) where referenced_notes is
    a list of {id, title} dicts.
    """
    seen_ids: set[str] = set()
    ranked_notes: list[dict] = []

    # Phase 1: Vector search (semantic)
    async with engine_gate.shared(brief=True):
        query_embedding = await generate_embedding(query)
        if query_embedding:
            similar = await find_similar_notes(
                db,
                embedding=query_embedding,
                exclude_id="00000000-0000-0000-0000-000000000000",
                threshold=settings.retrieval_similarity_threshold,
                top_k=max_notes,
            )
            for s in similar:
                if s["id"] not in seen_ids:
                    seen_ids.add(s["id"])
                    ranked_notes.append(s)

    # Phase 2: Keyword search (ILIKE)
    keyword_result = await db.execute(
        select(Note.id, Note.title, Note.processed_text, Note.summary, Note.raw_content)
        .where(Note.status == "ready")
        .where(
            (Note.raw_content.ilike(f"%{query}%"))
            | (Note.title.ilike(f"%{query}%"))
            | (Note.summary.ilike(f"%{query}%"))
        )
        .limit(max_notes)
    )
    for row in keyword_result.fetchall():
        if row.id not in seen_ids:
            seen_ids.add(row.id)
            ranked_notes.append({
                "id": row.id,
                "title": row.title,
                "processed_text": row.processed_text,
                "summary": row.summary,
                "raw_content": row.raw_content,
            })

    if not ranked_notes:
        return "", []

    # For vector search results, we need to fetch full note data
    ids_need_full = [n["id"] for n in ranked_notes if "title" not in n or n.get("title") is None]
    if ids_need_full:
        full_result = await db.execute(
            select(Note.id, Note.title, Note.processed_text, Note.summary, Note.raw_content)
            .where(Note.id.in_(ids_need_full))
        )
        full_map = {}
        for row in full_result.fetchall():
            full_map[row.id] = {
                "title": row.title,
                "processed_text": row.processed_text,
                "summary": row.summary,
                "raw_content": row.raw_content,
            }
        for n in ranked_notes:
            if n["id"] in full_map:
                n.update(full_map[n["id"]])

    # Build context string with character budget
    context_parts: list[str] = []
    referenced_notes: list[dict] = []
    total_chars = 0

    for i, note in enumerate(ranked_notes[:max_notes]):
        title = note.get("title") or f"筆記 {i + 1}"
        text = note.get("processed_text") or note.get("raw_content") or note.get("summary") or ""
        text = text.strip()

        # Truncate individual note if needed
        available = max_chars - total_chars - 100  # reserve for header
        if available <= 0:
            break
        if len(text) > available:
            text = text[:available] + "…"

        part = f"【筆記 {i + 1}】{title}\n{text}"
        context_parts.append(part)
        referenced_notes.append({"id": note["id"], "title": title})
        total_chars += len(part)

        if total_chars >= max_chars:
            break

    context_text = "\n\n---\n\n".join(context_parts)
    logger.info("Chat RAG: retrieved %d notes (%d chars) for query: %s", len(referenced_notes), total_chars, query[:50])
    return context_text, referenced_notes
