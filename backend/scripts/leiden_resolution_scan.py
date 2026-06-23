"""
Leiden resolution 掃描 + 兩層巢狀分析 —— 唯讀，不動正式 pipeline。

承接 leiden_poc.py 的發現（現有質心聚類碎片化）。這支做兩件事：
  1. 掃一排 resolution 值，看群數/modularity/大小分布如何變化，
     幫你挑出「領域層(粗)」和「子題層(細)」各自的甜蜜點。
  2. 用挑出的 粗/細 兩個 resolution，分析子題如何巢狀進領域，
     驗證能不能一次取代現有 cluster + SuperCluster 兩層貪婪邏輯。

跑法（Windows，從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_resolution_scan.py

相依：python-igraph, leidenalg（已隨 leiden_poc 安裝）。
本 script 不會寫入任何資料。
"""
import asyncio
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

# 掃描的 resolution 值。值大→細，值小→粗。
RESOLUTIONS = [0.3, 0.5, 0.7, 1.0, 1.5, 2.0, 3.0]
# 兩層巢狀分析用的（粗=領域, 細=子題）；掃描表出來後可手動改這兩個值再跑一次。
COARSE_RES = 0.5
FINE_RES = 2.0


async def load_data():
    async with AsyncSessionLocal() as db:
        edges = (await db.execute(text(
            "SELECT source_note_id, target_note_id, strength FROM connections"
        ))).all()
        titles = dict((await db.execute(text(
            "SELECT id, COALESCE(title, '') FROM notes"
        ))).all())
    return edges, titles


def build_graph(edges):
    import igraph as ig
    node_ids = sorted({e[0] for e in edges} | {e[1] for e in edges})
    idx = {nid: i for i, nid in enumerate(node_ids)}
    g = ig.Graph(n=len(node_ids), edges=[(idx[s], idx[t]) for s, t, _ in edges])
    g.es["weight"] = [float(w) if w is not None else 1.0 for _, _, w in edges]
    return g, node_ids


def partition_at(g, resolution):
    import leidenalg
    return leidenalg.find_partition(
        g, leidenalg.RBConfigurationVertexPartition,
        weights="weight", resolution_parameter=resolution, seed=42,
    )


def size_stats(part):
    sizes = sorted((len(c) for c in part), reverse=True)
    singletons = sum(1 for s in sizes if s == 1)
    return {
        "n": len(sizes),
        "largest": sizes[0] if sizes else 0,
        "median": statistics.median(sizes) if sizes else 0,
        "singletons": singletons,
        "mod": part.modularity,
    }


async def main():
    edges, titles = await load_data()
    if not edges:
        print("[沒有連結邊] connections 表是空的。")
        return

    try:
        g, node_ids = build_graph(edges)
    except ImportError:
        print("\n[缺套件] .venv/Scripts/pip install python-igraph leidenalg\n")
        sys.exit(1)

    print("=" * 72)
    print("Leiden resolution 掃描 —— 唯讀")
    print("=" * 72)
    print(f"圖節點數: {g.vcount()}   邊數: {g.ecount()}")
    print(f"（對照：現有質心聚類 = 2656 群，極度碎片化）")
    print("-" * 72)
    print(f"{'resolution':>10} | {'群數':>6} | {'modularity':>10} | {'最大群':>6} | {'中位數':>6} | {'單例群':>6}")
    print("-" * 72)

    cache = {}
    for res in RESOLUTIONS:
        part = partition_at(g, res)
        cache[res] = part
        s = size_stats(part)
        print(f"{res:>10.1f} | {s['n']:>6} | {s['mod']:>10.4f} | "
              f"{s['largest']:>6} | {s['median']:>6.0f} | {s['singletons']:>6}")

    print("-" * 72)
    print("讀法：群數隨 resolution 上升而增加。挑『領域層』要群數少(粗)、")
    print("     挑『子題層』要群數多但 modularity 仍高(細)。單例群太多代表切過頭。")

    # ── 兩層巢狀分析 ────────────────────────────────────────────────
    coarse = cache.get(COARSE_RES) or partition_at(g, COARSE_RES)
    fine = cache.get(FINE_RES) or partition_at(g, FINE_RES)

    coarse_of = {node_ids[v]: c for c, comm in enumerate(coarse) for v in comm}
    fine_of = {node_ids[v]: c for c, comm in enumerate(fine) for v in comm}

    print("\n" + "=" * 72)
    print(f"兩層巢狀分析：領域層(res={COARSE_RES}) ⊃ 子題層(res={FINE_RES})")
    print("=" * 72)

    # 每個領域底下有哪些子題
    domain_to_subs = defaultdict(set)
    for nid, dom in coarse_of.items():
        domain_to_subs[dom].add(fine_of[nid])

    # 子題是否乾淨巢狀（每個細群幾乎只落在一個領域）= 純度
    sub_to_domains = defaultdict(list)
    for nid in fine_of:
        sub_to_domains[fine_of[nid]].append(coarse_of[nid])
    nested_pure = sum(
        Counter(doms).most_common(1)[0][1] for doms in sub_to_domains.values()
    ) / len(fine_of)
    print(f"巢狀純度: {nested_pure:.3f}  (1.0 = 每個子題乾淨歸屬單一領域，兩層結構成立)")
    print(f"領域數: {len(domain_to_subs)}   子題數: {len(sub_to_domains)}")

    # 列最大的幾個領域，看它底下的子題切分
    members_by_domain = defaultdict(list)
    for nid, dom in coarse_of.items():
        members_by_domain[dom].append(nid)

    print("\n最大的幾個『領域』及其底下『子題』切分：")
    for dom, members in sorted(members_by_domain.items(), key=lambda x: -len(x[1]))[:5]:
        subs = defaultdict(list)
        for n in members:
            subs[fine_of[n]].append(n)
        print(f"\n── 領域 #{dom}  ({len(members)} notes, {len(subs)} 個子題)")
        for sub, snotes in sorted(subs.items(), key=lambda x: -len(x[1]))[:4]:
            sample = next((titles.get(n, "") for n in snotes if titles.get(n)), "(無標題)")
            print(f"     子題#{sub} ({len(snotes)}則) 例：{sample[:38]}")
        if len(subs) > 4:
            print(f"     … 還有 {len(subs) - 4} 個子題")

    print("\n" + "=" * 72)
    print("下一步判讀：")
    print(f" - 若巢狀純度高(0.9+)，代表 res={COARSE_RES}/{FINE_RES} 這組粗細能直接當")
    print("   領域+子題兩層，一次取代現有 cluster + SuperCluster 兩層貪婪。")
    print(" - 若某領域底下子題太多/太碎，調高 COARSE_RES 或調低 FINE_RES 再跑。")
    print(" - 選定後才談接進正式 pipeline（先 git 備份 + 補 smoke test）。")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(main())
