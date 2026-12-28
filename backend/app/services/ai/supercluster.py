"""Supercluster rebuild — aggregate TopicClusters into 領域 (domain) layer.

演算法：two-pass greedy assignment + cosine threshold。
Pass 1: 對每個 cluster:
  - 找與之相似度超過 supercluster_similarity_threshold 的既有 supercluster
  - 若存在 → 指派 cluster.supercluster_id；用 EMA(alpha=0.05) 更新 centroid
  - 否則 → 暫存到 orphan list（不立即建 sc）
Pass 2: 對 orphan list 兩兩配對，達到 MIN_CLUSTERS_PER_SC 才建立新 supercluster。
        剩餘單一 orphan → supercluster_id 保持 NULL，下次累積足夠再合成。

最後重算每個 supercluster 的 cluster_count 與 concept_score。
"""
import asyncio
import logging
import math
from datetime import datetime

logger = logging.getLogger(__name__)

# 領域必須至少由這麼多個叢集組成才會被建立。少於此數的孤兒 cluster
# 會留在 supercluster_id = NULL 等待累積。
MIN_CLUSTERS_PER_SC = 2
MAX_CLUSTERS_PER_SC = 30  # Pass 2 單一 group 上限，防止單一種子吸光


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _mean_centroid(vectors: list[list[float]]) -> list[float]:
    if not vectors:
        return []
    n = len(vectors)
    dim = len(vectors[0])
    return [sum(v[i] for v in vectors) / n for i in range(dim)]

# 進度共享字典（由 API endpoint 輪詢）
_rebuild_status: dict = {"running": False, "total": 0, "done": 0, "created": 0, "error": ""}


def get_rebuild_status() -> dict:
    return dict(_rebuild_status)


async def rebuild_all_superclusters() -> None:
    """Full rebuild. Truncates superclusters, re-assigns all TopicClusters,
    then kicks off AI naming for unnamed superclusters."""
    if _rebuild_status["running"]:
        logger.warning("Supercluster rebuild already running — skip")
        return

    _rebuild_status.update(running=True, total=0, done=0, created=0, error="")
    logger.info("rebuild_all_superclusters: ENTER")

    try:
        from app.services.ai.embedding_switch import engine_gate
        async with engine_gate.shared():      # 讀中心 → 算 → 寫回之間，語意引擎不能換
            await _rebuild_impl()
        logger.info(
            "rebuild_all_superclusters: DONE created=%d total=%d done=%d",
            _rebuild_status["created"], _rebuild_status["total"], _rebuild_status["done"],
        )
    except Exception as exc:
        logger.exception("rebuild_all_superclusters: FAILED %s", exc)
        _rebuild_status["error"] = str(exc)
    finally:
        _rebuild_status["running"] = False


def _ema(existing: list[float], incoming: list[float], alpha: float) -> list[float]:
    """Exponential moving average for centroid update."""
    return [(1.0 - alpha) * a + alpha * b for a, b in zip(existing, incoming)]


