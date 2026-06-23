"""
Knowledge graph endpoint — returns nodes (notes) and edges (connections)
for the frontend force-directed graph visualization.
"""
import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.session import get_db
from app.models.note import Note
from app.models.connection import Connection
from app.models.cluster import TopicCluster, TopicClusterNote

logger = logging.getLogger(__name__)
router = APIRouter()

# Cap nodes to avoid overwhelming the browser
MAX_NODES = 300
MAX_EDGES = 600


async def _leiden_coloring(db: AsyncSession, note_ids_list: list[str]):
    """Plan B 平行層上色：note → Leiden 領域 id，領域 id → 標籤。

    回傳 (note_cluster, cluster_labels)，格式與舊路徑一致（領域 id 字串化）。
    """
    from sqlalchemy import text as _text

    rows = (await db.execute(
        _text(
            "SELECT note_id, domain_idx FROM leiden_assignments "
            "WHERE note_id = ANY(:ids)"
        ),
        {"ids": note_ids_list},
    )).all()
    note_cluster = {str(nid): f"leiden-{dom}" for nid, dom in rows}

    cluster_labels: dict[str, str] = {}
    dom_idxs = {dom for _nid, dom in rows}
    if dom_idxs:
        meta = (await db.execute(
            _text(
                "SELECT idx, name FROM leiden_communities "
                "WHERE level = 'domain' AND idx = ANY(:idxs)"
            ),
            {"idxs": list(dom_idxs)},
        )).all()
        for idx, name in meta:
            cluster_labels[f"leiden-{idx}"] = name or f"領域 {idx}"
    # 沒有 meta name 時的保底標籤
    for dom in dom_idxs:
        cluster_labels.setdefault(f"leiden-{dom}", f"領域 {dom}")
    return note_cluster, cluster_labels


def _build_domain_edges(nodes: list[dict], threshold: float) -> list[dict]:
    """純函式：給定領域節點（含已正規化的 centroid 向量），回傳 cosine 相似度
    超過 threshold 的領域配對邊。nodes 每筆需含 'id' 與 'vec'（numpy 1-D 陣列，
    已 L2 正規化）。回傳 [{source, target, similarity}, ...]，依相似度 desc。"""
    import numpy as np

    edges: list[dict] = []
    n = len(nodes)
    for i in range(n):
        vi = nodes[i]["vec"]
        for j in range(i + 1, n):
            sim = float(np.dot(vi, nodes[j]["vec"]))
            if sim >= threshold:
                edges.append({
                    "source": nodes[i]["id"],
                    "target": nodes[j]["id"],
                    "similarity": round(sim, 3),
                })
    edges.sort(key=lambda e: e["similarity"], reverse=True)
    return edges


@router.get("/domains")
async def get_domain_graph(db: AsyncSession = Depends(get_db)):
    """領域關係鳥瞰圖：節點=領域(supercluster)，邊=領域間 centroid cosine 相似度。

    即時計算，不存任何邊。相似度門檻由 config.domain_graph_similarity_threshold 控制。
    """
    import numpy as np
    from app.models.supercluster import SuperCluster
    from app.config import settings as _settings

    rows = (
        await db.execute(
            select(
                SuperCluster.id,
                SuperCluster.name,
                SuperCluster.centroid,
                SuperCluster.cluster_count,
                SuperCluster.concept_score,
            )
            .order_by(SuperCluster.concept_score.desc())
        )
    ).fetchall()

    nodes: list[dict] = []
    vec_nodes: list[dict] = []
    for r in rows:
        if r.centroid is None:
            continue
        vec = np.asarray(r.centroid, dtype=float)
        norm = float(np.linalg.norm(vec))
        if norm == 0.0:
            continue
        nodes.append({
            "id": str(r.id),
            "name": r.name or f"領域 {str(r.id)[:8]}",
            "cluster_count": int(r.cluster_count or 0),
            "concept_score": round(float(r.concept_score or 0.0), 2),
        })
        vec_nodes.append({"id": str(r.id), "vec": vec / norm})

    edges = _build_domain_edges(vec_nodes, _settings.domain_graph_similarity_threshold)

    # 每個節點的連結度（給前端做節點大小）
    degree: dict[str, int] = {}
    for e in edges:
        degree[e["source"]] = degree.get(e["source"], 0) + 1
        degree[e["target"]] = degree.get(e["target"], 0) + 1
    for nd in nodes:
        nd["degree"] = degree.get(nd["id"], 0)

    logger.info("Domain graph: %d nodes, %d edges (threshold=%.2f)",
                len(nodes), len(edges), _settings.domain_graph_similarity_threshold)
    return {"nodes": nodes, "edges": edges}


