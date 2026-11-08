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

連結層重做第 3 步（2026-11-08）：
  - 暖啟動：重建前先讀上一版 leiden_assignments 當 Leiden 的起點，舊筆記只在圖真的逼它搬時才搬，
    新筆記各自起一個社群再被吸收。名字繼承（_carry_over_names）保留當保險。
  - 邊權重 = 連結 strength + leiden_tag_weight × 標籤 Jaccard（標籤先正規化成繁體、去標點）。
  - resolution 改讀 config（leiden_coarse_resolution / leiden_fine_resolution），重掃後只改 config。
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ai.leiden_clusterer import cluster_two_level
from app.services.ai.leiden_metrics import adjusted_rand_index, moved_fraction

logger = logging.getLogger(__name__)

# 2026-07 使用者拍板的預設（領域 coarse=1.0 較聚焦，見 docs/plan_b_leiden_migration.md）。
# 現在只當 config 沒設時的 fallback；正式值由 settings.leiden_coarse_resolution / leiden_fine_resolution 來。
REBUILD_COARSE_RES = 1.0
REBUILD_FINE_RES = 2.0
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
    # 小領域折疊
    n_small_domains: int = 0            # < MIN_DOMAIN_SIZE 的領域數
    n_small_domain_notes_refolded: int = 0
    # 與現有分群比對
    n_current_clusters: int = 0
    current_to_leiden_purity: float = 0.0   # 現有小群有多乾淨落進單一 Leiden 領域
    # 樣本（領域 -> 說明字串），給人看
    domain_samples: list = field(default_factory=list)
    # 大小分布
    largest_domain: int = 0
    median_domain: float = 0.0
    # 暖啟動：跟上一版比的穩定度
    coarse_res: float = 0.0
    fine_res: float = 0.0
    tag_weight: float = 0.0
    n_prior: int = 0                    # 上一版有歸屬、這次也在圖內的筆記數（0 = 冷啟動）
    domain_ari_vs_prior: float = 1.0    # 領域層與上一版的 ARI（1.0 = 完全一致）
    domain_moved_fraction: float = 0.0  # 舊筆記換領域的比例


def tag_jaccard(a: set, b: set) -> float:
    """兩篇筆記標籤集合的 Jaccard；任一邊沒標籤就 0。"""
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / len(a | b)


def weight_edges(edges, tags_of: dict, tag_weight: float):
    """邊權重 = strength + tag_weight × 標籤 Jaccard。tag_weight 為 0 時原樣回傳。"""
    if tag_weight <= 0 or not tags_of:
        return list(edges)
    out = []
    for a, b, w in edges:
        j = tag_jaccard(tags_of.get(a, frozenset()), tags_of.get(b, frozenset()))
        out.append((a, b, w + tag_weight * j))
    return out


async def _load_tags(db: AsyncSession) -> dict:
    """note_id -> 正規化後的標籤集合。用 dedup_key 正規化（NFKC、繁體、去標點空白、小寫），
    讓「認知偏誤」「認知偏差」這類簡繁或標點差異不算兩個標籤。"""
    from app.services.ingestion.text_cleaner import dedup_key

    rows = (await db.execute(text(
        "SELECT nt.note_id, t.name FROM note_tags nt JOIN tags t ON t.id = nt.tag_id"
    ))).all()
    norm_cache: dict = {}
    tags_of: dict = defaultdict(set)
    for nid, name in rows:
        if not name:
            continue
        key = norm_cache.get(name)
        if key is None:
            key = norm_cache[name] = dedup_key(name)
        if key:
            tags_of[nid].add(key)
    return {n: frozenset(s) for n, s in tags_of.items()}


async def _load_edges(db: AsyncSession, tag_weight: float = 0.0):
    """讀 connections，去重成無向邊（同一對取最大 strength），再依 tag_weight 加標籤 Jaccard。"""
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
    edges = [(a, b, w) for (a, b), w in best.items()]
    if tag_weight > 0 and edges:
        edges = weight_edges(edges, await _load_tags(db), tag_weight)
    return edges


