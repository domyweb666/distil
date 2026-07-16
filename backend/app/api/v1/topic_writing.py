"""Topic-led writing endpoints."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.services.ai.claude_code_client import ClaudeUsageLimitError
from app.services.ai.topic_writer import (
    create_generation_job,
    explore_topic,
    get_generation_job,
    load_selected_notes,
    run_generation_job,
)
from app.services.token_tracker import token_tracker

router = APIRouter()


class TopicExploreIn(BaseModel):
    topic: str = Field(min_length=1, max_length=2000)
    source_text: str = Field(default="", max_length=30_000)


class TopicGenerateIn(TopicExploreIn):
    angle_title: str = Field(min_length=1, max_length=500)
    angle_thesis: str = Field(min_length=1, max_length=2000)
    note_ids: list[str] = Field(min_length=1, max_length=30)
    instructions: str = Field(default="", max_length=3000)


@router.post("/explore")
async def explore(body: TopicExploreIn, db: AsyncSession = Depends(get_db)):
    try:
        result, stats = await explore_topic(
            db,
            topic=body.topic.strip(),
            source_text=body.source_text.strip(),
        )
    except ClaudeUsageLimitError:
        raise HTTPException(
            status_code=503,
            detail="AI 額度已達上限，請等額度重置後再試一次。",
        )
    except TimeoutError:
        raise HTTPException(
            status_code=503,
            detail="AI 回應超過時限，請稍後再試一次。",
        )
    if stats:
        token_tracker.record("connector", stats)
    return result


@router.post("/generate", status_code=202)
async def generate(body: TopicGenerateIn, db: AsyncSession = Depends(get_db)):
    """入列即回：長時間的文章生成走背景 task，完成後以 SSE（article_ready /
    topic_draft_failed）通知；前端另可用 /jobs/{job_id} 輪詢兜底。
    早期版本在 request 內同步生成，長文（5-10 分鐘）必撞前端逾時 →
    使用者以為失敗重按 → 重複草稿 + 雙倍 token。"""
    notes = await load_selected_notes(db, body.note_ids)
    if not notes:
        raise HTTPException(status_code=400, detail="找不到可用的來源筆記")

    angle_title = body.angle_title.strip()
    job_id = create_generation_job(angle_title)
    asyncio.create_task(
        run_generation_job(
            job_id,
            topic=body.topic.strip(),
            source_text=body.source_text.strip(),
            angle_title=angle_title,
            angle_thesis=body.angle_thesis.strip(),
            instructions=body.instructions.strip(),
            notes=notes,
        ),
        name=f"topic-writer-{job_id}",
    )
    return {"job_id": job_id, "note_count": len(notes)}


@router.get("/jobs/{job_id}")
async def job_status(job_id: str):
    job = get_generation_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到這個生成任務（後端可能已重啟）")
    return job