@router.get("/data")
async def get_graph_data(
    limit: int = Query(MAX_NODES, le=MAX_NODES),
    db: AsyncSession = Depends(get_db),
):
    """Return nodes + edges for the knowledge graph.

    Nodes = notes (only 'ready' status, with embeddings).
    Edges = connections between notes.
    Clusters are included as metadata for coloring/grouping.
    """
    # Fetch analysed notes (ready + linking_pending both have title/summary from Stage 1)
    notes_result = await db.execute(
        select(Note.id, Note.title, Note.summary, Note.status, Note.source_type)
        .where(Note.status.in_(["ready", "linking_pending"]))
        .order_by(Note.updated_at.desc())
        .limit(limit)
    )
    note_rows = notes_result.fetchall()
    note_ids_list = [str(r.id) for r in note_rows]

    # Fast-path: nothing to show yet
    if not note_ids_list:
        return {"nodes": [], "edges": [], "clusters": []}

    # Fetch cluster memberships for coloring.
    # Plan B feature flag：開啟時改用 Leiden 平行層(領域)上色，舊路徑不受影響。
    from app.config import settings as _settings
    if _settings.use_leiden_clustering:
        note_cluster, cluster_labels = await _leiden_coloring(db, note_ids_list)
    else:
        cluster_result = await db.execute(
            select(TopicClusterNote.note_id, TopicClusterNote.cluster_id)
            .where(TopicClusterNote.note_id.in_(note_ids_list))
        )
        note_cluster = {
            str(r.note_id): str(r.cluster_id) for r in cluster_result.fetchall()
        }

        # Fetch cluster labels (use first few chars of id as fallback)
        cluster_ids_list = list(set(note_cluster.values()))
        cluster_labels = {}
        if cluster_ids_list:
            cl_result = await db.execute(
                select(TopicCluster.id, TopicCluster.name)
                .where(TopicCluster.id.in_(cluster_ids_list))
            )
            for r in cl_result.fetchall():
                cluster_labels[str(r.id)] = r.name or str(r.id)[:8]

    # Fetch connections between the returned notes
    conn_result = await db.execute(
        select(
            Connection.id,
            Connection.source_note_id,
            Connection.target_note_id,
            Connection.connection_type,
            Connection.strength,
            Connection.explanation,
        )
        .where(Connection.source_note_id.in_(note_ids_list))
        .where(Connection.target_note_id.in_(note_ids_list))
        .order_by(Connection.strength.desc())
        .limit(MAX_EDGES)
    )
    edges = [
        {
            "id": str(r.id),
            "source": str(r.source_note_id),
            "target": str(r.target_note_id),
            "type": r.connection_type,
            "strength": round(float(r.strength), 3),
            "explanation": r.explanation,
        }
        for r in conn_result.fetchall()
    ]

    # Build node list — include connection degree for sizing
    degree: dict[str, int] = {}
    for e in edges:
        degree[e["source"]] = degree.get(e["source"], 0) + 1
        degree[e["target"]] = degree.get(e["target"], 0) + 1

    nodes = [
        {
            "id": str(r.id),
            "title": r.title or "(無標題)",
            "summary": (r.summary or "")[:120],
            "source_type": r.source_type,
            "cluster_id": note_cluster.get(str(r.id)),
            "degree": degree.get(str(r.id), 0),
        }
        for r in note_rows
    ]

    # Build cluster list for legend
    clusters = [
        {"id": cid, "label": label}
        for cid, label in cluster_labels.items()
    ]

    logger.info("Graph data: %d nodes, %d edges, %d clusters", len(nodes), len(edges), len(clusters))
    return {"nodes": nodes, "edges": edges, "clusters": clusters}
