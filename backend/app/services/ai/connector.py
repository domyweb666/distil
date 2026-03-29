"""
2-phase semantic connection detection:
  Phase 1: numpy cosine similarity pre-filter (in-memory, fast)
  Phase 2: Claude verifies abstract cross-domain connections (targeted)
"""
import json
import logging
import anthropic
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.note import Note
from app.models.connection import Connection
from app.services.vector_search import find_similar_notes
from app.services.ai.llm_prompts import VERIFY_PROMPT

logger = logging.getLogger(__name__)


async def detect_connections(db: AsyncSession, note: Note):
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

    # Phase 2a：僅向量（省 API）— 略過 Claude 逐對驗證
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

    if not settings.anthropic_api_key:
        return

    # Phase 2b: Claude verification
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    note_text = note.summary or (note.processed_text or note.raw_content)[:500]

    for candidate in candidates:
        # Skip if connection already exists
        existing = await db.execute(
            select(Connection).where(
                (
                    (Connection.source_note_id == note.id) & (Connection.target_note_id == candidate["id"])
                ) | (
                    (Connection.source_note_id == candidate["id"]) & (Connection.target_note_id == note.id)
                )
            )
        )
        if existing.scalar_one_or_none():
            continue

        other_text = candidate.get("summary") or (candidate.get("processed_text") or "")[:500]

        try:
            prompt = VERIFY_PROMPT.replace("{note_a}", note_text).replace("{note_b}", other_text)
            message = client.messages.create(
                model=settings.connector_model,
                max_tokens=256,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = message.content[0].text.strip()

            # 從回應中抓出 JSON
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start == -1 or end <= start:
                logger.warning(f"Connection verification: no JSON in response for ({note.id}, {candidate['id']})")
                continue
            result_data = json.loads(raw[start:end])

            if result_data.get("is_meaningful") and result_data.get("strength", 0) > 0.3:
                db.add(Connection(
                    source_note_id=note.id,
                    target_note_id=candidate["id"],
                    connection_type=result_data.get("connection_type", "semantic"),
                    strength=float(result_data.get("strength", candidate["similarity"])),
                    explanation=result_data.get("explanation", ""),
                ))

                from app.services.notifications import notification_manager
                await notification_manager.broadcast({
                    "type": "new_connection",
                    "source_note_id": note.id,
                    "target_note_id": candidate["id"],
                    "explanation": result_data.get("explanation", ""),
                })

        except Exception as exc:
            logger.warning(f"Connection verification failed for ({note.id}, {candidate['id']}): {exc}")

    await db.flush()
