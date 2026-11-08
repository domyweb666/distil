"""
In-database vector similarity search（SQLite + sqlite-vec）。

.cosine_distance() 由 app/db/vector_sqlite.py 的自訂型別 comparator 提供，
編譯成 vec_distance_cosine(col, :blob)，查詢寫法與 pgvector 時代相同。
"""
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def find_similar_notes(
    db: AsyncSession,
    embedding: list[float],
    exclude_id: str | None = None,
    threshold: float = 0.55,
    top_k: int = 10,
) -> list[dict]:
    """
    Returns top-K notes with cosine similarity above threshold.
    Similarity = 1.0 - cosine distance.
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
        .where(Note.embedding.isnot(None))
        # junk / duplicate / error 可能還留著 embedding，不該再被連到或撈進 RAG
        .where(Note.status.in_(("ready", "linking_pending")))
        .where(Note.embedding.cosine_distance(embedding) <= max_distance)
        .order_by(Note.embedding.cosine_distance(embedding))
        .limit(top_k)
    )
    if exclude_id:
        query = query.where(Note.id != exclude_id)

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


async def find_cross_domain_peers(
    db: AsyncSession,
    seed_centroid: list[float],
    seed_cluster_id: str,
    exclude_supercluster_id: str | None,
    distance_min: float,
    distance_max: float,
    k: int,
    require_article_draft: bool = True,
) -> list[dict]:
    """找「語意相近但不同 SuperCluster」的 peer 叢集，用於跨領域抽象連結。

    - 距離帶 [distance_min, distance_max]：太近 → 跟 seed 同主題（和 article 重複）；
      太遠 → 連不起來
    - exclude_supercluster_id：若非 None，強制 peer 的 supercluster_id 與 seed 不同
      （並排除 supercluster_id IS NULL 的孤兒，避免假跨領域）
    - require_article_draft：peer 本身要有 article draft，素材夠才值得分析

    回傳依距離升序排序，截斷到 k 個。
    """
    from app.models.cluster import TopicCluster
    from app.models.draft import Draft

    query = (
        select(
            TopicCluster.id,
            TopicCluster.name,
            TopicCluster.supercluster_id,
            TopicCluster.concept_score,
            TopicCluster.centroid.cosine_distance(seed_centroid).label("distance"),
        )
        .where(TopicCluster.id != seed_cluster_id)
        .where(TopicCluster.centroid.isnot(None))
        .where(TopicCluster.centroid.cosine_distance(seed_centroid) >= distance_min)
        .where(TopicCluster.centroid.cosine_distance(seed_centroid) <= distance_max)
        .order_by(TopicCluster.centroid.cosine_distance(seed_centroid))
        .limit(k * 4)  # over-fetch，後面 python 過濾
    )

    if exclude_supercluster_id is not None:
        query = query.where(TopicCluster.supercluster_id.isnot(None))
        query = query.where(TopicCluster.supercluster_id != exclude_supercluster_id)

    if require_article_draft:
        # 子查詢：has at least one non-pending article draft
        article_cluster_ids_subq = (
            select(Draft.cluster_id)
            .where(Draft.draft_type == "article")
            .where(Draft.status != "pending")
            .where(Draft.cluster_id.isnot(None))
        )
        query = query.where(TopicCluster.id.in_(article_cluster_ids_subq))

    result = await db.execute(query)
    rows = result.fetchall()

    # 去重：每個 supercluster 只取最近的一個 peer（確保 k 個 peer 來自 k 個不同領域）
    seen_sc: set[str] = set()
    peers: list[dict] = []
    for row in rows:
        sc = str(row.supercluster_id) if row.supercluster_id else None
        if sc and sc in seen_sc:
            continue
        if sc:
            seen_sc.add(sc)
        peers.append({
            "id": str(row.id),
            "name": row.name,
            "supercluster_id": sc,
            "concept_score": float(row.concept_score or 0.0),
            "distance": float(row.distance),
            "similarity": 1.0 - float(row.distance),
        })
        if len(peers) >= k:
            break

    return peers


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
