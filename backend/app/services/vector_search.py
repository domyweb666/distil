"""
In-process vector similarity search using numpy.
Replaces pgvector for local use — loads embeddings from SQLite into memory.

For a personal note-taking app (< 50k notes), this is faster than a DB round-trip.
"""
import json
import logging
import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

logger = logging.getLogger(__name__)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    va = np.array(a, dtype=np.float32)
    vb = np.array(b, dtype=np.float32)
    denom = np.linalg.norm(va) * np.linalg.norm(vb)
    if denom == 0:
        return 0.0
    return float(np.dot(va, vb) / denom)


async def find_similar_notes(
    db: AsyncSession,
    embedding: list[float],
    exclude_id: str,
    threshold: float = 0.72,
    top_k: int = 10,
) -> list[dict]:
    """
    Returns top-K notes with cosine similarity above threshold.
    Each result: {"id": ..., "processed_text": ..., "summary": ..., "similarity": ...}
    """
    from app.models.note import Note

    result = await db.execute(
        select(Note.id, Note.processed_text, Note.summary, Note.embedding_json)
        .where(Note.id != exclude_id)
        .where(Note.embedding_json.isnot(None))
    )
    rows = result.fetchall()

    candidates = []
    for note_id, processed_text, summary, emb_json in rows:
        try:
            other_emb = json.loads(emb_json)
            sim = cosine_similarity(embedding, other_emb)
            if sim >= threshold:
                candidates.append({
                    "id": note_id,
                    "processed_text": processed_text,
                    "summary": summary,
                    "similarity": sim,
                })
        except Exception:
            continue

    candidates.sort(key=lambda x: x["similarity"], reverse=True)
    return candidates[:top_k]


async def find_similar_clusters(
    db: AsyncSession,
    embedding: list[float],
    threshold: float = 0.65,
) -> list[dict]:
    """Returns clusters whose centroid is close to the given embedding."""
    from app.models.cluster import TopicCluster

    result = await db.execute(
        select(TopicCluster.id, TopicCluster.centroid_json, TopicCluster.concept_score, TopicCluster.status)
        .where(TopicCluster.status == "growing")
        .where(TopicCluster.centroid_json.isnot(None))
    )
    rows = result.fetchall()

    candidates = []
    for cluster_id, centroid_json, concept_score, status in rows:
        try:
            centroid = json.loads(centroid_json)
            sim = cosine_similarity(embedding, centroid)
            if sim >= threshold:
                candidates.append({
                    "id": cluster_id,
                    "similarity": sim,
                    "concept_score": concept_score,
                })
        except Exception:
            continue

    candidates.sort(key=lambda x: x["similarity"], reverse=True)
    return candidates
