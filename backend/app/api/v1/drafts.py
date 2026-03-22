import asyncio
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.session import get_db
from app.models.draft import Draft
from app.models.cluster import TopicCluster, TopicClusterNote
from app.schemas.draft import DraftOut, DraftUpdate

logger = logging.getLogger(__name__)
router = APIRouter()


async def _draft_to_out(draft: Draft, db: AsyncSession) -> dict:
    """將 Draft ORM 轉成含 note_count / concept_score 的 dict"""
    note_count = 0
    concept_score = 0.0
    if draft.cluster_id:
        # 查叢集筆記數
        count_result = await db.execute(
            select(func.count()).select_from(TopicClusterNote)
            .where(TopicClusterNote.cluster_id == draft.cluster_id)
        )
        note_count = count_result.scalar() or 0
        # 查叢集 concept_score
        cluster_result = await db.execute(
            select(TopicCluster.concept_score)
            .where(TopicCluster.id == draft.cluster_id)
        )
        concept_score = cluster_result.scalar() or 0.0

    return {
        "id": draft.id,
        "cluster_id": draft.cluster_id,
        "title": draft.title,
        "content": draft.content,
        "status": draft.status,
        "note_count": note_count,
        "concept_score": round(concept_score, 1),
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


@router.get("", response_model=list[DraftOut])
async def list_drafts(db: AsyncSession = Depends(get_db)):
    """只回傳已完成生成的草稿（不含 pending）"""
    result = await db.execute(
        select(Draft)
        .where(Draft.status != "pending")
        .order_by(Draft.created_at.desc())
    )
    drafts = result.scalars().all()
    return [await _draft_to_out(d, db) for d in drafts]


@router.get("/{draft_id}", response_model=DraftOut)
async def get_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return await _draft_to_out(draft, db)


@router.post("/{draft_id}/regenerate")
async def regenerate_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    """重新生成草稿：刪除舊草稿，重新從叢集生成"""
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if not draft.cluster_id:
        raise HTTPException(status_code=400, detail="此草稿沒有對應叢集，無法重新生成")

    cluster_id = draft.cluster_id

    # 刪除舊草稿
    from sqlalchemy import delete as sql_delete
    await db.execute(sql_delete(Draft).where(Draft.id == draft_id))

    # 把叢集狀態改回 ready（允許重新生成）
    cluster_result = await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))
    cluster = cluster_result.scalar_one_or_none()
    if cluster:
        cluster.status = "ready"

    await db.commit()

    # 背景觸發重新生成
    from app.workers.tasks.generate_draft import generate_draft_for_cluster
    asyncio.create_task(generate_draft_for_cluster(cluster_id))

    logger.info("重新生成草稿：cluster=%s", cluster_id[:8])
    return {"status": "regenerating", "cluster_id": cluster_id}


@router.delete("/{draft_id}", status_code=204)
async def delete_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import delete as sql_delete
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Draft not found")
    await db.execute(sql_delete(Draft).where(Draft.id == draft_id))
    await db.commit()


@router.delete("", status_code=204)
async def delete_drafts_pending(db: AsyncSession = Depends(get_db)):
    """清除所有卡住的 pending 草稿"""
    from sqlalchemy import delete as sql_delete
    await db.execute(sql_delete(Draft).where(Draft.status == "pending"))
    await db.commit()


@router.patch("/{draft_id}", response_model=DraftOut)
async def update_draft(draft_id: str, payload: DraftUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if payload.title is not None:
        draft.title = payload.title
    if payload.content is not None:
        draft.content = payload.content
    if payload.status is not None:
        draft.status = payload.status
    await db.commit()
    await db.refresh(draft)
    return await _draft_to_out(draft, db)
