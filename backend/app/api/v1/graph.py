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


async def _leiden_domain_graph(db: AsyncSession):
    """Plan B：以 Leiden 領域為節點的鳥瞰圖。
    節點大小 = 領域筆記數；邊 = 兩領域之間實際的跨領域連結數（圖原生，非質心相似度）。
    """
    from sqlalchemy import text as _text

    doms = (await db.execute(_text(
        "SELECT idx, name, size FROM leiden_communities WHERE level='domain' ORDER BY size DESC"
    ))).all()
    # 每個領域的子題數
    sub_rows = (await db.execute(_text(
        "SELECT domain_idx, COUNT(DISTINCT subtopic_idx) AS c "
        "FROM leiden_assignments GROUP BY domain_idx"
    ))).all()
    sub_count = {int(d): int(c) for d, c in sub_rows}

    # 跨領域連結數：把 connections 兩端各自映到所屬領域，統計不同領域之間的邊
    pair_rows = (await db.execute(_text(
        "SELECT la1.domain_idx AS d1, la2.domain_idx AS d2, COUNT(*) AS cnt "
        "FROM connections c "
        "JOIN leiden_assignments la1 ON la1.note_id = c.source_note_id "
        "JOIN leiden_assignments la2 ON la2.note_id = c.target_note_id "
        "WHERE la1.domain_idx <> la2.domain_idx "
        "GROUP BY la1.domain_idx, la2.domain_idx"
    ))).all()
    # 無向去重：同一對取總和
    pair_cnt: dict = {}
    for d1, d2, cnt in pair_rows:
        a, b = (int(d1), int(d2)) if int(d1) < int(d2) else (int(d2), int(d1))
        pair_cnt[(a, b)] = pair_cnt.get((a, b), 0) + int(cnt)

    max_cnt = max(pair_cnt.values()) if pair_cnt else 1
    MIN_CROSS_EDGES = 3  # 少於 3 條跨領域連結視為雜訊，不畫
    edges = []
    degree: dict = {}
    for (a, b), cnt in sorted(pair_cnt.items(), key=lambda x: -x[1]):
        if cnt < MIN_CROSS_EDGES:
            continue
        sid, tid = f"leiden-{a}", f"leiden-{b}"
        edges.append({"source": sid, "target": tid, "similarity": round(cnt / max_cnt, 3)})
        degree[sid] = degree.get(sid, 0) + 1
        degree[tid] = degree.get(tid, 0) + 1

    nodes = [
        {
            "id": f"leiden-{int(idx)}",
            "name": name or f"領域 {idx}",
            "cluster_count": int(size),            # 節點大小驅動 = 筆記數
            "concept_score": float(sub_count.get(int(idx), 0)),  # 顯示 = 子題數
            "degree": degree.get(f"leiden-{int(idx)}", 0),
        }
        for idx, name, size in doms
    ]
    logger.info("Leiden domain graph: %d nodes, %d edges", len(nodes), len(edges))
    return {"nodes": nodes, "edges": edges}


@router.get("/domains")
async def get_domain_graph(db: AsyncSession = Depends(get_db)):
    """領域關係鳥瞰圖。flag 開啟時回 Leiden 領域（邊=跨領域連結數）；
    否則回舊 SuperCluster（邊=centroid cosine 相似度）。"""
    import numpy as np
    from app.models.supercluster import SuperCluster
    from app.config import settings as _settings

    if _settings.use_leiden_clustering:
        return await _leiden_domain_graph(db)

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


