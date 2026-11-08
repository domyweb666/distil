"""
Leiden resolution 掃描 —— 唯讀，不動正式 pipeline、不寫 DB。

圖大改（連結層重做：去重、全庫重驗、標籤權重）之後，resolution 要重掃一次再固定進 config。
這支吃的邊跟正式 rebuild 同一套（leiden_rebuild._load_edges：去重成無向邊＋標籤 Jaccard 權重），
掃出來的數字才對得上正式重建。

兩段：
  1. 領域層：掃一排 coarse resolution，看領域數 / modularity / 最大 / 中位數
  2. 子題層：固定 coarse，掃一排 fine resolution，看「(領域, 子題) 配對」的大小分布——
     這才是多米在地圖上看到、chunker 拿去切文章的單位。目標：配對中位數 20～40 則、
     住在 ≥72 則巨型配對裡的筆記比例明顯掉（審查基準 83%）。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_resolution_scan.py
    .venv/Scripts/python -X utf8 scripts/leiden_resolution_scan.py --coarse 1.0 --fine-list 2,3,4,6,8
    （--tag-weight 0 看不加標籤的對照；--cold 不拿上一版歸屬當起點）

選定後把值寫進 ~/.ainote/config.json：leiden_coarse_resolution / leiden_fine_resolution，
再跑 scripts/leiden_maintain.py 重建。
"""
import argparse
import asyncio
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.services.ai.leiden_clusterer import (  # noqa: E402
    DEFAULT_SEED,
    _build_graph,
    _partition,
    initial_membership,
)
from app.services.ai.leiden_rebuild import (  # noqa: E402
    MIN_DOMAIN_SIZE,
    _load_edges,
    _load_prior,
    _resolve_params,
)
from app.services.ai.leiden_metrics import adjusted_rand_index  # noqa: E402

DEFAULT_COARSE_LIST = [0.5, 0.7, 1.0, 1.5, 2.0]
DEFAULT_FINE_LIST = [2.0, 3.0, 4.0, 6.0, 8.0, 12.0]
MATURE_PAIR = 8     # 子題成熟門檻（生文章用）
GIANT_PAIR = 72     # 審查報告裡「巨型配對」的門檻


def _csv_floats(s: str) -> list[float]:
    return [float(x) for x in s.split(",") if x.strip()]


def _mapping(part, node_ids):
    return {node_ids[v]: c for c, comm in enumerate(part) for v in comm}


def _size_row(mapping: dict) -> dict:
    sizes = sorted(Counter(mapping.values()).values(), reverse=True)
    return {
        "n": len(sizes),
        "largest": sizes[0] if sizes else 0,
        "median": statistics.median(sizes) if sizes else 0,
        "singletons": sum(1 for s in sizes if s == 1),
    }


def _pair_stats(domain_of: dict, subtopic_of: dict) -> dict:
    """(領域, 子題) 配對的大小分布，只算落在 ≥MIN_DOMAIN_SIZE 領域的節點（小領域正式流程會折掉）。"""
    dom_sizes = Counter(domain_of.values())
    big = {d for d, c in dom_sizes.items() if c >= MIN_DOMAIN_SIZE}
    pairs = Counter((domain_of[n], subtopic_of[n]) for n in domain_of if domain_of[n] in big)
    total = sum(pairs.values())
    if not total:
        return {"pairs": 0, "mature": 0, "median_mature": 0, "giant_share": 0.0, "largest": 0}
    mature = [s for s in pairs.values() if s >= MATURE_PAIR]
    giant = sum(s for s in pairs.values() if s >= GIANT_PAIR)
    return {
        "pairs": len(pairs),
        "mature": len(mature),
        "median_mature": statistics.median(mature) if mature else 0,
        "giant_share": giant / total,
        "largest": max(pairs.values()),
    }


