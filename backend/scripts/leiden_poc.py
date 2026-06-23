"""
Leiden 聚類 PoC —— 唯讀，不動正式 pipeline。

目的：把現有的 connections 邊當成一張圖跑 Leiden 社群偵測，
跟現在 topic_cluster_notes 的（質心貪婪）分群結果並排比對，
看 Leiden 的分群是不是更乾淨、更穩定。

跑法（Windows，從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_poc.py

相依套件（PoC 專用，正式環境不需要）：
    .venv/Scripts/pip install python-igraph leidenalg
    # 可選，用來算 ARI / NMI 一致度指標：
    .venv/Scripts/pip install scikit-learn

本 script 不會 INSERT / UPDATE / DELETE 任何資料。
"""
import asyncio
import sys
from collections import Counter, defaultdict
from pathlib import Path

# 讓 `from app...` 可用（script 在 backend/scripts/ 底下）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402


async def load_graph_data():
    """讀出：邊(含權重)、note→現有cluster、note→標題。全部唯讀。"""
    async with AsyncSessionLocal() as db:
        edges = (await db.execute(text(
            "SELECT source_note_id, target_note_id, strength FROM connections"
        ))).all()

        memberships = (await db.execute(text(
            "SELECT note_id, cluster_id FROM topic_cluster_notes"
        ))).all()

        titles = (await db.execute(text(
            "SELECT id, COALESCE(title, '') FROM notes"
        ))).all()

        cluster_names = (await db.execute(text(
            "SELECT id, COALESCE(name, '') FROM topic_clusters"
        ))).all()

    return edges, memberships, titles, cluster_names


def run_leiden(edges):
    """用 igraph + leidenalg 在 connection 圖上跑 Leiden。回傳 {note_id: community_idx}。"""
    try:
        import igraph as ig
        import leidenalg
    except ImportError:
        print("\n[缺套件] 請先安裝 PoC 相依：")
        print("    .venv/Scripts/pip install python-igraph leidenalg\n")
        sys.exit(1)

    # 建無向圖（connection 本質是雙向語義關聯）
    node_ids = sorted({e[0] for e in edges} | {e[1] for e in edges})
    idx = {nid: i for i, nid in enumerate(node_ids)}
    ig_edges = [(idx[s], idx[t]) for s, t, _ in edges]
    weights = [float(w) if w is not None else 1.0 for _, _, w in edges]

    g = ig.Graph(n=len(node_ids), edges=ig_edges)
    g.es["weight"] = weights

    part = leidenalg.find_partition(
        g, leidenalg.ModularityVertexPartition, weights="weight", seed=42
    )
    note_to_comm = {node_ids[v]: c for c, comm in enumerate(part) for v in comm}
    return note_to_comm, part.modularity, len(node_ids)


def agreement_metrics(common_notes, current_map, leiden_map):
    """ARI / NMI（需 sklearn），算不出就回 None。"""
    try:
        from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score
    except ImportError:
        return None
    cur = [current_map[n] for n in common_notes]
    led = [leiden_map[n] for n in common_notes]
    return {
        "ARI": adjusted_rand_score(cur, led),
        "NMI": normalized_mutual_info_score(cur, led),
    }


def purity(common_notes, a_map, b_map):
    """以 a 的分群為基準，每群最大同質比例的加權平均（衡量 a 相對 b 的純度）。"""
    groups = defaultdict(list)
    for n in common_notes:
        groups[a_map[n]].append(b_map[n])
    total, pure = 0, 0
    for members in groups.values():
        total += len(members)
        pure += Counter(members).most_common(1)[0][1]
    return pure / total if total else 0.0


async def main():
    edges, memberships, titles, cluster_names = await load_graph_data()

    title_of = dict(titles)
    cname_of = dict(cluster_names)
    current_map = {nid: cid for nid, cid in memberships}

    print("=" * 64)
    print("Leiden 聚類 PoC —— 唯讀比對報告")
    print("=" * 64)
    print(f"邊數 (connections):        {len(edges)}")
    print(f"現有分群關聯 (memberships): {len(memberships)}")
    print(f"現有 cluster 數:           {len(set(current_map.values()))}")

    if not edges:
        print("\n[沒有連結邊] connections 表是空的，Leiden 無從跑起。")
        print("先讓 connector worker 跑出一些連結再來測。")
        return

    leiden_map, modularity, n_nodes = run_leiden(edges)
    leiden_comm_count = len(set(leiden_map.values()))

    print("-" * 64)
    print(f"Leiden 圖節點數 (有邊的note): {n_nodes}")
    print(f"Leiden 社群數:               {leiden_comm_count}")
    print(f"Leiden modularity:           {modularity:.4f}  (>0.3 算有結構, 0.5+ 很乾淨)")

    # 只在「有現有分群 且 在連結圖內」的交集上比對
    common = [n for n in leiden_map if n in current_map]
    print("-" * 64)
    print(f"可比對交集 (兩邊都有的 note): {len(common)}")

    if common:
        m = agreement_metrics(common, current_map, leiden_map)
        if m:
            print(f"  ARI (調整後蘭德指數):  {m['ARI']:.3f}  (1=完全一致, 0=隨機)")
            print(f"  NMI (正規化互資訊):    {m['NMI']:.3f}")
        else:
            print("  (裝了 scikit-learn 才會顯示 ARI / NMI)")
        print(f"  Leiden 相對現有分群的純度: {purity(common, leiden_map, current_map):.3f}")
        print(f"  現有分群相對 Leiden 的純度: {purity(common, current_map, leiden_map):.3f}")

    # 抽樣：列前幾大 Leiden 社群，看裡面 note 標題 + 它們原本屬於哪些 cluster
    print("=" * 64)
    print("抽樣：最大的幾個 Leiden 社群（看分群是否語義乾淨）")
    print("=" * 64)
    by_comm = defaultdict(list)
    for nid, c in leiden_map.items():
        by_comm[c].append(nid)

    for comm, members in sorted(by_comm.items(), key=lambda x: -len(x[1]))[:8]:
        cur_clusters = Counter(
            cname_of.get(current_map[n], current_map[n][:8]) if n in current_map else "(未分群)"
            for n in members
        )
        print(f"\n── Leiden 社群 #{comm}  ({len(members)} notes)")
        print(f"   原本散落在這些 cluster: {dict(cur_clusters)}")
        for n in members[:6]:
            t = title_of.get(n, "")[:40] or "(無標題)"
            print(f"     · {t}")
        if len(members) > 6:
            print(f"     … 還有 {len(members) - 6} 則")

    print("\n" + "=" * 64)
    print("判讀指引：")
    print(" - modularity 高(0.4+) 表示連結圖本身有清楚社群結構，值得換 Leiden。")
    print(" - ARI/NMI 高 → Leiden 跟現有分群大致一致(換過去風險低，但好處也小)。")
    print(" - ARI/NMI 低 但 Leiden 純度高 → Leiden 切得更乾淨，現有貪婪分群有混群問題。")
    print(" - 看抽樣：若某 Leiden 社群把原本散在多個 cluster 的同主題 note 收攏，就是賺到。")
    print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
