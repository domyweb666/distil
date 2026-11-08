"""
連結層重做的驗收指標 —— 唯讀，不呼叫 LLM、不寫 DB。

對應 docs/linking_audit_2026-11-07.md「做完怎麼驗」那節，一次算完六項，旁邊放 2026-11-07 的基準線：

  1. 零驗證邊筆記數與比例（基準 4,128 / 31%）
  2. 度數 ≤ 2 的筆記比例（基準 38%）
  3. 靠最近錨點 fallback 歸戶的比例（基準 24%；看「目前地圖」= 上次維護寫進 leiden_assignments 的）
  4. 換隨機種子重跑領域層的一致度 ARI（基準 0.722；冷啟動與暖啟動各算一次）
  5. 住在 ≥72 則巨型 (領域, 子題) 配對的筆記比例（基準 83%）與成熟配對中位數（目標 20～40）
  6. 抽 N 條相似度 0.60～0.70 帶的新驗證邊，給人眼看誤連（寫成 markdown 表）

另外印重驗進度（linking_version 蓋到哪），因為重驗沒跑完之前這些數字都是中途值。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/linking_metrics.py
    .venv/Scripts/python -X utf8 scripts/linking_metrics.py --out ../docs/linking_metrics_2026-11-09.md --samples 30
"""
import argparse
import asyncio
import random
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.services.ai.connector import LINKING_VERSION, UNVERIFIED_PREFIX  # noqa: E402
from app.services.ai.leiden_clusterer import (  # noqa: E402
    DEFAULT_SEED,
    _build_graph,
    _partition,
    initial_membership,
)
from app.services.ai.leiden_metrics import adjusted_rand_index  # noqa: E402
from app.services.ai.leiden_rebuild import (  # noqa: E402
    MIN_DOMAIN_SIZE,
    _load_edges,
    _load_prior,
    _resolve_params,
)

GIANT_PAIR = 72
MATURE_PAIR = 8
BAND_LO, BAND_HI = 0.60, 0.70

# 2026-11-07 審查快照（docs/linking_audit_2026-11-07.md「數據」節）
BASELINE = {
    "ready": 13389,
    "zero_verified": 4128,
    "zero_verified_pct": 31.0,
    "deg_le2_pct": 38.0,
    "fallback_pct": 24.0,
    "ari": 0.722,
    "giant_pct": 83.0,
    "verified_share_pct": 37.0,
}


def _pct(n, d) -> float:
    return 100.0 * n / d if d else 0.0


def _mapping(part, node_ids):
    return {node_ids[v]: c for c, comm in enumerate(part) for v in comm}


def _pair_stats(domain_of: dict, subtopic_of: dict) -> dict:
    dom_sizes = Counter(domain_of.values())
    big = {d for d, c in dom_sizes.items() if c >= MIN_DOMAIN_SIZE}
    pairs = Counter((domain_of[n], subtopic_of[n]) for n in domain_of if domain_of[n] in big)
    total = sum(pairs.values())
    if not total:
        return {"pairs": 0, "mature": 0, "median_mature": 0, "giant_pct": 0.0, "largest": 0}
    mature = [s for s in pairs.values() if s >= MATURE_PAIR]
    giant = sum(s for s in pairs.values() if s >= GIANT_PAIR)
    return {
        "pairs": len(pairs),
        "mature": len(mature),
        "median_mature": statistics.median(mature) if mature else 0,
        "giant_pct": _pct(giant, total),
        "largest": max(pairs.values()),
    }


