from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, case

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteOut

router = APIRouter()


@router.get("", response_model=list[NoteOut])
async def hybrid_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """關鍵字搜尋（pg_trgm 字面相似度排序 + 精確子字串加權）。

    語意向量搜尋自 2026-04 起停用以節省 OpenAI 費用；此處純走資料庫，零 API 成本。
    trigram 對中文（無空格）與專有名詞／書名／人名召回優於 tsvector，並讓 ILIKE 走 GIN 索引。
    """
    qs = q.strip()
    like = f"%{qs}%"

    # 字面相似度（trigram）：標題與摘要取較高者
    sim_score = func.greatest(
        func.similarity(func.coalesce(Note.title, ""), qs),
        func.similarity(func.coalesce(Note.summary, ""), qs),
    )
    # 精確子字串命中（標題／摘要／內文）：短查詢落在長文時 trigram 分數偏低，給固定加權拉上來
    exact_hit = or_(
        Note.title.ilike(like),
        Note.summary.ilike(like),
        Note.raw_content.ilike(like),
    )
    rank = sim_score + case((exact_hit, 0.5), else_=0.0)

    result = await db.execute(
        select(Note)
        .where(Note.status == "ready")
        .where(or_(sim_score >= 0.1, exact_hit))
        .order_by(rank.desc(), Note.updated_at.desc())
        .limit(limit)
    )
    final_notes = result.scalars().all()

    # 搜尋結果只供清單卡片顯示，正文截成 preview 省 payload；
    # 前端點開筆記時會另外 GET /notes/{id} 取全文（notes/page.tsx openNoteById）
    preview_chars = 300

    return [
        NoteOut(
            id=n.id,
            raw_content=(n.raw_content or "")[:preview_chars],
            processed_text=(n.processed_text or "")[:preview_chars] or None,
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
