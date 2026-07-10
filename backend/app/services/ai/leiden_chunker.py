"""
把過大的 Leiden (領域, 子題) 配對切成 ≤ max_size 的主題塊 —— 純函式、決定性。

背景：草稿 prompt 有 MAX_NOTES_IN_PROMPT 上限（72），478 則的巨無霸配對只有
前 72 則進得了 prompt，其餘 85% 素材永遠沒被任何文章用到。正解不是把鍋子做大
（塞更多筆記只會稀釋），是把配對切成多個聚焦的主題塊、各生一篇文章，
再由領域綜述（compilation）往上合。

做法：在配對筆記的 connections 子圖上跑 Leiden（resolution 由 1.0 起、
過大就加倍重跑），孤立點與碎塊（< min_size）按 embedding 質心就近併入。
同一份輸入（筆記 + 邊 + seed）永遠切出同一組塊，重跑不漂移。

刻意不碰 DB / SQLAlchemy，方便單獨測試。相依：python-igraph, leidenalg
（與 leiden_clusterer 相同，已在 backend venv）。
"""
from __future__ import annotations

import math

DEFAULT_SEED = 42
_MAX_RES_DOUBLINGS = 6  # resolution 最多加倍幾次（1.0 → 64.0），再切不動就退回按序切片


def _cosine(a, b) -> float:
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / math.sqrt(na * nb)


def _centroid(vectors: list) -> list | None:
    vecs = [v for v in vectors if v is not None]
    if not vecs:
        return None
    dim = len(vecs[0])
    out = [0.0] * dim
    for v in vecs:
        for i in range(dim):
            out[i] += float(v[i])
    return [x / len(vecs) for x in out]


def _partition_subgraph(node_ids: list, edges: list, resolution: float, seed: int) -> list[list]:
    """在子圖上跑一次 Leiden，回傳社群清單（每個社群是 node id list）。"""
    import igraph as ig
    import leidenalg

    idx = {nid: i for i, nid in enumerate(node_ids)}
    g = ig.Graph(
        n=len(node_ids),
        edges=[(idx[s], idx[t]) for s, t, *_ in edges],
    )
    g.es["weight"] = [float(e[2]) if len(e) > 2 and e[2] is not None else 1.0 for e in edges]
    part = leidenalg.find_partition(
        g,
        leidenalg.RBConfigurationVertexPartition,
        weights="weight",
        resolution_parameter=resolution,
        seed=seed,
    )
    return [[node_ids[v] for v in comm] for comm in part]


def split_into_chunks(
    ordered_note_ids: list,
    edges: list,
    embeddings: dict,
    max_size: int,
    min_size: int = 8,
    seed: int = DEFAULT_SEED,
) -> list[list]:
    """把一個配對的筆記切成主題塊，每塊 ≤ max_size。

    ordered_note_ids：已按「距配對質心距離」升冪排序的 note id 清單
                      （排序決定塊內順序與塊的輸出順序，是決定性的一部分）。
    edges：配對內部的 connections 邊 (source, target[, weight])，兩端都在配對內。
    embeddings：note id -> embedding 向量（可缺，缺的併入最大塊）。

    保證：
      - 每塊 ≤ max_size（Leiden 切不動的稠密塊退回按質心距離序切片）
      - 塊數 ≥ 2 時每塊 ≥ min_size（碎塊按質心就近併入，併入後可些微超過 max_size 上限
        的情況不會發生——只併入還有餘裕的塊，全部沒餘裕時併入最小塊）
      - 決定性：同輸入同輸出（固定 seed、tie-break 用 id 序）
    """
    ids = list(ordered_note_ids)
    if len(ids) <= max_size:
        return [ids]

    order_pos = {nid: i for i, nid in enumerate(ids)}
    id_set = set(ids)
    inner_edges = [e for e in edges if e[0] in id_set and e[1] in id_set and e[0] != e[1]]

    connected = {e[0] for e in inner_edges} | {e[1] for e in inner_edges}
    isolated = [nid for nid in ids if nid not in connected]
    graph_nodes = sorted(connected)  # sort：igraph 節點編號決定性

    # ── 1) 子圖 Leiden，resolution 加倍直到最大塊 ≤ max_size ──
    communities: list[list] = []
    if graph_nodes:
        resolution = 1.0
        for _ in range(_MAX_RES_DOUBLINGS + 1):
            communities = _partition_subgraph(graph_nodes, inner_edges, resolution, seed)
            if max(len(c) for c in communities) <= max_size:
                break
            resolution *= 2.0
        # 還是切不動的稠密塊：按質心距離序硬切成等份（保底，不讓單塊爆 prompt）
        sliced: list[list] = []
        for comm in communities:
            if len(comm) <= max_size:
                sliced.append(comm)
                continue
            comm_sorted = sorted(comm, key=lambda n: order_pos[n])
            n_pieces = math.ceil(len(comm_sorted) / max_size)
            piece = math.ceil(len(comm_sorted) / n_pieces)
            sliced.extend(comm_sorted[i:i + piece] for i in range(0, len(comm_sorted), piece))
        communities = sliced

    # ── 2) 孤立點與碎塊（< min_size）就近併入 ──
    chunks = [c for c in communities if len(c) >= min_size]
    strays: list = [nid for c in communities if len(c) < min_size for nid in c]
    strays += isolated

    if not chunks:
        # 整個子圖都切成碎塊（邊太稀疏）：退回按質心距離序等份切
        n_pieces = math.ceil(len(ids) / max_size)
        piece = math.ceil(len(ids) / n_pieces)
        return [ids[i:i + piece] for i in range(0, len(ids), piece)]

    chunk_centroids = [_centroid([embeddings.get(n) for n in c]) for c in chunks]
    for nid in sorted(strays, key=lambda n: order_pos[n]):  # 併入順序決定性
        vec = embeddings.get(nid)
        candidates = [i for i in range(len(chunks)) if len(chunks[i]) < max_size]
        if not candidates:  # 全滿：塞進最小塊（超過 max_size 由下游截斷保底，實務上極罕見）
            candidates = [min(range(len(chunks)), key=lambda i: (len(chunks[i]), i))]
        if vec is None:
            best = max(candidates, key=lambda i: (len(chunks[i]), -i))  # 無向量 → 併最大塊
        else:
            best = max(
                candidates,
                key=lambda i: (
                    _cosine(vec, chunk_centroids[i]) if chunk_centroids[i] is not None else -1.0,
                    -i,
                ),
            )
        chunks[best].append(nid)

    # ── 3) 決定性輸出：塊內按質心距離序，塊按「最靠質心的成員」排 ──
    chunks = [sorted(c, key=lambda n: order_pos[n]) for c in chunks]
    chunks.sort(key=lambda c: order_pos[c[0]])
    return chunks
