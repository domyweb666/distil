"""
Cluster assignment and article readiness threshold detection.
"""
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.note import Note
from app.models.cluster import TopicCluster, TopicClusterNote
from app.models.draft import Draft
from app.services.vector_search import find_similar_clusters

logger = logging.getLogger(__name__)


async def assign_cluster_and_check_threshold(db: AsyncSession, note: Note):
    if note.embedding is None:
        return

    cluster = await _find_or_create_cluster(db, note)
    _update_cluster_centroid(cluster, note)
    cluster.concept_score += note.concept_count * note.abstract_weight

    from datetime import datetime
    cluster.last_updated = datetime.utcnow().isoformat()
    await db.flush()

    logger.info(
        "📊 叢集 %s: concept_score=%.1f / 門檻=%.1f, 狀態=%s, 筆記=%s",
        cluster.id[:8], cluster.concept_score, settings.article_threshold,
        cluster.status, note.id[:8]
    )

    if cluster.status == "growing" and cluster.concept_score >= settings.article_threshold:
        logger.info("🎉 叢集 %s 達到門檻！自動生成草稿...", cluster.id[:8])
        await _trigger_draft_generation(db, cluster)


async def _find_or_create_cluster(db: AsyncSession, note: Note) -> TopicCluster:
    candidates = await find_similar_clusters(
        db,
        embedding=note.embedding,
        threshold=settings.cluster_assignment_threshold,
    )

    if candidates:
        cluster_id = candidates[0]["id"]
        cluster_result = await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))
        cluster = cluster_result.scalar_one()
    else:
        cluster = TopicCluster(centroid=note.embedding)
        db.add(cluster)
        await db.flush()

    # 檢查是否已存在（避免 UNIQUE constraint 錯誤）
    existing = await db.execute(
        select(TopicClusterNote).where(
            TopicClusterNote.cluster_id == cluster.id,
            TopicClusterNote.note_id == note.id,
        )
    )
    if not existing.scalar_one_or_none():
        db.add(TopicClusterNote(cluster_id=cluster.id, note_id=note.id, membership=1.0))
    return cluster


def _update_cluster_centroid(cluster: TopicCluster, note: Note):
    if cluster.centroid is None:
        cluster.centroid = note.embedding
        return
    alpha = 0.1
    old = cluster.centroid
    new = note.embedding
    cluster.centroid = [old[i] * (1 - alpha) + new[i] * alpha for i in range(len(old))]


async def _trigger_draft_generation(db: AsyncSession, cluster: TopicCluster):
    cluster.status = "ready"
    await db.flush()
    await db.commit()

    # Fire-and-forget: 生成完成後才建立草稿記錄
    import asyncio
    from app.workers.tasks.generate_draft import generate_draft_for_cluster
    asyncio.create_task(generate_draft_for_cluster(cluster.id))
