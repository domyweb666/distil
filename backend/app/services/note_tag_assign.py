"""將標籤名稱掛到筆記（不存在則建立 Tag）。供 AI 分析後呼叫。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tag import Tag, NoteTag


async def assign_tag_names_to_note(db: AsyncSession, note_id: str, names: list) -> int:
    if not names or not note_id:
        return 0
    added = 0
    seen: set[str] = set()
    for raw in names[:12]:
        if not isinstance(raw, str):
            continue
        name = raw.strip()[:100]
        if not name or name in seen:
            continue
        seen.add(name)

        result = await db.execute(select(Tag).where(Tag.name == name))
        tag = result.scalar_one_or_none()
        if not tag:
            tag = Tag(name=name)
            db.add(tag)
            await db.flush()

        ex = await db.execute(
            select(NoteTag).where(NoteTag.note_id == note_id, NoteTag.tag_id == tag.id)
        )
        if ex.scalar_one_or_none():
            continue
        db.add(NoteTag(note_id=note_id, tag_id=tag.id))
        added += 1
    await db.flush()
    return added
