"""Topic-led writing endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.draft import Draft
from app.models.draft_version import DraftVersion
from app.services.ai.topic_writer import (
    build_source_section,
    explore_topic,
    generate_topic_article,
    load_selected_notes,
)
from app.services.token_tracker import token_tracker

router = APIRouter()


class TopicExploreIn(BaseModel):
    topic: str = Field(min_length=1, max_length=2000)
    source_text: str = Field(default="", max_length=30_000)


class TopicGenerateIn(TopicExploreIn):
    angle_title: str = Field(min_length=1, max_length=500)
    angle_thesis: str = Field(min_length=1, max_length=2000)
    note_ids: list[str] = Field(min_length=1, max_length=20)
    instructions: str = Field(default="", max_length=3000)


@router.post("/explore")
async def explore(body: TopicExploreIn, db: AsyncSession = Depends(get_db)):
    result, stats = await explore_topic(
        db,
        topic=body.topic.strip(),
        source_text=body.source_text.strip(),
    )
    if stats:
        token_tracker.record("connector", stats)
    return result


@router.post("/generate")
async def generate(body: TopicGenerateIn, db: AsyncSession = Depends(get_db)):
    notes = await load_selected_notes(db, body.note_ids)
    if not notes:
        raise HTTPException(status_code=400, detail="找不到可用的來源筆記")

    stats: dict = {}
    generated = await generate_topic_article(
        topic=body.topic.strip(),
        source_text=body.source_text.strip(),
        angle_title=body.angle_title.strip(),
        angle_thesis=body.angle_thesis.strip(),
        instructions=body.instructions.strip(),
        notes=notes,
        token_stats=stats,
    )
    if stats:
        token_tracker.record("draft", stats)
    if not generated or not (generated.get("content") or "").strip():
        raise HTTPException(status_code=503, detail="文章生成失敗，請稍後再試")

    now = datetime.utcnow().isoformat()
    content = generated["content"] + "\n\n" + build_source_section(notes)
    draft = Draft(
        cluster_id=None,
        title=generated["title"],
        content=content,
        draft_type="article",
        status="generated",
        meta={
            "origin": "topic_writer",
            "topic": body.topic.strip(),
            "source_text": body.source_text.strip()[:10_000],
            "angle_title": body.angle_title.strip(),
            "angle_thesis": body.angle_thesis.strip(),
            "note_ids": [note["id"] for note in notes],
        },
        created_at=now,
        updated_at=now,
    )
    db.add(draft)
    await db.flush()
    db.add(DraftVersion(
        draft_id=draft.id,
        title=draft.title,
        content=draft.content,
        version_type="ai_generated",
    ))
    await db.commit()
    return {"draft_id": draft.id, "title": draft.title, "note_count": len(notes)}
