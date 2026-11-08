"""
Leiden 兩層聚類 —— 純函式，無 DB 依賴。

領域層(coarse, 低 resolution) ⊃ 子題層(fine, 高 resolution)。
給 Plan B 的 cluster rebuild 用：吃一張 connection 邊清單，
回傳每個 note 的領域 / 子題歸屬，取代現有質心貪婪聚類。

刻意不碰 DB / SQLAlchemy，方便單獨測試（見 tests/test_leiden_clusterer.py）。
相依：python-igraph, leidenalg。
"""
from __future__ import annotations

from dataclasses import dataclass

# PoC 實測的甜蜜點（兩層巢狀純度 0.993），可由呼叫端 / config 覆寫。
DEFAULT_COARSE_RES = 0.5
DEFAULT_FINE_RES = 2.0
DEFAULT_SEED = 42  # 固定 seed → 結果可重現

# 邊格式：(source_id, target_id) 或 (source_id, target_id, weight)
Edge = tuple


@dataclass
class TwoLevelResult:
    domain_of: dict          # note_id -> 領域社群索引 (int)
    subtopic_of: dict        # note_id -> 子題社群索引 (int)
    n_domains: int
    n_subtopics: int
    domain_modularity: float
    subtopic_modularity: float
    nested_purity: float     # 每個子題乾淨歸屬單一領域的比例 (1.0 = 完美巢狀)
    n_nodes: int


def _edge_weight(edge) -> float:
    if len(edge) > 2 and edge[2] is not None:
        return float(edge[2])
    return 1.0


def _build_graph(edges):
    import igraph as ig

    node_ids = sorted({e[0] for e in edges} | {e[1] for e in edges})
    idx = {nid: i for i, nid in enumerate(node_ids)}
    g = ig.Graph(n=len(node_ids), edges=[(idx[e[0]], idx[e[1]]) for e in edges])
    g.es["weight"] = [_edge_weight(e) for e in edges]
    return g, node_ids


def _partition(g, resolution: float, seed: int, initial_membership=None):
    import leidenalg

    kwargs = {}
    if initial_membership is not None:
        kwargs["initial_membership"] = initial_membership
    return leidenalg.find_partition(
        g,
        leidenalg.RBConfigurationVertexPartition,
        weights="weight",
        resolution_parameter=resolution,
        seed=seed,
        **kwargs,
    )


def initial_membership(node_ids, prior: dict | None):
    """把上一版歸屬（node_id -> 舊社群編號，任意 int）轉成 leidenalg 吃的起點。

    leidenalg 要求 membership 值落在 0 ～ n-1，所以舊編號先重排成 0..k-1；
    沒有舊歸屬的節點（新筆記）各自起一個新社群（k, k+1, ...），讓 Leiden 把它吸進
    鄰居的社群，而不是一開始就把舊社群打散重切。prior 為空或沒有任何節點對得上就回 None
    （冷啟動）。回傳的是「起點」：leidenalg 跑完會重新編號，呼叫端不能假設輸出編號等於輸入。
    """
    if not prior:
        return None
    renum: dict = {}
    staged = []
    for nid in node_ids:
        old = prior.get(nid)
        staged.append(None if old is None else renum.setdefault(old, len(renum)))
    k = len(renum)
    if k == 0:
        return None
    out = []
    for v in staged:
        if v is None:
            v = k
            k += 1
        out.append(v)
    return out


def cluster_single(
    edges,
    resolution: float = DEFAULT_FINE_RES,
    seed: int = DEFAULT_SEED,
):
    """單層 Leiden。回傳 (node_id -> 社群索引, modularity)。"""
    if not edges:
        return {}, 0.0
    g, node_ids = _build_graph(edges)
    part = _partition(g, resolution, seed)
    mapping = {node_ids[v]: c for c, comm in enumerate(part) for v in comm}
    return mapping, float(part.modularity)


def _nested_purity(domain_of: dict, subtopic_of: dict) -> float:
    """每個子題社群中，落在其多數領域的節點比例（以節點數加權）。

    1.0 = 每個子題都乾淨歸屬單一領域，兩層巢狀結構成立。
    """
    from collections import Counter, defaultdict

    sub_to_domains = defaultdict(list)
    for nid, sub in subtopic_of.items():
        sub_to_domains[sub].append(domain_of[nid])

    total = sum(len(v) for v in sub_to_domains.values())
    if total == 0:
        return 1.0
    pure = sum(Counter(v).most_common(1)[0][1] for v in sub_to_domains.values())
    return pure / total


def cluster_two_level(
    edges,
    coarse_res: float = DEFAULT_COARSE_RES,
    fine_res: float = DEFAULT_FINE_RES,
    seed: int = DEFAULT_SEED,
    initial_domain: dict | None = None,
    initial_subtopic: dict | None = None,
) -> TwoLevelResult:
    """兩層 Leiden：領域層(coarse) ⊃ 子題層(fine)。

    領域與子題各自獨立跑一次 Leiden（非階層演算法），再計算巢狀純度
    驗證子題是否乾淨落在單一領域內。空邊清單回傳全零結果。

    initial_domain / initial_subtopic（node_id -> 上一版社群編號）給了就暖啟動：
    舊筆記從上一版歸屬出發，只在圖真的逼它搬時才搬；新筆記各自起一個社群再被吸收。
    不給（或對不上任何節點）就是冷啟動，跟以前一樣。
    """
    if not edges:
        return TwoLevelResult({}, {}, 0, 0, 0.0, 0.0, 1.0, 0)

    g, node_ids = _build_graph(edges)

    coarse_part = _partition(g, coarse_res, seed, initial_membership(node_ids, initial_domain))
    fine_part = _partition(g, fine_res, seed, initial_membership(node_ids, initial_subtopic))

    domain_of = {node_ids[v]: c for c, comm in enumerate(coarse_part) for v in comm}
    subtopic_of = {node_ids[v]: c for c, comm in enumerate(fine_part) for v in comm}

    return TwoLevelResult(
        domain_of=domain_of,
        subtopic_of=subtopic_of,
        n_domains=len(coarse_part),
        n_subtopics=len(fine_part),
        domain_modularity=float(coarse_part.modularity),
        subtopic_modularity=float(fine_part.modularity),
        nested_purity=_nested_purity(domain_of, subtopic_of),
        n_nodes=len(node_ids),
    )
