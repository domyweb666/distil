"""
Cluster assignment and article readiness threshold detection.
"""
import asyncio
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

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
        logger.info("🎉 叢集 %s 達到門檻！進入靜默期，等待自動合併成草稿...", cluster.id[:8])

    # Auto-name the cluster once it has ≥ 3 notes and no name yet
    # 跟 supercluster worker 的自動命名用同一個開關（2026-11-01）：文章早已全走 Leiden，
    # 舊叢集的名字沒有人讀；以前這裡不看開關，每次大量匯入都會在背景替用不到的叢集燒命名費。
    # 沒命名的叢集也不會被指派進領域（assign_to_supercluster 只收 name IS NOT NULL），所以整條就安靜了。
    if settings.auto_cluster_maintenance and not cluster.name:
        note_count_row = (await db.execute(
            select(func.count()).select_from(TopicClusterNote)
            .where(TopicClusterNote.cluster_id == cluster.id)
        )).scalar_one()
        if note_count_row >= 3:
            from app.workers.tasks.generate_draft import name_cluster
            asyncio.create_task(
                name_cluster(cluster.id),
                name=f"name-cluster-{cluster.id}",
            )

    # v2: Incrementally assign new / unassigned clusters to the domain (supercluster) layer.
    # asyncio.create_task defers execution past the current await, so the cluster will already
    # be committed in process_note.py before this task actually runs.
    if not getattr(cluster, "supercluster_id", None):
        from app.services.ai.supercluster import assign_to_supercluster
        asyncio.create_task(
            assign_to_supercluster(cluster.id),
            name=f"sc-assign-{cluster.id}",
        )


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