async def collect(db, n_samples: int, seed2: int, since: str | None) -> dict:
    out: dict = {"now": datetime.now().strftime("%Y-%m-%d %H:%M")}

    # ── 筆記與重驗進度 ──
    ready_ids = set((await db.execute(text(
        "SELECT id FROM notes WHERE status = 'ready'"
    ))).scalars().all())
    out["ready"] = len(ready_ids)
    out["relinked"] = (await db.execute(text(
        "SELECT COUNT(*) FROM notes WHERE status = 'ready' AND linking_version = :v"
    ), {"v": LINKING_VERSION})).scalar_one()
    out["relink_pct"] = _pct(out["relinked"], out["ready"])

    # ── 邊 ──
    rows = (await db.execute(text(
        "SELECT source_note_id, target_note_id, explanation FROM connections"
    ))).all()
    out["edge_rows"] = len(rows)
    und: dict = {}
    for s, t, ex in rows:
        if s == t:
            continue
        key = (s, t) if s < t else (t, s)
        verified = not (ex or "").startswith(UNVERIFIED_PREFIX)
        und[key] = und.get(key, False) or verified
    out["edges_und"] = len(und)
    out["edges_verified"] = sum(1 for v in und.values() if v)
    out["verified_share_pct"] = _pct(out["edges_verified"], out["edges_und"])

    deg: Counter = Counter()
    vdeg: Counter = Counter()
    for (a, b), v in und.items():
        deg[a] += 1
        deg[b] += 1
        if v:
            vdeg[a] += 1
            vdeg[b] += 1
    out["zero_verified"] = sum(1 for n in ready_ids if vdeg[n] == 0)
    out["zero_verified_pct"] = _pct(out["zero_verified"], out["ready"])
    out["one_verified"] = sum(1 for n in ready_ids if vdeg[n] == 1)
    out["ge3_verified"] = sum(1 for n in ready_ids if vdeg[n] >= 3)
    out["ge3_verified_pct"] = _pct(out["ge3_verified"], out["ready"])
    out["deg_le2"] = sum(1 for n in ready_ids if deg[n] <= 2)
    out["deg_le2_pct"] = _pct(out["deg_le2"], out["ready"])
    out["isolated"] = sum(1 for n in ready_ids if deg[n] == 0)

    # ── 目前地圖（上次維護寫進去的）──
    assign = (await db.execute(text(
        "SELECT note_id, domain_idx, subtopic_idx, source FROM leiden_assignments"
    ))).all()
    out["map_assigned"] = len(assign)
    out["map_fallback"] = sum(1 for _n, _d, _s, src in assign if src == "fallback")
    out["map_fallback_pct"] = _pct(out["map_fallback"], len(assign))
    map_dom = {n: d for n, d, _s, _src in assign}
    map_sub = {n: s for n, _d, s, _src in assign}
    pairs_all = Counter((d, s) for _n, d, s, _src in assign)
    giant_notes = sum(c for c in pairs_all.values() if c >= GIANT_PAIR)
    mature = [c for c in pairs_all.values() if c >= MATURE_PAIR]
    out["map_pairs"] = len(pairs_all)
    out["map_giant_pct"] = _pct(giant_notes, len(assign))
    out["map_median_mature"] = statistics.median(mature) if mature else 0
    out["map_domains"] = len(set(map_dom.values()))

    # ── 現在這張圖重新切一次（不寫入）──
    coarse_res, fine_res, tag_weight = _resolve_params(None, None, None)
    out.update(coarse_res=coarse_res, fine_res=fine_res, tag_weight=tag_weight)
    edges = await _load_edges(db, tag_weight)
    if edges:
        g, node_ids = _build_graph(edges)
        init_dom = initial_membership(node_ids, map_dom)
        init_sub = initial_membership(node_ids, map_sub)
        cold1 = _mapping(_partition(g, coarse_res, DEFAULT_SEED), node_ids)
        cold2 = _mapping(_partition(g, coarse_res, seed2), node_ids)
        out["ari_cold"] = adjusted_rand_index(cold1, cold2)
        if init_dom:
            warm1 = _mapping(_partition(g, coarse_res, DEFAULT_SEED, init_dom), node_ids)
            warm2 = _mapping(_partition(g, coarse_res, seed2, init_dom), node_ids)
            out["ari_warm"] = adjusted_rand_index(warm1, warm2)
            out["ari_warm_vs_map"] = adjusted_rand_index(map_dom, warm1)
            fine1 = _mapping(_partition(g, fine_res, DEFAULT_SEED, init_sub), node_ids)
            out["fresh_pairs"] = _pair_stats(warm1, fine1)
        else:
            out["ari_warm"] = None
            out["ari_warm_vs_map"] = None
            fine1 = _mapping(_partition(g, fine_res, DEFAULT_SEED), node_ids)
            out["fresh_pairs"] = _pair_stats(cold1, fine1)
        out["graph_nodes"] = g.vcount()
    else:
        out["graph_nodes"] = 0

    # ── 抽樣：0.60～0.70 帶的新驗證邊 ──
    if since is None:
        since = (await db.execute(text(
            "SELECT MIN(c.created_at) FROM connections c JOIN notes n ON n.id = c.source_note_id "
            "WHERE n.linking_version = :v AND c.explanation NOT LIKE :pfx"
        ), {"v": LINKING_VERSION, "pfx": UNVERIFIED_PREFIX + "%"})).scalar_one()
    out["since"] = since
    samples = []
    if since:
        cand = (await db.execute(text("""
            SELECT c.source_note_id, c.target_note_id, c.strength, c.explanation, c.created_at,
                   1 - vec_distance_cosine(a.embedding, b.embedding) AS cos,
                   COALESCE(a.title, ''), COALESCE(b.title, '')
            FROM connections c
            JOIN notes a ON a.id = c.source_note_id
            JOIN notes b ON b.id = c.target_note_id
            WHERE c.created_at >= :since
              AND c.explanation NOT LIKE :pfx
              AND a.embedding IS NOT NULL AND b.embedding IS NOT NULL
        """), {"since": since, "pfx": UNVERIFIED_PREFIX + "%"})).all()
        out["new_verified_edges"] = len(cand)
        band_hist: Counter = Counter()
        band = []
        for r in cand:
            cos = float(r[5]) if r[5] is not None else 0.0
            band_hist[round(cos, 1)] += 1
            if BAND_LO <= cos < BAND_HI:
                band.append(r)
        out["new_edge_cos_hist"] = sorted(band_hist.items())
        out["band_total"] = len(band)
        rng = random.Random(42)
        rng.shuffle(band)
        samples = band[:n_samples]
    out["samples"] = samples
    return out