async def _rebuild_impl() -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster
    from app.models.supercluster import SuperCluster
    from app.services.vector_search import find_similar_superclusters
    from app.config import settings as _settings
    from sqlalchemy import select, delete, update

    threshold = _settings.supercluster_similarity_threshold
    alpha = 0.05  # 領域 centroid 更新比叢集更慢，讓領域中心較穩定

    # Step 1: reset — delete all existing superclusters & null out FKs
    async with AsyncSessionLocal() as db:
        await db.execute(update(TopicCluster).values(supercluster_id=None))
        await db.execute(delete(SuperCluster))
        await db.commit()

    # Step 2: load 100% 已命名 clusters ordered by concept_score desc
    # 規則：必須同時 (a) 已命名 (name IS NOT NULL)
    #              (b) 概念分數達到草稿門檻 (concept_score >= article_threshold)
    # 未命名 / 分數不足 → 不夠成熟，不得進領域
    from app.config import settings as _settings
    _score_floor = float(_settings.article_threshold)
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(TopicCluster.id, TopicCluster.centroid, TopicCluster.concept_score)
            .where(TopicCluster.centroid.isnot(None))
            .where(TopicCluster.name.isnot(None))
            .where(TopicCluster.concept_score >= _score_floor)
            .order_by(TopicCluster.concept_score.desc(), TopicCluster.last_updated.desc())
        )
        rows = result.fetchall()

    _rebuild_status["total"] = len(rows)
    if not rows:
        logger.info("Supercluster rebuild: no clusters with centroid")
        return

    # Step 3a (Pass 1): greedy assignment to existing superclusters; collect orphans
    created = 0
    orphans: list[tuple[str, list[float], float]] = []  # (cluster_id, centroid, concept_score)
    async with AsyncSessionLocal() as db:
        sc_centroids: dict[str, list[float]] = {}

        for i, row in enumerate(rows):
            cluster_id = row.id
            centroid = list(row.centroid) if row.centroid is not None else None
            if centroid is None:
                _rebuild_status["done"] += 1
                continue

            candidates = await find_similar_superclusters(db, centroid, threshold=threshold)

            if candidates:
                best = candidates[0]
                sc_id = best["id"]
                await db.execute(
                    update(TopicCluster)
                    .where(TopicCluster.id == cluster_id)
                    .values(supercluster_id=sc_id)
                )
                existing_centroid = sc_centroids.get(sc_id)
                if existing_centroid is None:
                    sc_row = (
                        await db.execute(
                            select(SuperCluster.centroid).where(SuperCluster.id == sc_id)
                        )
                    ).first()
                    existing_centroid = list(sc_row.centroid) if sc_row and sc_row.centroid is not None else centroid
                new_centroid = _ema(existing_centroid, centroid, alpha)
                sc_centroids[sc_id] = new_centroid
                await db.execute(
                    update(SuperCluster)
                    .where(SuperCluster.id == sc_id)
                    .values(centroid=new_centroid)
                )
            else:
                # 不立即建 sc — 留到 pass 2 看能否與其他孤兒配對
                orphans.append((cluster_id, centroid, float(row.concept_score or 0.0)))

            _rebuild_status["done"] += 1
            _rebuild_status["created"] = created

            if (i + 1) % 100 == 0:
                await db.commit()
                await asyncio.sleep(0)

        await db.commit()

    # Step 3b (Pass 2): pair orphans into new superclusters
    # 規則：≥ MIN_CLUSTERS_PER_SC 才建立；單一 group ≤ MAX_CLUSTERS_PER_SC
    # 取「最像」的前 MAX-1 個進 group，剩下回 remaining 等下一輪當種子
    if orphans:
        groups: list[list[tuple[str, list[float], float]]] = []
        remaining = list(orphans)
        while remaining:
            seed = remaining.pop(0)
            seed_centroid = seed[1]
            scored = [(o, _cosine(seed_centroid, o[1])) for o in remaining]
            above = [(o, sim) for o, sim in scored if sim >= threshold]
            above.sort(key=lambda x: x[1], reverse=True)
            chosen = [o for o, _ in above[: MAX_CLUSTERS_PER_SC - 1]]
            chosen_ids = {o[0] for o in chosen}
            new_remaining = [o for o in remaining if o[0] not in chosen_ids]
            group = [seed] + chosen
            remaining = new_remaining
            if len(group) >= MIN_CLUSTERS_PER_SC:
                groups.append(group)
            # else: seed 單獨無配對 → cluster 保留 supercluster_id = NULL

        async with AsyncSessionLocal() as db:
            for group in groups:
                centroid = _mean_centroid([g[1] for g in group])
                concept_sum = sum(g[2] for g in group)
                new_sc = SuperCluster(
                    centroid=centroid,
                    cluster_count=len(group),
                    concept_score=concept_sum,
                    last_rebuilt_at=datetime.utcnow().isoformat(),
                )
                db.add(new_sc)
                await db.flush()
                for cid, _c, _s in group:
                    await db.execute(
                        update(TopicCluster)
                        .where(TopicCluster.id == cid)
                        .values(supercluster_id=new_sc.id)
                    )
                created += 1
            await db.commit()
            _rebuild_status["created"] = created

        unpaired = len(orphans) - sum(len(g) for g in groups)
        logger.info(
            "Pass 2: %d orphans → %d new superclusters (%d clusters paired, %d left as orphan)",
            len(orphans), len(groups), sum(len(g) for g in groups), unpaired,
        )

    # Step 4: 統計每個 supercluster 的 cluster_count 和 concept_score
    await _recompute_stats()

    # Step 5: 觸發所有未命名 supercluster 的 AI 命名（fire-and-forget）
    # 注意：若仍有大量未命名 cluster，SC 命名會走 note-title fallback（見 supercluster_name.py）
    async with AsyncSessionLocal() as db:
        from sqlalchemy import func
        unnamed_cluster_count = (
            await db.execute(
                select(func.count())
                .select_from(TopicCluster)
                .where(TopicCluster.name.is_(None))
            )
        ).scalar_one()
    if unnamed_cluster_count > 0:
        logger.info(
            "Rebuild done — %d unnamed clusters remain. SC naming will fall back to note titles where needed.",
            unnamed_cluster_count,
        )
    await _name_all_unnamed()

    logger.info(
        "Supercluster rebuild complete: %d clusters → %d superclusters",
        _rebuild_status["done"],
        created,
    )


