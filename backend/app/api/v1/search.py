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
async def hybrid_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    # 1. 精準關鍵字搜尋 (Keyword Search - ILIKE)
    keyword_results = await db.execute(
        select(Note).where(
            (Note.status == "ready") & (
                (Note.raw_content.ilike(f"%{q}%")) | 
                (Note.title.ilike(f"%{q}%")) | 
                (Note.summary.ilike(f"%{q}%"))
            )
        ).limit(limit)
    )
    exact_matches = keyword_results.scalars().all()
    exact_match_ids = {n.id for n in exact_matches}

    # 2. 模糊語意搜尋 (Semantic Search - pgvector) 
    # (2026-04 應使用者要求停用，改為純字詞精準搜尋以節省 API 費用並提升符合度預期)
    semantic_matches = []
    
    """
    query_embedding = await generate_embedding(q)
    if query_embedding:
        similar = await find_similar_notes(
            db,
            embedding=query_embedding,
            exclude_id="00000000-0000-0000-0000-000000000000",
            threshold=0.5,
            top_k=limit,
        )
        if similar:
            ids = [s["id"] for s in similar if s["id"] not in exact_match_ids]
            if ids:
                result = await db.execute(select(Note).where(Note.id.in_(ids)))
                notes_map = {n.id: n for n in result.scalars().all()}
                semantic_matches = [notes_map[nid] for nid in ids if nid in notes_map]
    """

    # 3. 陣列融合 (Combine and deduplicate)
    # 精準配對優先，語意配對隨後補上數量
    combined = exact_matches + semantic_matches
    final_notes = combined[:limit]

    return [
        NoteOut(
            id=n.id,
            raw_content=n.raw_content,
            processed_text=n.processed_text,
            title=n.title,
            summary=n.summary,
            source_type=n.source_type,
            source_url=n.source_url,
            concept_count=n.concept_count,
            word_count=n.word_count,
            status=n.status,
            has_embedding=n.embedding is not None,
            connection_count=0,
            error_message=n.error_message,
            text_cleaned=bool(n.text_cleaned),
            created_at=n.created_at,
            updated_at=n.updated_at,
        )
        for n in final_notes
    ]