async def _load_prior(db: AsyncSession):
    """上一版 leiden_assignments → (note_id -> domain_idx, note_id -> subtopic_idx)，暖啟動的起點。
    fallback 歸戶的也算：它當時離誰近就從誰的社群出發，進了圖自然會被鄰居修正。表不存在或空就回空 dict。"""
    try:
        rows = (await db.execute(text(
            "SELECT note_id, domain_idx, subtopic_idx FROM leiden_assignments"
        ))).all()
    except Exception as exc:  # 表還沒建（第一次跑）
        logger.info("讀不到上一版 leiden_assignments（%s），冷啟動", exc)
        return {}, {}
    return {n: d for n, d, _s in rows}, {n: s for n, _d, s in rows}


def _resolve_params(coarse_res, fine_res, tag_weight):
    """None 的參數補 config 值（config 讀不到就用模組常數）。"""
    try:
        from app.config import settings
        if coarse_res is None:
            coarse_res = settings.leiden_coarse_resolution
        if fine_res is None:
            fine_res = settings.leiden_fine_resolution
        if tag_weight is None:
            tag_weight = settings.leiden_tag_weight
    except Exception:  # pragma: no cover — config 壞掉時仍能跑
        pass
    return (
        REBUILD_COARSE_RES if coarse_res is None else float(coarse_res),
        REBUILD_FINE_RES if fine_res is None else float(fine_res),
        1.0 if tag_weight is None else float(tag_weight),
    )


async def _assign_by_nearest(
    db: AsyncSession,
    needy: list,
    anchor_domain: dict,
    anchor_subtopic: dict,
):
    """把 needy notes（孤兒或小領域成員）用 pgvector 找最近的「錨點 note」，
    繼承其領域 / 子題。錨點 = 已落在大領域的 note。

    回傳 (assigned_domain, assigned_subtopic, n_unassigned)。不寫入 DB。
    """
    assigned_domain, assigned_subtopic = {}, {}
    unassigned = 0
    for i, nid in enumerate(needy):
        rows = (await db.execute(text("""
            SELECT n2.id AS tid
            FROM notes n1, notes n2
            WHERE n1.id = :nid
              AND n2.id != :nid
              AND n2.embedding IS NOT NULL
              AND n2.status IN ('ready','linking_pending')
            ORDER BY vec_distance_cosine(n1.embedding, n2.embedding)
            LIMIT :k
        """), {"nid": nid, "k": FALLBACK_NEIGHBOR_K})).scalars().all()
        anchor = next((t for t in rows if t in anchor_domain), None)
        if anchor is None:
            unassigned += 1
            continue
        assigned_domain[nid] = anchor_domain[anchor]
        assigned_subtopic[nid] = anchor_subtopic[anchor]
        if (i + 1) % 500 == 0:
            logger.info("fallback 進度 %d/%d", i + 1, len(needy))
    return assigned_domain, assigned_subtopic, unassigned


async def _compute_assignments(
    db: AsyncSession,
    coarse_res: float | None = None,
    fine_res: float | None = None,
    tag_weight: float | None = None,
    warm_start: bool = True,
):
    """計算最終 note→領域/子題 歸屬。回傳 (domain_of, subtopic_of, source_of, rep)。

    source_of: note_id -> 'leiden'(圖內直接分群) | 'fallback'(孤兒/小領域補歸)。
    參數給 None 就讀 config。warm_start=True 以上一版 leiden_assignments 當起點。
    全程唯讀，不寫 DB。
    """
    coarse_res, fine_res, tag_weight = _resolve_params(coarse_res, fine_res, tag_weight)
    rep = ShadowReport(coarse_res=coarse_res, fine_res=fine_res, tag_weight=tag_weight)

    edges = await _load_edges(db, tag_weight)
    rep.n_edges = len(edges)
    if not edges:
        return {}, {}, {}, rep

    prior_dom, prior_sub = (await _load_prior(db)) if warm_start else ({}, {})
    res = cluster_two_level(
        edges, coarse_res=coarse_res, fine_res=fine_res,
        initial_domain=prior_dom or None, initial_subtopic=prior_sub or None,
    )
    domain_of = dict(res.domain_of)
    subtopic_of = dict(res.subtopic_of)
    rep.n_graph_nodes = res.n_nodes
    rep.domain_modularity = res.domain_modularity
    rep.nested_purity = res.nested_purity
    if prior_dom:
        rep.n_prior = sum(1 for n in domain_of if n in prior_dom)
        rep.domain_ari_vs_prior = adjusted_rand_index(prior_dom, domain_of)
        rep.domain_moved_fraction = moved_fraction(prior_dom, domain_of)

    # 大領域 = 錨點來源；小領域成員之後折進最近大領域
    dom_sizes = Counter(domain_of.values())
    small_domains = {d for d, c in dom_sizes.items() if c < MIN_DOMAIN_SIZE}
    rep.n_small_domains = len(small_domains)
    anchor_domain = {n: d for n, d in domain_of.items() if d not in small_domains}
    anchor_subtopic = {n: subtopic_of[n] for n in anchor_domain}

    # needy = 小領域成員 + 真孤兒（不在圖內的 ready note）
    universe = (await db.execute(text(
        "SELECT id FROM notes "
        "WHERE status IN ('ready','linking_pending') AND embedding IS NOT NULL"
    ))).scalars().all()
    small_members = [n for n, d in domain_of.items() if d in small_domains]
    orphans = [n for n in universe if n not in domain_of]
    rep.n_orphans = len(orphans)

    ad, as_, unassigned = await _assign_by_nearest(
        db, small_members + orphans, anchor_domain, anchor_subtopic
    )
    # 重建最終歸屬：錨點 + 被補歸的
    domain_of = dict(anchor_domain)
    subtopic_of = dict(anchor_subtopic)
    domain_of.update(ad)
    subtopic_of.update(as_)

    # 來源標記：錨點 = leiden，補歸 = fallback
    source_of = {n: "leiden" for n in anchor_domain}
    source_of.update({n: "fallback" for n in ad})

    rep.n_small_domain_notes_refolded = sum(1 for n in small_members if n in ad)
    rep.n_orphans_rescued = sum(1 for n in orphans if n in ad)
    rep.n_orphans_unassigned = sum(1 for n in orphans if n not in ad)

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

    return domain_of, subtopic_of, source_of, rep