def _fmt(d: dict) -> str:
    L = []
    b = BASELINE
    L.append(f"# 連結層驗收指標（{d['now']}）")
    L.append("")
    L.append(f"重驗進度：{d['relinked']:,} / {d['ready']:,} 則 ready 已蓋 linking_version={LINKING_VERSION}"
             f"（{d['relink_pct']:.1f}%）。"
             + ("**重驗沒跑完，以下是中途值。**" if d['relink_pct'] < 99.5 else "重驗已完成。"))
    L.append("")
    L.append("| 指標 | 2026-11-07 基準 | 現在 | 方向 |")
    L.append("| --- | --- | --- | --- |")
    L.append(f"| ready 筆記 | {b['ready']:,} | {d['ready']:,} | |")
    L.append(f"| 無向邊 / 其中驗證過 | 36,219 / 37% | {d['edges_und']:,} / {d['verified_share_pct']:.0f}% | 驗證比例往上 |")
    L.append(f"| 零驗證邊筆記 | {b['zero_verified']:,}（{b['zero_verified_pct']:.0f}%） | "
             f"{d['zero_verified']:,}（{d['zero_verified_pct']:.1f}%） | 往下 |")
    L.append(f"| ≥3 條驗證邊筆記 | 3,571（27%） | {d['ge3_verified']:,}（{d['ge3_verified_pct']:.1f}%） | 往上 |")
    L.append(f"| 度數 ≤2 筆記 | {b['deg_le2_pct']:.0f}% | {d['deg_le2_pct']:.1f}%（{d['deg_le2']:,}；完全無邊 {d['isolated']:,}） | 往下 |")
    L.append(f"| fallback 歸戶（目前地圖） | {b['fallback_pct']:.0f}% | {d['map_fallback_pct']:.1f}%"
             f"（{d['map_fallback']:,} / {d['map_assigned']:,}） | 往下 |")
    ari_warm = f"{d['ari_warm']:.3f}" if d.get("ari_warm") is not None else "—"
    L.append(f"| 換種子 ARI（領域層） | {b['ari']:.3f} | 冷啟動 {d.get('ari_cold', 0):.3f} / 暖啟動 {ari_warm} | 往 0.85 以上 |")
    L.append(f"| 住巨型配對 ≥{GIANT_PAIR}（目前地圖） | {b['giant_pct']:.0f}% | {d['map_giant_pct']:.1f}%"
             f"（成熟配對中位 {d['map_median_mature']:.0f} 則，{d['map_pairs']} 配對 / {d['map_domains']} 領域） | 掉到一半以下 |")
    fp = d.get("fresh_pairs")
    if fp:
        L.append(f"| 住巨型配對（現圖重切，res {d['coarse_res']}/{d['fine_res']}，標籤權重 {d['tag_weight']}） | — | "
                 f"{fp['giant_pct']:.1f}%（成熟配對中位 {fp['median_mature']:.0f} 則，最大 {fp['largest']}，{fp['pairs']} 配對） | 同上 |")
    if d.get("ari_warm_vs_map") is not None:
        L.append(f"| 暖啟動重切 vs 目前地圖 ARI | — | {d['ari_warm_vs_map']:.3f} | 愈高地圖愈穩 |")
    L.append("")
    L.append(f"圖：{d.get('graph_nodes', 0):,} 個有邊的節點。")
    L.append("")
    L.append(f"## 新驗證邊（{d.get('since') or '—'} 起）")
    L.append("")
    if d.get("new_verified_edges") is not None:
        hist = "、".join(f"{k:.1f}: {v}" for k, v in d["new_edge_cos_hist"])
        L.append(f"共 {d['new_verified_edges']:,} 條；相似度分布（四捨五入到 0.1）：{hist}。"
                 f"落在 {BAND_LO:.2f}～{BAND_HI:.2f} 帶的 {d['band_total']:,} 條，抽 {len(d['samples'])} 條：")
        L.append("")
        L.append("| # | 相似度 | 強度 | 筆記 A | 筆記 B | LLM 說明 | 人眼判定 |")
        L.append("| --- | --- | --- | --- | --- | --- | --- |")
        for i, r in enumerate(d["samples"], 1):
            s, t, strength, ex, _ca, cos, ta, tb = r
            ex = (ex or "").replace("|", "／").replace("\n", " ")[:120]
            L.append(f"| {i} | {float(cos):.3f} | {float(strength):.2f} | {ta[:40].replace('|', '／')} | "
                     f"{tb[:40].replace('|', '／')} | {ex} | |")
    else:
        L.append("還沒有新驗證邊。")
    L.append("")
    L.append("人眼判定欄留白給多米填：✅ 真有關 / ⚠️ 勉強 / ❌ 誤連。誤連要明顯少於舊 backfill 邊才算過。")
    return "\n".join(L)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=30)
    ap.add_argument("--seed2", type=int, default=7)
    ap.add_argument("--since", default=None, help="抽樣起點（ISO 時間），不給就取第一條重驗邊的時間")
    ap.add_argument("--out", default=None, help="把報告寫成 markdown 檔")
    args = ap.parse_args()

    async with AsyncSessionLocal() as db:
        d = await collect(db, args.samples, args.seed2, args.since)
    report = _fmt(d)
    print(report)
    if args.out:
        Path(args.out).write_text(report + "\n", encoding="utf-8")
        print(f"\n[已寫入] {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
