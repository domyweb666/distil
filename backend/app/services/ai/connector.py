"""
2-phase semantic connection detection:
  Phase 1: numpy cosine similarity pre-filter (in-memory, fast)
  Phase 2: Claude verifies abstract cross-domain connections (targeted)
"""
import json
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.note import Note
from app.models.connection import Connection
from app.services.vector_search import find_similar_notes
from app.services.ai.llm_prompts import BATCH_VERIFY_PROMPT
from app.services.ai.claude_code_client import run_once

logger = logging.getLogger(__name__)


async def detect_connections(db: AsyncSession, note: Note, token_stats: dict | None = None):
    if note.embedding is None:
        return

    # Phase 1: numpy similarity pre-filter
    candidates = await find_similar_notes(
        db,
        embedding=note.embedding,
        exclude_id=note.id,
        threshold=settings.connection_similarity_threshold,
        top_k=settings.max_connections_per_note,
    )

    if not candidates:
        return

    # Phase 2a：僅向量（省呼叫）— 略過 Claude 逐對驗證
    if settings.skip_connector_llm_verification:
        for candidate in candidates:
            existing = await db.execute(
                select(Connection).where(
                    (
                        (Connection.source_note_id == note.id) & (Connection.target_note_id == candidate["id"])
                    )
                    | (
                        (Connection.source_note_id == candidate["id"]) & (Connection.target_note_id == note.id)
                    )
                )
            )
            if existing.scalar_one_or_none():
                continue
            sim = float(candidate.get("similarity", 0.5))
            db.add(
                Connection(
                    source_note_id=note.id,
                    target_note_id=candidate["id"],
                    connection_type="semantic",
                    strength=min(1.0, max(0.0, sim)),
                    explanation="（僅依向量相似度建立，未經 LLM 驗證；可於設定關閉「略過連結驗證」恢復）",
                )
            )
        await db.flush()
        return

    # Phase 2b: Claude batch verification — all candidates in a single call
    note_text = note.summary or (note.processed_text or note.raw_content or "")[:500]

    # Filter out already-connected candidates first
    to_verify = []
    for candidate in candidates:
        existing = await db.execute(
            select(Connection).where(
                (
                    (Connection.source_note_id == note.id) & (Connection.target_note_id == candidate["id"])
                ) | (
                    (Connection.source_note_id == candidate["id"]) & (Connection.target_note_id == note.id)
                )
            )
        )
        if not existing.scalar_one_or_none():
            to_verify.append(candidate)

    if not to_verify:
        return

    # Build numbered candidates block
    candidate_lines = []
    for i, c in enumerate(to_verify):
        c_text = c.get("summary") or (c.get("processed_text") or "")[:500]
        candidate_lines.append(f"候選 {i}：\n{c_text}")
    candidates_block = "\n\n".join(candidate_lines)

    try:
        prompt = (
            BATCH_VERIFY_PROMPT
            .replace("{n}", str(len(to_verify)))
            .replace("{note_a}", note_text)
            .replace("{candidates}", candidates_block)
        )
        raw = await run_once(
            prompt,
            model=settings.connector_model,
            max_tokens=512,
            token_stats=token_stats,
        )
        raw = raw.strip()

        # Extract JSON array from response
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start == -1 or end <= start:
            logger.warning("Batch connection verification: no JSON array in response for note=%s", note.id)
            return

        results = json.loads(raw[start:end])
        if not isinstance(results, list):
            logger.warning("Batch connection verification: expected list, got %s", type(results))
            return

        from app.services.notifications import notification_manager
        for item in results:
            idx = item.get("index")
            if not isinstance(idx, int) or idx >= len(to_verify):
                continue
            if item.get("is_meaningful") and float(item.get("strength", 0)) > 0.3:
                candidate = to_verify[idx]
                db.add(Connection(
                    source_note_id=note.id,
                    target_note_id=candidate["id"],
                    connection_type=item.get("connection_type", "semantic"),
                    strength=min(1.0, max(0.0, float(item.get("strength", candidate.get("similarity", 0.5))))),
                    explanation=item.get("explanation", ""),
                ))
                await notification_manager.broadcast({
                    "type": "new_connection",
                    "source_note_id": note.id,
                    "target_note_id": candidate["id"],
                    "explanation": item.get("explanation", ""),
                })

    except Exception as exc:
        logger.warning("Batch connection verification failed for note=%s: %s", note.id, exc)

    await db.flush()
