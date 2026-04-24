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

    # Fetch cluster memberships for coloring
    cluster_result = await db.execute(
        select(TopicClusterNote.note_id, TopicClusterNote.cluster_id)
        .where(TopicClusterNote.note_id.in_(note_ids_list))
    )
    note_cluster: dict[str, str] = {
        str(r.note_id): str(r.cluster_id) for r in cluster_result.fetchall()
    }

    # Fetch cluster labels (use first few chars of id as fallback)
    cluster_ids_list = list(set(note_cluster.values()))
    cluster_labels: dict[str, str] = {}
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
