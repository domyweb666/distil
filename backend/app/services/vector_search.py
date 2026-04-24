"""
In-database vector similarity search using pgvector.
"""
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def find_similar_notes(
    db: AsyncSession,
    embedding: list[float],
    exclude_id: str,
    threshold: float = 0.55,
    top_k: int = 10,
) -> list[dict]:
    """
    Returns top-K notes with cosine similarity above threshold.
    Using pgvector <=> operator (cosine distance).
    Similarity = 1.0 - Distance.
    """
    from app.models.note import Note

    max_distance = 1.0 - threshold

    query = (
        select(
            Note.id,
            Note.processed_text,
            Note.summary,
            Note.embedding.cosine_distance(embedding).label("distance")
        )
        .where(Note.id != exclude_id)
        .where(Note.embedding.isnot(None))
        .where(Note.embedding.cosine_distance(embedding) <= max_distance)
        .order_by(Note.embedding.cosine_distance(embedding))
        .limit(top_k)
    )
    
    result = await db.execute(query)
    rows = result.fetchall()

    candidates = []
    for row in rows:
        sim = 1.0 - float(row.distance)
        candidates.append({
            "id": row.id,
            "processed_text": row.processed_text,
            "summary": row.summary,
            "similarity": sim,
        })
        
    return candidates


async def find_similar_clusters(
    db: AsyncSession,
    embedding: list[float],
    threshold: float = 0.65,
) -> list[dict]:
    """Returns clusters whose centroid is close to the given embedding."""
    from app.models.cluster import TopicCluster

    max_distance = 1.0 - threshold

    query = (
        select(
            TopicCluster.id,
            TopicCluster.concept_score,
            TopicCluster.centroid.cosine_distance(embedding).label("distance")
        )
        .where(TopicCluster.status == "growing")
        .where(TopicCluster.centroid.isnot(None))
        .where(TopicCluster.centroid.cosine_distance(embedding) <= max_distance)
        .order_by(TopicCluster.centroid.cosine_distance(embedding))
    )

    result = await db.execute(query)
    rows = result.fetchall()

    candidates = []
    for row in rows:
        sim = 1.0 - float(row.distance)
        candidates.append({
            "id": row.id,
            "similarity": sim,
            "concept_score": row.concept_score,
        })

    return candidates


async def find_similar_superclusters(
    db: AsyncSession,
    embedding: list[float],
    threshold: float = 0.55,
) -> list[dict]:
    """Returns superclusters whose centroid is close to the given embedding.
    Used during supercluster rebuild (greedy assignment)."""
    from app.models.supercluster import SuperCluster

    max_distance = 1.0 - threshold

    query = (
        select(
            SuperCluster.id,
            SuperCluster.concept_score,
            SuperCluster.centroid.cosine_distance(embedding).label("distance"),
        )
        .where(SuperCluster.centroid.isnot(None))
        .where(SuperCluster.centroid.cosine_distance(embedding) <= max_distance)
        .order_by(SuperCluster.centroid.cosine_distance(embedding))
    )

    result = await db.execute(query)
    rows = result.fetchall()

    return [
        {
            "id": row.id,
            "similarity": 1.0 - float(row.distance),
            "concept_score": row.concept_score,
        }
        for row in rows
    ]
