from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteOut
from app.services.ai.embedder import generate_embedding
from app.services.vector_search import find_similar_notes

router = APIRouter()


@router.get("", response_model=list[NoteOut])
async def semantic_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    query_embedding = await generate_embedding(q)
    if not query_embedding:
        return []

    # Use a dummy note_id that won't match anything
    similar = await find_similar_notes(
        db,
        embedding=query_embedding,
        exclude_id="00000000-0000-0000-0000-000000000000",
        threshold=0.5,
        top_k=limit,
    )

    if not similar:
        return []

    ids = [s["id"] for s in similar]
    result = await db.execute(select(Note).where(Note.id.in_(ids)))
    notes_map = {n.id: n for n in result.scalars().all()}

    return [
        NoteOut(
            id=n.id,
            raw_content=n.raw_content,
            processed_text=n.processed_text,
            summary=n.summary,
            source_type=n.source_type,
            source_url=n.source_url,
            concept_count=n.concept_count,
            word_count=n.word_count,
            status=n.status,
            created_at=n.created_at,
            updated_at=n.updated_at,
        )
        for nid in ids
        if (n := notes_map.get(nid))
    ]