async def _recompute_stats() -> None:
    """重算 supercluster.cluster_count 和 concept_score（聚合子叢集）。"""
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster
    from app.models.supercluster import SuperCluster
    from sqlalchemy import select, func, update

    async with AsyncSessionLocal() as db:
        # 聚合 cluster_count + sum(concept_score) group by supercluster_id
        result = await db.execute(
            select(
                TopicCluster.supercluster_id,
                func.count().label("cnt"),
                func.coalesce(func.sum(TopicCluster.concept_score), 0.0).label("score_sum"),
            )
            .where(TopicCluster.supercluster_id.isnot(None))
            .group_by(TopicCluster.supercluster_id)
        )
        rows = result.fetchall()
        now = datetime.utcnow().isoformat()
        for r in rows:
            await db.execute(
                update(SuperCluster)
                .where(SuperCluster.id == r.supercluster_id)
                .values(
                    cluster_count=int(r.cnt),
                    concept_score=float(r.score_sum),
                    last_rebuilt_at=now,
                )
            )
        await db.commit()


async def _name_all_unnamed() -> None:
    """Queue AI naming for all superclusters without a name."""
    from app.db.session import AsyncSessionLocal
    from app.models.supercluster import SuperCluster
    from app.workers.tasks.supercluster_name import name_supercluster
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(SuperCluster.id).where(SuperCluster.name.is_(None))
        )
        unnamed_ids = [str(r[0]) for r in result.fetchall()]

    for sid in unnamed_ids:
        asyncio.create_task(name_supercluster(sid))


# ─── v2: Incremental assignment ──────────────────────────────────────────────

# 首次 bootstrap 門檻：未指派叢集數達此值且 superclusters 為空時自動觸發 full rebuild
_BOOTSTRAP_THRESHOLD = 20


async def assign_to_supercluster(cluster_id: str) -> bool:
    """拿閘門再做：讀中心到寫回之間換引擎，會把舊維度寫進新庫。"""
    from app.services.ai.embedding_switch import engine_gate
    async with engine_gate.shared(brief=True):
        return await _assign_to_supercluster(cluster_id)


