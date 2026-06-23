"""
Plan B 階段 1：Leiden shadow rebuild —— 唯讀（dry-run），不寫任何資料。

流程：
  1. 讀 connections → 去重成無向加權邊
  2. 跑兩層 Leiden（領域 coarse ⊃ 子題 fine，見 leiden_clusterer）
  3. 真孤兒（沒有邊的 ready note）用質心 fallback：pgvector 找最近的
     「已在圖內」鄰居，繼承其領域 / 子題
  4. 與現有質心貪婪分群比對，產出報告

階段 2 才會加 dry_run=False 把結果寫回 TopicClusterNote / supercluster_id。
本模組刻意不依賴 sklearn（指標用純 python 算）。
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ai.leiden_clusterer import (
    DEFAULT_FINE_RES,
    cluster_two_level,
)

logger = logging.getLogger(__name__)

# 使用者拍板：領域用 coarse=1.0（較聚焦），見 docs/plan_b_leiden_migration.md
REBUILD_COARSE_RES = 1.0
# fallback：pgvector 每則取前 N 個最近鄰，挑第一個落在「大領域錨點」的繼承領域
FALLBACK_NEIGHBOR_K = 30
# 小於此大小的領域視為雜訊，折進最近的大領域
MIN_DOMAIN_SIZE = 5


@dataclass
class ShadowReport:
    n_graph_nodes: int = 0
    n_edges: int = 0
    n_domains: int = 0
    n_subtopics: int = 0
    domain_modularity: float = 0.0
    nested_purity: float = 0.0
    # 孤兒處理
    n_orphans: int = 0
    n_orphans_rescued: int = 0          # fallback 成功補歸領域
    n_orphans_unassigned: int = 0
    # 與現有分群比對
    n_current_clusters: int = 0
    current_to_leiden_purity: float = 0.0   # 現有小群有多乾淨落進單一 Leiden 領域
    # 樣本（領域 -> 說明字串），給人看
    domain_samples: list = field(default_factory=list)
    # 大小分布
    largest_domain: int = 0
    median_domain: float = 0.0


async def _load_edges(db: AsyncSession):
    """讀 connections，去重成無向邊（同一對取最大 strength）。"""
    rows = (await db.execute(text(
        "SELECT source_note_id, target_note_id, strength FROM connections"
    ))).all()
    best = {}
    for s, t, w in rows:
        if s == t:
            continue
        key = (s, t) if s < t else (t, s)
        w = float(w) if w is not None else 1.0
        if key not in best or w > best[key]:
            best[key] = w
    return [(a, b, w) for (a, b), w in best.items()]


async def _orphan_fallback(db: AsyncSession, domain_of: dict, subtopic_of: dict):
    """真孤兒（ready 但不在圖內）→ pgvector 找最近的已分群鄰居，繼承領域 / 子題。

    回傳 (rescued_domain, rescued_subtopic, n_unassigned)。不寫入 DB。
    """
    universe = (await db.execute(text(
        "SELECT id FROM notes "
        "WHERE status IN ('ready','linking_pending') AND embedding IS NOT NULL"
    ))).scalars().all()

    orphans = [n for n in universe if n not in domain_of]
    rescued_domain, rescued_subtopic = {}, {}
    unassigned = 0

    for i, nid in enumerate(orphans):
        rows = (await db.execute(text("""
            SELECT n2.id AS tid
            FROM notes n1, notes n2
            WHERE n1.id = :nid
              AND n2.id != :nid
              AND n2.embedding IS NOT NULL
              AND n2.status IN ('ready','linking_pending')
            ORDER BY n1.embedding <=> n2.embedding
            LIMIT :k
        """), {"nid": nid, "k": FALLBACK_NEIGHBOR_K})).scalars().all()
        # 挑第一個已在圖內的鄰居
        anchor = next((t for t in rows if t in domain_of), None)
        if anchor is None:
            unassigned += 1
            continue
        rescued_domain[nid] = domain_of[anchor]
        rescued_subtopic[nid] = subtopic_of[anchor]
        if (i + 1) % 500 == 0:
            logger.info("孤兒 fallback 進度 %d/%d", i + 1, len(orphans))

    return rescued_domain, rescued_subtopic, len(orphans), unassigned


async def compute_shadow_rebuild(
    db: AsyncSession,
    coarse_res: float = DEFAULT_COARSE_RES,
    fine_res: float = DEFAULT_FINE_RES,
) -> ShadowReport:
    """唯讀計算 Leiden 兩層分群 + 孤兒 fallback，與現有分群比對，回傳報告。"""
    rep = ShadowReport()

    edges = await _load_edges(db)
    rep.n_edges = len(edges)
    if not edges:
        return rep

    res = cluster_two_level(edges, coarse_res=coarse_res, fine_res=fine_res)
    domain_of = dict(res.domain_of)
    subtopic_of = dict(res.subtopic_of)
    rep.n_graph_nodes = res.n_nodes
    rep.domain_modularity = res.domain_modularity
    rep.nested_purity = res.nested_purity

    # 孤兒 fallback（合併進 domain_of / subtopic_of，僅供報告，不寫 DB）
    rd, rs, n_orphans, n_unassigned = await _orphan_fallback(db, domain_of, subtopic_of)
    domain_of.update(rd)
    subtopic_of.update(rs)
    rep.n_orphans = n_orphans
    rep.n_orphans_rescued = len(rd)
    rep.n_orphans_unassigned = n_unassigned

    rep.n_domains = len(set(domain_of.values()))
    rep.n_subtopics = len(set(subtopic_of.values()))

    # 大小分布
    dom_sizes = sorted(Counter(domain_of.values()).values(), reverse=True)
    rep.largest_domain = dom_sizes[0] if dom_sizes else 0
    rep.median_domain = dom_sizes[len(dom_sizes) // 2] if dom_sizes else 0.0

    # 與現有分群比對
    current = dict((await db.execute(text(
        "SELECT note_id, cluster_id FROM topic_cluster_notes"
    ))).all())
    rep.n_current_clusters = len(set(current.values()))

    common = [n for n in domain_of if n in current]
    if common:
        # 現有小群相對 Leiden 領域的純度：每個現有群多數落在同一 Leiden 領域的比例
        cur_groups = defaultdict(list)
        for n in common:
            cur_groups[current[n]].append(domain_of[n])
        total = sum(len(v) for v in cur_groups.values())
        pure = sum(Counter(v).most_common(1)[0][1] for v in cur_groups.values())
        rep.current_to_leiden_purity = pure / total if total else 0.0

    # 樣本：最大的幾個 Leiden 領域 + 它合併了哪些現有群
    names = dict((await db.execute(text(
        "SELECT id, COALESCE(name, '') FROM topic_clusters"
    ))).all())
    titles = dict((await db.execute(text(
        "SELECT id, COALESCE(title, '') FROM notes"
    ))).all())

    members_by_domain = defaultdict(list)
    for nid, dom in domain_of.items():
        members_by_domain[dom].append(nid)

    for dom, members in sorted(members_by_domain.items(), key=lambda x: -len(x[1]))[:6]:
        old_clusters = Counter(
            names.get(current[n]) or (current[n][:8] if n in current else "?")
            for n in members if n in current
        )
        n_subs = len({subtopic_of[n] for n in members})
        sample_titles = [titles.get(n, "")[:32] for n in members[:3] if titles.get(n)]
        rep.domain_samples.append(
            f"領域({len(members)}則, {n_subs}子題) 併自 {len(old_clusters)} 個現有群"
            f" | 例: {' / '.join(sample_titles)}"
        )

    return rep


def format_report(rep: ShadowReport, coarse_res: float, fine_res: float) -> str:
    lines = [
        "=" * 64,
        "Leiden Shadow Rebuild 報告 —— 唯讀（未寫入）",
        f"resolution: 領域={coarse_res} / 子題={fine_res}",
        "=" * 64,
        f"圖節點(有邊的note): {rep.n_graph_nodes}   邊數: {rep.n_edges}",
        "-" * 64,
        f"Leiden 領域數:   {rep.n_domains}   (現有質心群: {rep.n_current_clusters})",
        f"Leiden 子題數:   {rep.n_subtopics}",
        f"領域 modularity: {rep.domain_modularity:.4f}",
        f"巢狀純度:        {rep.nested_purity:.4f}",
        f"最大領域:        {rep.largest_domain} 則   中位: {rep.median_domain:.0f} 則",
        "-" * 64,
        f"孤兒(無邊 ready note): {rep.n_orphans}",
        f"  fallback 補歸領域:   {rep.n_orphans_rescued}",
        f"  仍無法歸屬:          {rep.n_orphans_unassigned}",
        "-" * 64,
        f"現有群→Leiden領域 純度: {rep.current_to_leiden_purity:.3f}"
        "  (高=現有碎片大多乾淨併入單一 Leiden 領域)",
        "-" * 64,
        "最大領域樣本：",
    ]
    for s in rep.domain_samples:
        lines.append(f"  · {s}")
    lines.append("=" * 64)
    lines.append("這是 shadow（dry-run）。確認領域數合理、巢狀純度高、")
    lines.append("孤兒大多被 fallback 救回後，階段 2 才寫回 DB。")
    lines.append("=" * 64)
    return "\n".join(lines)
