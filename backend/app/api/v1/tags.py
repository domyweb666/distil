"""
Tag management API — 用戶手動標籤管理
"""
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete as sql_delete
from pydantic import BaseModel

from app.db.session import get_db
from app.models.tag import Tag, NoteTag
from app.models.note import Note

logger = logging.getLogger(__name__)
router = APIRouter()


class TagOut(BaseModel):
    id: str
    name: str
    note_count: int = 0


class TagCreate(BaseModel):
    name: str


class NoteTagAction(BaseModel):
    note_ids: list[str]
    tag_name: str


@router.get("", response_model=list[TagOut])
async def list_tags(db: AsyncSession = Depends(get_db)):
    """列出所有標籤及其筆記數"""
    result = await db.execute(
        select(Tag, func.count(NoteTag.note_id).label("cnt"))
        .outerjoin(NoteTag, Tag.id == NoteTag.tag_id)
        .group_by(Tag.id)
        .order_by(func.count(NoteTag.note_id).desc())
    )
    return [
        TagOut(id=tag.id, name=tag.name, note_count=cnt)
        for tag, cnt in result.all()
    ]


@router.post("", response_model=TagOut)
async def create_tag(payload: TagCreate, db: AsyncSession = Depends(get_db)):
    """建立新標籤"""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="標籤名稱不能為空")

    existing = await db.execute(select(Tag).where(Tag.name == name))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="此標籤已存在")

    tag = Tag(name=name)
    db.add(tag)
    await db.commit()
    await db.refresh(tag)
    return TagOut(id=tag.id, name=tag.name, note_count=0)


@router.delete("/{tag_id}", status_code=204)
async def delete_tag(tag_id: str, db: AsyncSession = Depends(get_db)):
    """刪除標籤（同時移除所有關聯）"""
    result = await db.execute(select(Tag).where(Tag.id == tag_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Tag not found")
    await db.execute(sql_delete(NoteTag).where(NoteTag.tag_id == tag_id))
    await db.execute(sql_delete(Tag).where(Tag.id == tag_id))
    await db.commit()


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
    """從多個筆記移除標籤"""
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


@router.get("/{tag_id}", response_model=TagOut)
async def get_tag(tag_id: str, db: AsyncSession = Depends(get_db)):
    """單一標籤詳情（含筆記數）"""
    row = await db.execute(select(Tag).where(Tag.id == tag_id))
    tag = row.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    cnt = (
        await db.execute(select(func.count()).select_from(NoteTag).where(NoteTag.tag_id == tag_id))
    ).scalar_one()
    return TagOut(id=tag.id, name=tag.name, note_count=int(cnt))