def _purity(domain_of: dict, subtopic_of: dict) -> float:
    sub_to_dom = defaultdict(list)
    for n, s in subtopic_of.items():
        sub_to_dom[s].append(domain_of[n])
    total = sum(len(v) for v in sub_to_dom.values())
    pure = sum(Counter(v).most_common(1)[0][1] for v in sub_to_dom.values())
    return pure / total if total else 1.0


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coarse", type=float, default=None, help="子題掃描時固定的領域 resolution（不給讀 config）")
    ap.add_argument("--coarse-list", type=_csv_floats, default=DEFAULT_COARSE_LIST)
    ap.add_argument("--fine-list", type=_csv_floats, default=DEFAULT_FINE_LIST)
    ap.add_argument("--tag-weight", type=float, default=None, help="不給讀 config leiden_tag_weight")
    ap.add_argument("--cold", action="store_true", help="不拿上一版 leiden_assignments 當起點")
    ap.add_argument("--seed2", type=int, default=7, help="穩定度對照用的第二個種子")
    args = ap.parse_args()

    coarse_res, fine_res_cfg, tag_weight = _resolve_params(args.coarse, None, args.tag_weight)

    async with AsyncSessionLocal() as db:
        edges = await _load_edges(db, tag_weight)
        prior_dom, prior_sub = ({}, {}) if args.cold else await _load_prior(db)
    if not edges:
        print("[沒有連結邊] connections 表是空的。")
        return

    try:
        g, node_ids = _build_graph(edges)
    except ImportError:
        print("\n[缺套件] .venv/Scripts/pip install python-igraph leidenalg\n")
        sys.exit(1)

    init_dom = initial_membership(node_ids, prior_dom)
    init_sub = initial_membership(node_ids, prior_sub)
    mode = "暖啟動" if init_dom else "冷啟動"

    print("=" * 78)
    print(f"Leiden resolution 掃描 —— 唯讀   標籤權重={tag_weight}   {mode}")
    print("=" * 78)
    print(f"圖節點數: {g.vcount()}   邊數: {g.ecount()}   config 目前: 領域={coarse_res} / 子題={fine_res_cfg}")

    # ── 1. 領域層 ──
    print("-" * 78)
    print("領域層（coarse）")
    print(f"{'res':>6} | {'領域數':>6} | {'modularity':>10} | {'最大':>6} | {'中位':>6} | {'單例':>6} | {'換種子ARI':>9}")
    print("-" * 78)
    for res in args.coarse_list:
        p = _partition(g, res, DEFAULT_SEED, init_dom)
        p2 = _partition(g, res, args.seed2, init_dom)
        m, m2 = _mapping(p, node_ids), _mapping(p2, node_ids)
        s = _size_row(m)
        print(f"{res:>6.2f} | {s['n']:>6} | {p.modularity:>10.4f} | {s['largest']:>6} | "
              f"{s['median']:>6.0f} | {s['singletons']:>6} | {adjusted_rand_index(m, m2):>9.3f}")

    # ── 2. 子題層（固定 coarse）──
    coarse_part = _partition(g, coarse_res, DEFAULT_SEED, init_dom)
    domain_of = _mapping(coarse_part, node_ids)
    print("-" * 78)
    print(f"子題層（fine），領域固定 res={coarse_res}；配對 = (領域, 子題)，只算 ≥{MIN_DOMAIN_SIZE} 則的領域")
    print(f"{'res':>6} | {'子題數':>6} | {'巢狀純度':>8} | {'配對數':>6} | {'成熟≥8':>6} | "
          f"{'成熟中位':>8} | {'最大配對':>8} | {'住巨型≥72':>9} | {'換種子ARI':>9}")
    print("-" * 78)
    for res in args.fine_list:
        p = _partition(g, res, DEFAULT_SEED, init_sub)
        p2 = _partition(g, res, args.seed2, init_sub)
        sub, sub2 = _mapping(p, node_ids), _mapping(p2, node_ids)
        ps = _pair_stats(domain_of, sub)
        print(f"{res:>6.2f} | {len(p):>6} | {_purity(domain_of, sub):>8.3f} | {ps['pairs']:>6} | "
              f"{ps['mature']:>6} | {ps['median_mature']:>8.0f} | {ps['largest']:>8} | "
              f"{ps['giant_share'] * 100:>8.1f}% | {adjusted_rand_index(sub, sub2):>9.3f}")

    print("-" * 78)
    print("讀法：")
    print(" - 領域層挑領域數看得過來（幾十個）、modularity 高、換種子 ARI 高的。")
    print(" - 子題層挑『成熟中位』落在 20～40 則、『住巨型』明顯低於 83%（審查基準）、巢狀純度仍 0.9 以上的。")
    print(" - 選定後寫 config：leiden_coarse_resolution / leiden_fine_resolution，再跑 scripts/leiden_maintain.py。")
    print("=" * 78)


if __name__ == "__main__":
    asyncio.run(main())
