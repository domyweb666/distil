"""
Tag API — 標籤只在筆記詳情裡以 chip 呈現與增減。
獨立的標籤 CRUD（list/create/get/delete）從未被前端使用，已於功能瘦身時移除；
assign 會自動建立不存在的標籤，unassign 會順手清掉沒有任何筆記的孤兒標籤。
"""
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete as sql_delete, exists
from pydantic import BaseModel

from app.db.session import get_db
from app.models.tag import Tag, NoteTag

logger = logging.getLogger(__name__)
router = APIRouter()


class TagOut(BaseModel):
    id: str
    name: str
    note_count: int = 0


class NoteTagAction(BaseModel):
    note_ids: list[str]
    tag_name: str


@router.post("/assign")
async def assign_tag(payload: NoteTagAction, db: AsyncSession = Depends(get_db)):
    """為多個筆記加上標籤（標籤不存在則自動建立）"""
    name = payload.tag_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="標籤名稱不能為空")

    # 找或建標籤
    result = await db.execute(select(Tag).where(Tag.name == name))
    tag = result.scalar_one_or_none()
    if not tag:
        tag = Tag(name=name)
        db.add(tag)
        await db.flush()

    # 查已有關聯
    existing = await db.execute(
        select(NoteTag.note_id).where(
            NoteTag.tag_id == tag.id,
            NoteTag.note_id.in_(payload.note_ids),
        )
    )
    existing_ids = {row for row in existing.scalars().all()}

    # 只建不存在的
    added = 0
    for nid in payload.note_ids:
        if nid not in existing_ids:
            db.add(NoteTag(note_id=nid, tag_id=tag.id))
            added += 1

    await db.commit()
    return {"tag_id": tag.id, "tag_name": tag.name, "added": added}


@router.post("/unassign")
async def unassign_tag(payload: NoteTagAction, db: AsyncSession = Depends(get_db)):
    """從多個筆記移除標籤；標籤若不再掛任何筆記則一併刪除"""
    result = await db.execute(select(Tag).where(Tag.name == payload.tag_name.strip()))
    tag = result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    await db.execute(
        sql_delete(NoteTag).where(
            NoteTag.tag_id == tag.id,
            NoteTag.note_id.in_(payload.note_ids),
        )
    )

    still_used = (
        await db.execute(select(exists().where(NoteTag.tag_id == tag.id)))
    ).scalar()
    if not still_used:
        await db.execute(sql_delete(Tag).where(Tag.id == tag.id))

    await db.commit()
    return {"removed": len(payload.note_ids)}


@router.get("/notes/{note_id}", response_model=list[TagOut])
async def get_note_tags(note_id: str, db: AsyncSession = Depends(get_db)):
    """取得某筆記的所有標籤"""
    result = await db.execute(
        select(Tag)
        .join(NoteTag, Tag.id == NoteTag.tag_id)
        .where(NoteTag.note_id == note_id)
    )
    return [TagOut(id=t.id, name=t.name, note_count=0) for t in result.scalars().all()]
