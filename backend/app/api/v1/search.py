from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, case, text

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteOut
from app.services import note_trigram_index

router = APIRouter()

SIM_THRESHOLD = 0.1   # trigram 分數達標就算候選
EXACT_BOOST = 0.5     # 精確子字串命中的固定加權

_READY_SCORES_SQL = text(
    note_trigram_index.SCORED_CTE
    + """
    SELECT n.id, n.updated_at, scored.score
    FROM scored JOIN notes n ON n.id = scored.note_id
    WHERE n.status = 'ready'
    """
)


def _exact_hit(like: str):
    """精確子字串命中（標題／摘要／內文）。"""
    return or_(
        Note.title.ilike(like),
        Note.summary.ilike(like),
        Note.raw_content.ilike(like),
    )


async def _search_indexed(db: AsyncSession, qs: str, limit: int) -> list[Note]:
    """側表版：trigram 分數走側表、子字串命中走 LIKE，兩邊在 Python 合併排序。"""
    scores: dict[str, float] = {}
    updated: dict[str, str] = {}
    tri_params = note_trigram_index.trigram_query_params(qs)
    if tri_params is not None:
        for nid, updated_at, score in (await db.execute(_READY_SCORES_SQL, tri_params)).all():
            scores[nid] = float(score or 0.0)
            updated[nid] = updated_at or ""

    hits: set[str] = set()
    hit_rows = await db.execute(
        select(Note.id, Note.updated_at).where(Note.status == "ready").where(_exact_hit(f"%{qs}%"))
    )
    for nid, updated_at in hit_rows.all():
        hits.add(nid)
        updated[nid] = updated_at or ""

    candidates = {nid for nid, s in scores.items() if s >= SIM_THRESHOLD} | hits
    top = sorted(
        candidates,
        key=lambda nid: (scores.get(nid, 0.0) + (EXACT_BOOST if nid in hits else 0.0), updated[nid]),
        reverse=True,
    )[:limit]
    if not top:
        return []
    by_id = {
        n.id: n for n in (await db.execute(select(Note).where(Note.id.in_(top)))).scalars().all()
    }
    return [by_id[nid] for nid in top if nid in by_id]


async def _search_udf(db: AsyncSession, qs: str, limit: int) -> list[Note]:
    """舊版（側表還沒就緒時的退路）：similarity() UDF 逐列計算，結果相同只是慢。"""
    sim_score = func.greatest(
        func.similarity(func.coalesce(Note.title, ""), qs),
        func.similarity(func.coalesce(Note.summary, ""), qs),
    )
    exact_hit = _exact_hit(f"%{qs}%")
    rank = sim_score + case((exact_hit, EXACT_BOOST), else_=0.0)
    result = await db.execute(
        select(Note)
        .where(Note.status == "ready")
        .where(or_(sim_score >= SIM_THRESHOLD, exact_hit))
        .order_by(rank.desc(), Note.updated_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


@router.get("", response_model=list[NoteOut])
async def hybrid_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """關鍵字搜尋（trigram 字面相似度排序 + 精確子字串加權）。

    語意向量搜尋自 2026-04 起停用以節省 OpenAI 費用；此處純走資料庫，零 API 成本。
    候選：trigram 分數（標題與摘要取較高者）≥ 0.1，或標題／摘要／內文有子字串命中。
    排序：trigram 分數 + 子字串命中加 0.5（短查詢落在長文時 trigram 分數偏低，靠這個拉上來），
    同分再照 updated_at 新的在前。
    """
    qs = q.strip()
    if note_trigram_index.is_ready():
        final_notes = await _search_indexed(db, qs, limit)
    else:
        final_notes = await _search_udf(db, qs, limit)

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
