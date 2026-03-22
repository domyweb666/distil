import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.draft import Draft
from app.schemas.draft import DraftOut, DraftUpdate

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("", response_model=list[DraftOut])
async def list_drafts(db: AsyncSession = Depends(get_db)):
    """只回傳已完成生成的草稿（不含 pending）"""
    result = await db.execute(
        select(Draft)
        .where(Draft.status != "pending")
        .order_by(Draft.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{draft_id}", response_model=DraftOut)
async def get_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return draft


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
    return draft