async def _assign_to_supercluster(cluster_id: str) -> bool:
    """Incrementally assign ONE cluster to the best-matching supercluster.

    - If already assigned → skip (return False).
    - If no superclusters exist → skip (caller should trigger full rebuild via
      auto_assign_unassigned which checks bootstrap threshold).
    - If found match → assign + EMA update centroid + update cluster_count/concept_score.
    - If no match found → create new supercluster.

    Returns True if an assignment or creation happened.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster
    from app.models.supercluster import SuperCluster
    from app.services.vector_search import find_similar_superclusters
    from app.config import settings as _settings
    from sqlalchemy import select, func, update

    alpha = 0.05

    async with AsyncSessionLocal() as db:
        # 1. Load cluster; skip if already assigned, no centroid, 未命名 或 分數不足
        # 規則（與 _rebuild_impl 對齊）：必須同時 (a) name IS NOT NULL
        #                                       (b) concept_score >= article_threshold
        row = (
            await db.execute(
                select(TopicCluster.id, TopicCluster.centroid, TopicCluster.concept_score,
                       TopicCluster.supercluster_id, TopicCluster.name)
                .where(TopicCluster.id == cluster_id)
            )
        ).first()
        if not row or row.centroid is None or row.supercluster_id is not None or row.name is None:
            return False
        if float(row.concept_score or 0.0) < float(_settings.article_threshold):
            return False

        centroid = list(row.centroid)

        # 2. Check if any superclusters exist at all
        sc_count = (
            await db.execute(select(func.count()).select_from(SuperCluster))
        ).scalar_one()
        if sc_count == 0:
            return False

        # 3. Find best match
        threshold = _settings.supercluster_similarity_threshold
        candidates = await find_similar_superclusters(db, centroid, threshold=threshold)

        if candidates:
            sc_id = candidates[0]["id"]
            # Assign cluster → supercluster
            await db.execute(
                update(TopicCluster)
                .where(TopicCluster.id == cluster_id)
                .values(supercluster_id=sc_id)
            )
            # EMA centroid update
            sc_row = (
                await db.execute(
                    select(SuperCluster.centroid, SuperCluster.cluster_count,
                           SuperCluster.concept_score)
                    .where(SuperCluster.id == sc_id)
                )
            ).first()
            if sc_row and sc_row.centroid is not None:
                new_centroid = _ema(list(sc_row.centroid), centroid, alpha)
                await db.execute(
                    update(SuperCluster)
                    .where(SuperCluster.id == sc_id)
                    .values(
                        centroid=new_centroid,
                        cluster_count=int(sc_row.cluster_count or 0) + 1,
                        concept_score=float(sc_row.concept_score or 0.0) + float(row.concept_score or 0.0),
                    )
                )
            await db.commit()
            logger.debug("Incremental: cluster %s → supercluster %s", cluster_id[:8], sc_id[:8])
            return True
        else:
            # No match — leave cluster as orphan (supercluster_id = NULL).
            # 等下次 full rebuild 或 auto_assign 累積足夠相似孤兒（≥ MIN_CLUSTERS_PER_SC）
            # 才會被合成新 supercluster。避免產生 1-cluster 「未命名領域」。
            logger.debug(
                "Incremental: no match for cluster %s — kept as orphan", cluster_id[:8]
            )
            return False


async def auto_assign_unassigned(limit: int = 200) -> dict:
    """Batch-assign clusters with supercluster_id=NULL.

    Bootstrap logic:
    - If superclusters table is empty AND unassigned clusters >= _BOOTSTRAP_THRESHOLD
      → trigger a full rebuild (sets the initial domain map).
    - Otherwise → incrementally assign each unassigned cluster.

    Returns {"assigned": N, "created": M, "skipped": P, "rebuilt": bool}
    """
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster
    from app.models.supercluster import SuperCluster
    from app.config import settings as _settings
    from sqlalchemy import select, func

    _score_floor = float(_settings.article_threshold)

    async with AsyncSessionLocal() as db:
        sc_count = (
            await db.execute(select(func.count()).select_from(SuperCluster))
        ).scalar_one()
        unassigned_count = (
            await db.execute(
                select(func.count())
                .select_from(TopicCluster)
                .where(TopicCluster.supercluster_id.is_(None))
                .where(TopicCluster.centroid.isnot(None))
                .where(TopicCluster.name.isnot(None))
                .where(TopicCluster.concept_score >= _score_floor)
            )
        ).scalar_one()

    # Bootstrap: first time ever, kick off a full rebuild
    if sc_count == 0 and unassigned_count >= _BOOTSTRAP_THRESHOLD:
        if not _rebuild_status["running"]:
            logger.info(
                "auto_assign_unassigned: bootstrap — %d unassigned clusters, triggering full rebuild",
                unassigned_count,
            )
            asyncio.create_task(rebuild_all_superclusters(), name="sc-bootstrap-rebuild")
            return {"assigned": 0, "created": 0, "skipped": 0, "rebuilt": True}
        return {"assigned": 0, "created": 0, "skipped": 0, "rebuilt": False}

    if unassigned_count == 0:
        return {"assigned": 0, "created": 0, "skipped": 0, "rebuilt": False}

    # Incremental pass
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(TopicCluster.id)
                .where(TopicCluster.supercluster_id.is_(None))
                .where(TopicCluster.centroid.isnot(None))
                .where(TopicCluster.name.isnot(None))
                .where(TopicCluster.concept_score >= _score_floor)
                .order_by(TopicCluster.concept_score.desc())
                .limit(limit)
            )
        ).scalars().all()

    assigned = created_before = 0
    sc_before = 0
    async with AsyncSessionLocal() as db2:
        sc_before = (
            await db2.execute(select(func.count()).select_from(SuperCluster))
        ).scalar_one()

    for cid in rows:
        ok = await assign_to_supercluster(str(cid))
        if ok:
            assigned += 1

    async with AsyncSessionLocal() as db3:
        sc_after = (
            await db3.execute(select(func.count()).select_from(SuperCluster))
        ).scalar_one()

    created = max(0, sc_after - sc_before)
    skipped = len(rows) - assigned
    if assigned > 0:
        logger.info(
            "auto_assign_unassigned: assigned=%d created=%d skipped=%d",
            assigned, created, skipped,
        )
    return {"assigned": assigned, "created": created, "skipped": skipped, "rebuilt": False}