async def compute_shadow_rebuild(
    db: AsyncSession,
    coarse_res: float | None = None,
    fine_res: float | None = None,
    tag_weight: float | None = None,
    warm_start: bool = True,
) -> ShadowReport:
    """唯讀：跑完整 Leiden rebuild 計算並回傳報告（不寫 DB）。參數 None = 讀 config。"""
    _d, _s, _src, rep = await _compute_assignments(
        db, coarse_res, fine_res, tag_weight, warm_start=warm_start
    )
    return rep


def _majority_names(new_of: dict, note_old_name: dict, min_coverage: float = 0.5) -> dict:
    """每個新社群以成員的「多數舊名」繼承名稱；覆蓋率不足則回 None（留待 LLM 命名）。"""
    members = defaultdict(list)
    for n, idx in new_of.items():
        members[idx].append(note_old_name.get(n))
    out = {}
    for idx, names in members.items():
        present = [x for x in names if x]
        if not present:
            out[idx] = None
            continue
        name, cnt = Counter(present).most_common(1)[0]
        out[idx] = name if cnt >= min_coverage * len(names) else None
    return out


async def _carry_over_names(db: AsyncSession, domain_of: dict, subtopic_of: dict):
    """重建前讀舊 leiden 層，用成員多數舊名繼承到新社群編號（Leiden idx 每次會變）。

    讓週期性維護在穩定狀態下幾乎不必重新呼叫 LLM 命名。
    子題名稱跟著 (domain, subtopic) 配對走；舊格式（domain_idx=NULL 的全域列）
    只在該配對沒有專屬名稱時當 fallback。
    回傳 (dom_names, sub_pair_names)，後者以 (domain_idx, subtopic_idx) 為鍵。
    """
    old_assign = (await db.execute(text(
        "SELECT note_id, domain_idx, subtopic_idx FROM leiden_assignments"
    ))).all()
    if not old_assign:
        return {}, {}
    old_dom_name = {idx: nm for idx, nm in (await db.execute(text(
        "SELECT idx, name FROM leiden_communities WHERE level='domain'"
    ))).all()}
    old_sub_rows = (await db.execute(text(
        "SELECT idx, domain_idx, name FROM leiden_communities WHERE level='subtopic'"
    ))).all()
    old_pair_name = {(d, s): nm for s, d, nm in old_sub_rows if d is not None}
    old_global_sub = {s: nm for s, d, nm in old_sub_rows if d is None}
    note_old_dom = {n: old_dom_name.get(d) for n, d, _s in old_assign}
    note_old_sub = {
        n: old_pair_name.get((d, s)) or old_global_sub.get(s)
        for n, d, s in old_assign
    }
    pair_of = {n: (domain_of[n], subtopic_of[n]) for n in domain_of}
    return (
        _majority_names(domain_of, note_old_dom),
        _majority_names(pair_of, note_old_sub),
    )


