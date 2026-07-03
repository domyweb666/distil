"""
領域關係鳥瞰圖（GET /graph/domains）。

註：note 級的知識圖譜視覺化（/data /local /blast）已於「砍圖譜視覺層」移除，
純展示、對核心資料流無貢獻。底層 connections 資料不受影響（仍是 Leiden 聚類的
唯一圖輸入）。此檔只保留領域鳥瞰圖，供 domains 頁使用。
"""
import logging
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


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
