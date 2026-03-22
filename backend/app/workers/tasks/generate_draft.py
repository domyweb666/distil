"""
Draft generation task — only creates Draft record AFTER successful AI generation.
No more empty "pending" drafts cluttering the UI.
"""
import logging

logger = logging.getLogger(__name__)


async def generate_draft_for_cluster(cluster_id: str):
    """Generate a draft from a topic cluster. Called as asyncio.create_task().
    Draft record is created only after successful generation."""
    try:
        await _generate_from_cluster(cluster_id)
    except Exception as exc:
        logger.error(f"generate_draft_for_cluster failed: {exc}")


async def _generate_from_cluster(cluster_id: str):
    from app.db.session import AsyncSessionLocal
    from app.models.draft import Draft
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.models.note import Note
    from app.services.ai.draft_generator import generate_draft as ai_generate
    from app.services.notifications import notification_manager
    from sqlalchemy import select
    from datetime import datetime

    async with AsyncSessionLocal() as db:
        # 抓取叢集內的所有筆記
        result = await db.execute(
            select(Note)
            .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
            .where(TopicClusterNote.cluster_id == cluster_id)
            .order_by(TopicClusterNote.membership.desc())
        )
        notes = result.scalars().all()

        if len(notes) < 2:
            logger.warning(f"Cluster {cluster_id[:8]} only has {len(notes)} notes, skipping draft")
            return

        notes_data = [
            {"summary": n.summary, "processed_text": n.processed_text, "raw_content": n.raw_content}
            for n in notes
        ]

    # AI 生成（在 db session 外面跑，不佔 SQLite 鎖）
    generated = await ai_generate(notes_data)

    if not generated:
        logger.warning(f"AI draft generation returned None for cluster {cluster_id[:8]}")
        return

    # 生成成功 → 才建立 Draft 記錄
    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=cluster_id,
            title=generated["title"],
            content=generated["content"],
            status="generated",
        )
        db.add(draft)

        # 更新叢集狀態
        cluster_result = await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))
        cluster = cluster_result.scalar_one_or_none()
        if cluster:
            cluster.status = "drafted"

        await db.commit()

        logger.info(f"Draft created: {generated['title']}")

        await notification_manager.broadcast({
            "type": "article_ready",
            "draft_id": str(draft.id),
            "title": draft.title,
            "note_count": len(notes_data),
        })