async def _assemble_graph(db: AsyncSession, note_rows, note_ids_list: list[str]) -> dict:
    """共用：給定 note_rows + id 清單，組出 {nodes, edges, clusters}（含 Leiden 上色 + 全域 degree）。"""
    from sqlalchemy import text as _text
    from app.config import settings as _settings

    if not note_ids_list:
        return {"nodes": [], "edges": [], "clusters": []}

    if _settings.use_leiden_clustering:
        note_cluster, cluster_labels = await _leiden_coloring(db, note_ids_list)
    else:
        cluster_result = await db.execute(
            select(TopicClusterNote.note_id, TopicClusterNote.cluster_id)
            .where(TopicClusterNote.note_id.in_(note_ids_list))
        )
        note_cluster = {str(r.note_id): str(r.cluster_id) for r in cluster_result.fetchall()}
        cluster_ids_list = list(set(note_cluster.values()))
        cluster_labels = {}
        if cluster_ids_list:
            cl_result = await db.execute(
                select(TopicCluster.id, TopicCluster.name).where(TopicCluster.id.in_(cluster_ids_list))
            )
            for r in cl_result.fetchall():
                cluster_labels[str(r.id)] = r.name or str(r.id)[:8]

    conn_result = await db.execute(
        select(
            Connection.id, Connection.source_note_id, Connection.target_note_id,
            Connection.connection_type, Connection.strength, Connection.explanation,
        )
        .where(Connection.source_note_id.in_(note_ids_list))
        .where(Connection.target_note_id.in_(note_ids_list))
        .order_by(Connection.strength.desc())
        .limit(MAX_EDGES)
    )
    edges = [
        {
            "id": str(r.id), "source": str(r.source_note_id), "target": str(r.target_note_id),
            "type": r.connection_type, "strength": round(float(r.strength), 3), "explanation": r.explanation,
        }
        for r in conn_result.fetchall()
    ]

    # 全域連結度數（不只畫面內的邊）
    degree: dict[str, int] = {}
    deg_rows = (await db.execute(_text(
        "SELECT note_id, COUNT(*) AS deg FROM ("
        "  SELECT source_note_id AS note_id FROM connections WHERE source_note_id = ANY(:ids) "
        "  UNION ALL SELECT target_note_id FROM connections WHERE target_note_id = ANY(:ids)) t "
        "GROUP BY note_id"
    ), {"ids": note_ids_list})).all()
    for nid, deg in deg_rows:
        degree[str(nid)] = int(deg)

    nodes = [
        {
            "id": str(r.id), "title": r.title or "(無標題)", "summary": (r.summary or "")[:120],
            "source_type": r.source_type, "cluster_id": note_cluster.get(str(r.id)),
            "degree": degree.get(str(r.id), 0),
        }
        for r in note_rows
    ]
    clusters = [{"id": cid, "label": label} for cid, label in cluster_labels.items()]
    return {"nodes": nodes, "edges": edges, "clusters": clusters}


