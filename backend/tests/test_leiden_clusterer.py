"""
Plan B 階段 0 smoke test —— Leiden 兩層聚類純函式。

驗證：
  1. 明顯雙領域、各含兩子題的人造圖 → 領域=2、子題≥領域、巢狀純度=1.0
  2. 弱橋不會把兩個領域併成一個
  3. 空邊清單安全回傳全零
不碰 DB，可獨立跑：
    .venv/Scripts/python -X utf8 -m pytest tests/test_leiden_clusterer.py -v
"""
from app.services.ai.leiden_clusterer import (
    cluster_single,
    cluster_two_level,
)


def _two_domain_graph():
    """兩個領域，每個領域含兩個小團（子題），子題內全連、子題間中等、領域間弱橋。

    領域 A: 子題 A1={a1,a2,a3} 團, 子題 A2={a4,a5,a6} 團, A1-A2 一條中等邊
    領域 B: 子題 B1={b1,b2,b3} 團, 子題 B2={b4,b5,b6} 團, B1-B2 一條中等邊
    領域 A-B 之間：一條很弱的橋 (a1-b1, 權重 0.05)
    """
    def clique(nodes, w=1.0):
        out = []
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                out.append((nodes[i], nodes[j], w))
        return out

    a1, a2 = ["a1", "a2", "a3"], ["a4", "a5", "a6"]
    b1, b2 = ["b1", "b2", "b3"], ["b4", "b5", "b6"]

    edges = []
    edges += clique(a1) + clique(a2)
    edges += clique(b1) + clique(b2)
    # A1-A2 之間多條中等邊：夠強讓低 res 合成一個領域，但仍弱於團內全連 →
    # 高 res 會把 A1/A2 拆成兩個子題
    edges += [("a3", "a4", 0.6), ("a2", "a5", 0.6), ("a1", "a6", 0.6)]
    edges += [("b3", "b4", 0.6), ("b2", "b5", 0.6), ("b1", "b6", 0.6)]
    edges.append(("a1", "b1", 0.05))  # 領域間弱橋（不該讓 A、B 合併）
    return edges


def test_two_level_nesting_clean():
    edges = _two_domain_graph()
    res = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)

    assert res.n_nodes == 12
    # 粗顆粒應切出 2 個領域（弱橋不該把 A、B 併在一起）
    assert res.n_domains == 2, f"預期 2 領域，得到 {res.n_domains}"
    # 細顆粒至少跟領域一樣多（理想是 4 個子題）
    assert res.n_subtopics >= res.n_domains
    # 子題乾淨巢狀進領域
    assert res.nested_purity >= 0.99, f"巢狀純度過低: {res.nested_purity}"
    # 結構有意義（modularity 為正）
    assert res.domain_modularity > 0.3


def test_domains_separated():
    """a 群與 b 群必須落在不同領域。"""
    edges = _two_domain_graph()
    res = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)
    a_domains = {res.domain_of[n] for n in ["a1", "a2", "a3", "a4", "a5", "a6"]}
    b_domains = {res.domain_of[n] for n in ["b1", "b2", "b3", "b4", "b5", "b6"]}
    assert a_domains.isdisjoint(b_domains), "a 群與 b 群不該共用領域"


def test_subtopics_finer_than_domains():
    """高 resolution 應把 A1/A2 切成不同子題。"""
    edges = _two_domain_graph()
    res = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)
    assert res.subtopic_of["a1"] != res.subtopic_of["a4"], "A1 與 A2 應為不同子題"


def test_reproducible_same_seed():
    edges = _two_domain_graph()
    r1 = cluster_two_level(edges, seed=42)
    r2 = cluster_two_level(edges, seed=42)
    assert r1.domain_of == r2.domain_of
    assert r1.subtopic_of == r2.subtopic_of


def test_single_level_basic():
    edges = _two_domain_graph()
    mapping, mod = cluster_single(edges, resolution=2.0, seed=42)
    assert len(mapping) == 12
    assert mod > 0.3


def test_empty_edges_safe():
    res = cluster_two_level([])
    assert res.n_nodes == 0
    assert res.n_domains == 0
    assert res.domain_of == {}
    assert res.nested_purity == 1.0

    mapping, mod = cluster_single([])
    assert mapping == {}
    assert mod == 0.0


def test_unweighted_edges_default_to_one():
    """邊不帶權重也能跑（預設權重 1.0）。"""
    edges = [("x1", "x2"), ("x2", "x3"), ("x1", "x3"),
             ("y1", "y2"), ("y2", "y3"), ("y1", "y3")]
    res = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)
    assert res.n_nodes == 6
    assert res.n_domains == 2  # 兩個不相連的三角形


# ── 暖啟動（連結層重做第 3 步）──────────────────────────────────────

def _as_sets(mapping: dict) -> set:
    """把 node -> 社群編號 轉成社群集合的集合，比對時不受編號重排影響。"""
    from collections import defaultdict
    groups = defaultdict(set)
    for n, c in mapping.items():
        groups[c].add(n)
    return {frozenset(v) for v in groups.values()}


def test_initial_membership_renumbers_and_adds_fresh():
    from app.services.ai.leiden_clusterer import initial_membership
    node_ids = ["n1", "n2", "n3", "n4"]
    # 舊編號 7 / 3 任意，n4 是新節點
    out = initial_membership(node_ids, {"n1": 7, "n2": 7, "n3": 3})
    assert out == [0, 0, 1, 2]
    assert max(out) < len(node_ids)  # leidenalg 要求值 < n
    assert initial_membership(node_ids, {}) is None
    assert initial_membership(node_ids, None) is None
    assert initial_membership(node_ids, {"zzz": 1}) is None  # 一個都對不上 → 冷啟動


def test_warm_start_keeps_partition_when_graph_unchanged():
    edges = _two_domain_graph()
    cold = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)
    warm = cluster_two_level(
        edges, coarse_res=0.5, fine_res=2.0, seed=42,
        initial_domain=cold.domain_of, initial_subtopic=cold.subtopic_of,
    )
    assert _as_sets(warm.domain_of) == _as_sets(cold.domain_of)
    assert _as_sets(warm.subtopic_of) == _as_sets(cold.subtopic_of)


def test_warm_start_absorbs_new_node():
    edges = _two_domain_graph()
    cold = cluster_two_level(edges, coarse_res=0.5, fine_res=2.0, seed=42)
    # 新筆記 a7 接進 A1 團
    edges2 = edges + [("a7", "a1", 1.0), ("a7", "a2", 1.0)]
    warm = cluster_two_level(
        edges2, coarse_res=0.5, fine_res=2.0, seed=42,
        initial_domain=cold.domain_of, initial_subtopic=cold.subtopic_of,
    )
    assert warm.domain_of["a7"] == warm.domain_of["a1"]
    assert warm.subtopic_of["a7"] == warm.subtopic_of["a1"]
    # 舊節點的切法不變
    old_nodes = set(cold.domain_of)
    assert _as_sets({n: c for n, c in warm.domain_of.items() if n in old_nodes}) \
        == _as_sets(cold.domain_of)


def test_warm_start_still_fixes_bad_prior():
    """亂給的起點（全部塞同一社群）Leiden 仍要拆得開，暖啟動不是硬鎖。"""
    edges = _two_domain_graph()
    warm = cluster_two_level(
        edges, coarse_res=0.5, fine_res=2.0, seed=42,
        initial_domain={n: 0 for n in ["a1", "a2", "a3", "a4", "a5", "a6",
                                        "b1", "b2", "b3", "b4", "b5", "b6"]},
    )
    assert warm.n_domains == 2