async def persist_rebuild(
    db: AsyncSession,
    coarse_res: float | None = None,
    fine_res: float | None = None,
    dry_run: bool = True,
    tag_weight: float | None = None,
    warm_start: bool = True,
) -> ShadowReport:
    """把 Leiden 結果寫進平行層（leiden_assignments / leiden_communities）。

    Option C：只動這兩張新表，wipe + rewrite；完全不碰 TopicCluster /
    SuperCluster / Draft。dry_run=True（預設）只計算不寫入。
    resolution / tag_weight 給 None 就讀 config；warm_start 以上一版歸屬當起點。
    """
    domain_of, subtopic_of, source_of, rep = await _compute_assignments(
        db, coarse_res, fine_res, tag_weight, warm_start=warm_start
    )
    if dry_run or not domain_of:
        return rep

    from app.models.leiden import LeidenAssignment, LeidenCommunity

    # 先用舊層的名稱做沿用（Leiden idx 每次會變，靠成員多數舊名繼承）
    dom_names, sub_names = await _carry_over_names(db, domain_of, subtopic_of)

    # wipe 舊的 Leiden 層（只此兩表）
    await db.execute(text("DELETE FROM leiden_assignments"))
    await db.execute(text("DELETE FROM leiden_communities"))
    await db.flush()

    # 寫 assignment
    for nid, dom in domain_of.items():
        db.add(LeidenAssignment(
            note_id=nid,
            domain_idx=int(dom),
            subtopic_idx=int(subtopic_of[nid]),
            source=source_of.get(nid, "leiden"),
        ))

    # 寫 community 中繼資料（沿用得到名稱者帶入，其餘留 NULL 待 LLM 命名）
    # subtopic 層一列一個 (domain, subtopic) 配對，名稱與草稿定址對齊
    dom_sizes = Counter(domain_of.values())
    pair_sizes = Counter((domain_of[n], subtopic_of[n]) for n in domain_of)
    for idx, size in dom_sizes.items():
        db.add(LeidenCommunity(level="domain", idx=int(idx), size=int(size),
                               name=dom_names.get(idx)))
    for (dom, sub), size in pair_sizes.items():
        db.add(LeidenCommunity(level="subtopic", idx=int(sub), domain_idx=int(dom),
                               size=int(size), name=sub_names.get((dom, sub))))

    await db.commit()
    logger.info(
        "Leiden persist: %d assignments, %d domains, %d subtopic pairs; "
        "暖啟動 prior=%d, 領域 ARI=%.3f, 搬家=%.1f%%",
        len(domain_of), len(dom_sizes), len(pair_sizes),
        rep.n_prior, rep.domain_ari_vs_prior, rep.domain_moved_fraction * 100,
    )
    return rep


def format_report(rep: ShadowReport, coarse_res: float | None = None,
                  fine_res: float | None = None) -> str:
    coarse_res = rep.coarse_res if coarse_res is None else coarse_res
    fine_res = rep.fine_res if fine_res is None else fine_res
    lines = [
        "=" * 64,
        "Leiden Shadow Rebuild 報告 —— 唯讀（未寫入）",
        f"resolution: 領域={coarse_res} / 子題={fine_res}   標籤權重={rep.tag_weight}",
        "=" * 64,
        f"圖節點(有邊的note): {rep.n_graph_nodes}   邊數: {rep.n_edges}",
        (f"暖啟動: 上一版 {rep.n_prior} 則   領域 ARI={rep.domain_ari_vs_prior:.3f}"
         f"   搬家 {rep.domain_moved_fraction * 100:.1f}%") if rep.n_prior else "冷啟動（沒有上一版歸屬）",
        "-" * 64,
        f"Leiden 領域數:   {rep.n_domains}   (現有質心群: {rep.n_current_clusters})",
        f"Leiden 子題數:   {rep.n_subtopics}",
        f"領域 modularity: {rep.domain_modularity:.4f}",
        f"巢狀純度:        {rep.nested_purity:.4f}",
        f"最大領域:        {rep.largest_domain} 則   中位: {rep.median_domain:.0f} 則",
        "-" * 64,
        f"小領域(<{MIN_DOMAIN_SIZE}則): {rep.n_small_domains} 個 → "
        f"折進大領域的 note {rep.n_small_domain_notes_refolded}",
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