@router.get("/local")
async def get_local_graph(
    note_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """局部圖譜：聚焦一則筆記 + 它直接相連的鄰居（1-hop），以及彼此之間的邊。"""
    from sqlalchemy import text as _text

    nbr_rows = (await db.execute(_text(
        "SELECT CASE WHEN source_note_id = :nid THEN target_note_id ELSE source_note_id END AS nbr "
        "FROM connections WHERE source_note_id = :nid OR target_note_id = :nid"
    ), {"nid": note_id})).all()
    all_ids = [note_id] + list({str(r[0]) for r in nbr_rows})

    notes_result = await db.execute(
        select(Note.id, Note.title, Note.summary, Note.status, Note.source_type)
        .where(Note.id.in_(all_ids))
    )
    note_rows = notes_result.fetchall()
    note_ids_list = [str(r.id) for r in note_rows]
    payload = await _assemble_graph(db, note_rows, note_ids_list)
    payload["focus_id"] = note_id
    return payload


@router.get("/blast")
async def get_blast_radius(
    note_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """影響範圍：一則筆記會牽動哪些既有結構。

    回傳所屬／鄰居叢集、直接相連筆記數、以及由這些叢集生成的草稿（含狀態）。
    用來判斷「一則新筆記進來，攪動了哪些 cluster 與 draft」。
    草稿綁定的是質心 topic cluster，故此處一律走 topic_cluster_notes（不受 Leiden flag 影響）。
    """
    from sqlalchemy import text as _text
    from app.models.draft import Draft

    note = (await db.execute(
        select(Note.id, Note.title).where(Note.id == note_id)
    )).first()
    if note is None:
        return {"note_id": note_id, "title": None, "neighbor_count": 0, "clusters": [], "drafts": []}

    # 1-hop 鄰居
    nbr_rows = (await db.execute(_text(
        "SELECT CASE WHEN source_note_id = :nid THEN target_note_id ELSE source_note_id END AS nbr "
        "FROM connections WHERE source_note_id = :nid OR target_note_id = :nid"
    ), {"nid": note_id})).all()
    neighbor_ids = list({str(r[0]) for r in nbr_rows})

    # 本筆記所屬叢集（標記 is_direct），與鄰居所屬叢集
    own_rows = (await db.execute(
        select(TopicClusterNote.cluster_id).where(TopicClusterNote.note_id == note_id)
    )).all()
    own_cluster_ids = {str(r[0]) for r in own_rows}

    neighbor_cluster_ids: set[str] = set()
    if neighbor_ids:
        nbr_cl_rows = (await db.execute(
            select(TopicClusterNote.cluster_id)
            .where(TopicClusterNote.note_id.in_(neighbor_ids))
        )).all()
        neighbor_cluster_ids = {str(r[0]) for r in nbr_cl_rows}

    affected_cluster_ids = own_cluster_ids | neighbor_cluster_ids
    clusters: list[dict] = []
    if affected_cluster_ids:
        cl_rows = (await db.execute(
            select(TopicCluster.id, TopicCluster.name)
            .where(TopicCluster.id.in_(list(affected_cluster_ids)))
        )).all()
        clusters = [
            {
                "id": str(r.id),
                "name": r.name or str(r.id)[:8],
                "is_direct": str(r.id) in own_cluster_ids,
            }
            for r in cl_rows
        ]
        clusters.sort(key=lambda c: (not c["is_direct"], c["name"]))

    # 受牽動的草稿：cluster_id 直屬，或 insight 的 cluster_ids 與受影響叢集有交集
    drafts_by_id: dict[str, dict] = {}
    if affected_cluster_ids:
        direct_rows = (await db.execute(
            select(Draft.id, Draft.title, Draft.draft_type, Draft.status, Draft.cluster_id)
            .where(Draft.cluster_id.in_(list(affected_cluster_ids)))
        )).all()
        for r in direct_rows:
            drafts_by_id[str(r.id)] = {
                "id": str(r.id), "title": r.title, "draft_type": r.draft_type, "status": r.status,
            }
        # insight 草稿：cluster_ids 為 JSON 陣列，數量少，於 Python 端過濾交集
        insight_rows = (await db.execute(
            select(Draft.id, Draft.title, Draft.draft_type, Draft.status, Draft.cluster_ids)
            .where(Draft.cluster_ids.isnot(None))
        )).all()
        for r in insight_rows:
            ids = {str(x) for x in (r.cluster_ids or [])}
            if ids & affected_cluster_ids:
                drafts_by_id[str(r.id)] = {
                    "id": str(r.id), "title": r.title, "draft_type": r.draft_type, "status": r.status,
                }

    drafts = list(drafts_by_id.values())
    # 已生成的排前面，pending 排後
    drafts.sort(key=lambda d: (d["status"] == "pending", d["title"] or ""))

    return {
        "note_id": note_id,
        "title": note.title,
        "neighbor_count": len(neighbor_ids),
        "clusters": clusters,
        "drafts": drafts,
    }


@router.get("/data")
async def get_graph_data(
    limit: int = Query(MAX_NODES, le=MAX_NODES),
    view: str = Query("all"),
    db: AsyncSession = Depends(get_db),
):
    """Return nodes + edges for the knowledge graph.

    view:
      all     —— 最新筆記（預設）
      orphans —— 孤島筆記（0 連結，揪出失聯的知識）
      hubs    —— 交通樞紐（連結數最多的核心概念）
    """
    from sqlalchemy import text as _text

    if view in ("orphans", "hubs"):
        if view == "orphans":
            id_rows = (await db.execute(_text(
                "SELECT n.id FROM notes n "
                "WHERE n.status IN ('ready','linking_pending') "
                "AND NOT EXISTS (SELECT 1 FROM connections c "
                "  WHERE c.source_note_id = n.id OR c.target_note_id = n.id) "
                "ORDER BY n.updated_at DESC LIMIT :lim"
            ), {"lim": limit})).all()
        else:  # hubs：依連結度數排序取前 N
            id_rows = (await db.execute(_text(
                "SELECT note_id FROM ("
                "  SELECT source_note_id AS note_id FROM connections "
                "  UNION ALL SELECT target_note_id FROM connections) t "
                "GROUP BY note_id ORDER BY COUNT(*) DESC LIMIT :lim"
            ), {"lim": limit})).all()
        ids = [r[0] for r in id_rows]
        if not ids:
            return {"nodes": [], "edges": [], "clusters": []}
        notes_result = await db.execute(
            select(Note.id, Note.title, Note.summary, Note.status, Note.source_type)
            .where(Note.id.in_(ids))
        )
    else:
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

    return await _assemble_graph(db, note_rows, note_ids_list)
