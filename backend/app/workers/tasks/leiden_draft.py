"""
Plan B 階段 3c：從 Leiden 子題生成草稿（Option C 平行路徑）。

與舊的 per-cluster 草稿觸發完全並存：
  - 舊路徑：TopicCluster.concept_score >= article_threshold → _generate_from_cluster
  - 新路徑（本檔）：Leiden (領域, 子題) 配對筆記數 >= 門檻 → 從 leiden_assignments 抓筆記生草稿

定址一律用 (domain_idx, subtopic_idx) 複合鍵：領域與子題是兩次獨立的 Leiden 分割，
同一個 subtopic_idx 會橫跨多個領域（distinct subtopic 84 個 vs 配對 170 個），
只用 subtopic_idx 會把不同領域的筆記混進同一篇草稿。

Leiden 草稿用 Draft.cluster_id = NULL + cluster_ids = ["leiden-{domain}-sub-{sub}"] 標記，
跟舊草稿區隔、可去重。article 生成後接力 gap / contradiction / 跨領域 insight，
與舊路徑 generate_draft.py 的鏈式生成對齊；差別是這裡同步 await（standalone 腳本
的 event loop 會在 main 結束時關閉，fire-and-forget 的 create_task 會被砍掉）。

預設 dry_run：只回報「會生哪些配對」，不呼叫 LLM、不寫 Draft。
"""
import asyncio
import logging

from sqlalchemy import text, select
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

LEIDEN_MARKER_PREFIX = "leiden-"
LEGACY_SUB_MARKER = "leiden-sub-"  # 舊格式：只帶 subtopic（定址碰撞修復前的產物）
DEFAULT_MIN_NOTES = 8   # 配對至少幾則筆記才值得生草稿
MIN_PEER_NOTES = 3      # 跨領域 insight 的 peer 配對至少要有幾則筆記


def _marker(domain_idx: int, subtopic_idx: int) -> str:
    return f"leiden-{domain_idx}-sub-{subtopic_idx}"


# Claude 訂閱用量耗盡時 CLI 回的錯誤字樣（實例：2026-07-08 "You're out of extra usage ·
# resets Jul 11, 2pm"，當時每 3 秒失敗一輪、前台卻顯示一切正常）。撞到代表本輪剩下
# 每一篇都會同樣失敗：立刻收手並回報 usage_limited，讓 worker 冷卻、前台看得到原因。
_USAGE_LIMIT_MARKERS = (
    "out of extra usage", "usage limit reached", "hit your usage limit", "rate limit",
    "用量已達上限",
)


def _is_usage_limit_error(exc: BaseException) -> bool:
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    if isinstance(exc, ClaudeUsageLimitError):
        return True
    msg = str(exc).lower()
    return any(m in msg for m in _USAGE_LIMIT_MARKERS)


async def _markers_with_type(db, draft_type: str) -> set[str]:
    """已生過指定 draft_type 的 Leiden marker 集合（marker 出現在 cluster_ids 任一位置）。"""
    from app.models.draft import Draft
    rows = (await db.execute(
        select(Draft.cluster_ids)
        .where(Draft.cluster_id.is_(None))
        .where(Draft.cluster_ids.isnot(None))
        .where(Draft.draft_type == draft_type)
    )).scalars().all()
    out: set[str] = set()
    for ids in rows:
        if isinstance(ids, list):
            for x in ids:
                if isinstance(x, str) and x.startswith(LEIDEN_MARKER_PREFIX):
                    out.add(x)
    return out


async def _done_markers(db) -> set[str]:
    """已生過 Leiden article 草稿的 marker 集合（去重用）。

    只看 article：insight 草稿的 cluster_ids 會帶 peer 配對的 marker，
    不能因為當過 peer 就被當成已生成。"""
    return await _markers_with_type(db, "article")


def _is_done(domain_idx: int, subtopic_idx: int, done: set[str]) -> bool:
    # 舊格式 marker 沒帶領域，視為該 subtopic 全領域已生過（保留的舊樣本不重生）
    return (_marker(domain_idx, subtopic_idx) in done
            or f"{LEGACY_SUB_MARKER}{subtopic_idx}" in done)


async def _fetch_pair_notes(db, domain_idx: int, subtopic_idx: int):
    from app.models.note import Note
    rows = (await db.execute(text(
        "SELECT note_id FROM leiden_assignments "
        "WHERE domain_idx = :d AND subtopic_idx = :s"
    ), {"d": domain_idx, "s": subtopic_idx})).scalars().all()
    if not rows:
        return []
    notes = (await db.execute(
        select(Note).where(Note.id.in_(list(rows)))
    )).scalars().all()
    return notes


async def _community_name(db, level: str, idx: int,
                          domain_idx: int | None = None) -> str | None:
    """查社群名。子題名跟著 (domain, subtopic) 配對走（每列一配對）；
    找不到配對列時 fallback 舊全域列（domain_idx IS NULL，轉換前的殘留）。"""
    if level == "subtopic" and domain_idx is not None:
        return (await db.execute(text(
            "SELECT name FROM leiden_communities "
            "WHERE level = 'subtopic' AND idx = :idx "
            "  AND (domain_idx = :d OR domain_idx IS NULL) "
            "ORDER BY (domain_idx IS NULL) LIMIT 1"
        ), {"idx": idx, "d": domain_idx})).scalar()
    return (await db.execute(text(
        "SELECT name FROM leiden_communities WHERE level = :lv AND idx = :idx"
    ), {"lv": level, "idx": idx})).scalar()


def _note_dict(n) -> dict:
    return {"id": str(n.id), "title": n.title or "", "summary": n.summary,
            "processed_text": n.processed_text, "raw_content": n.raw_content}


async def _save_draft(*, title: str, content: str, draft_type: str,
                      cluster_ids: list[str]) -> str:
    """建 Draft + ai_generated 版本，回傳 draft id。"""
    from app.models.draft import Draft
    from app.models.draft_version import DraftVersion
    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=None,
            title=title,
            content=content,
            draft_type=draft_type,
            status="generated",
            cluster_ids=cluster_ids,
        )
        db.add(draft)
        await db.flush()
        db.add(DraftVersion(draft_id=draft.id, title=draft.title,
                            content=draft.content, version_type="ai_generated"))
        await db.commit()
        return str(draft.id)


# 正在生成中的 article marker（防競態重複生成）。同一後端行程內，多輪同時搶到同一
# (領域,子題) 時，只有第一個能認領、其餘跳過。認領到整篇生成結束（含 LLM 呼叫）才釋放。
# 2026-07-07：反覆觸發 + concurrency>1 讓同一子題被生成 4-5 次的競態，就是這裡沒認領。
_INFLIGHT_ARTICLE_MARKERS: set[str] = set()


async def generate_draft_for_leiden_subtopic(domain_idx: int, subtopic_idx: int,
                                             dry_run: bool = True,
                                             chain: bool = True) -> dict:
    """從單一 Leiden (領域, 子題) 配對生草稿。dry_run=True 只回報，不呼叫 LLM、不寫 DB。

    chain=True 時 article 成功後接力 gap / contradiction / 跨領域 insight。"""
    from app.services.ai.draft_generator import MAX_NOTES_IN_PROMPT, generate_draft as ai_generate
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    async with AsyncSessionLocal() as db:
        notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        # 名稱（給回報用）：子題名，領域名補脈絡
        sub_name = await _community_name(db, "subtopic", subtopic_idx, domain_idx)
        dom_name = await _community_name(db, "domain", domain_idx)

    notes_data = [_note_dict(n) for n in notes]
    base = {"domain": domain_idx, "subtopic": subtopic_idx,
            "domain_name": dom_name, "name": sub_name, "notes": len(notes_data)}
    if dry_run:
        return {**base, "generated": False}

    marker = _marker(domain_idx, subtopic_idx)

    # ── 認領（同步 check-and-add，中間無 await → asyncio 下為原子操作）──
    if marker in _INFLIGHT_ARTICLE_MARKERS:
        logger.info("Leiden (%s,%s) 正在生成中，跳過以防重複", domain_idx, subtopic_idx)
        return {**base, "generated": False, "skipped": "inflight"}
    _INFLIGHT_ARTICLE_MARKERS.add(marker)
    try:
        # 已生過就跳過（處理前一輪已 commit 的情況；認領只擋同時、這條擋先後）
        async with AsyncSessionLocal() as db:
            done = await _done_markers(db)
        if _is_done(domain_idx, subtopic_idx, done):
            logger.info("Leiden (%s,%s) 已生過 article，跳過以防重複", domain_idx, subtopic_idx)
            return {**base, "generated": False, "skipped": "done"}

        notes_for_ai = notes_data[: min(len(notes_data), MAX_NOTES_IN_PROMPT)]
        threshold = _settings.draft_small_cluster_threshold
        draft_model = (_settings.draft_small_cluster_model
                       if threshold > 0 and len(notes_for_ai) < threshold
                       else _settings.draft_model)

        # 登記「正在生成」主題名，讓筆記頁狀態列即時攤出現在跑的是哪一篇（標題要 LLM 回來才有，
        # 這裡先用子題名／領域名當顯示名）。marker 在 finally 一併釋放。
        from app.workers.queue_manager import mark_topic_generating
        gen_label = sub_name or dom_name or f"主題 {domain_idx}-{subtopic_idx}"
        mark_topic_generating(marker, gen_label)

        stats: dict = {}
        generated = await ai_generate(notes_for_ai, token_stats=stats, model=draft_model)
        if stats:
            token_tracker.record("draft", stats)
        if not generated:
            logger.warning("Leiden 配對 (%s,%s) 生成回傳 None", domain_idx, subtopic_idx)
            return {**base, "generated": False}

        source_section = _build_source(notes_for_ai)
        await _save_draft(
            title=generated["title"],
            content=generated["content"] + "\n\n" + source_section,
            draft_type="article",
            cluster_ids=[marker],
        )
        logger.info("Leiden 配對 (%s,%s) 草稿生成: %s", domain_idx, subtopic_idx, generated["title"])

        if chain:
            await _chain_analyses(domain_idx, subtopic_idx, marker, notes_for_ai,
                                  sub_name or dom_name, draft_model)

        return {**base, "generated": True, "title": generated["title"]}
    finally:
        _INFLIGHT_ARTICLE_MARKERS.discard(marker)
        from app.workers.queue_manager import clear_topic_generating
        clear_topic_generating(marker)


async def _chain_analyses(domain_idx: int, subtopic_idx: int, marker: str,
                          notes_for_ai: list[dict], seed_name: str | None,
                          draft_model: str) -> None:
    """article 完成後的接力棒：gap / contradiction / 跨領域 insight。

    對齊舊路徑 _generate_from_cluster 的自動鏈式生成；任一棒失敗只記 log 不中斷。"""
    from app.services.ai.draft_generator import (
        generate_gap_analysis as ai_generate_gap,
        generate_contradiction_analysis as ai_generate_contradiction,
    )
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    # 缺漏/矛盾比文章需要更多筆記才有料，否則只是硬湊；跨領域 insight 不受此限（另有 peer 條件）。
    enough_for_analysis = len(notes_for_ai) >= _settings.analysis_min_notes
    if not enough_for_analysis:
        logger.info("Leiden (%s,%s) 筆記 %d < 分析門檻 %d，跳過缺漏/矛盾",
                    domain_idx, subtopic_idx, len(notes_for_ai), _settings.analysis_min_notes)

    for draft_type, fn in (("gap", ai_generate_gap),
                           ("contradiction", ai_generate_contradiction)):
        if not enough_for_analysis:
            continue
        try:
            stats: dict = {}
            generated = await fn(notes_for_ai, token_stats=stats, model=draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if not generated:
                logger.warning("Leiden %s (%s,%s) 生成回傳 None", draft_type, domain_idx, subtopic_idx)
                continue
            await _save_draft(
                title=generated["title"],
                content=generated["content"] + "\n\n" + _build_source(notes_for_ai),
                draft_type=draft_type,
                cluster_ids=[marker],
            )
            logger.info("Leiden %s (%s,%s): %s", draft_type, domain_idx, subtopic_idx, generated["title"])
        except Exception as exc:
            logger.error("Leiden %s (%s,%s) failed: %s", draft_type, domain_idx, subtopic_idx, exc)

    try:
        await _generate_cross_domain_insight_for_pair(domain_idx, subtopic_idx, marker, seed_name)
    except Exception as exc:
        logger.error("Leiden cross_domain_insight (%s,%s) failed: %s", domain_idx, subtopic_idx, exc)


async def _find_peer_pairs(db, domain_idx: int, subtopic_idx: int,
                           dist_min: float, dist_max: float, k: int) -> list[dict]:
    """用「配對筆記 embedding 平均」當質心，找不同領域、距離落在帶內的 peer 配對。"""
    rows = (await db.execute(text("""
        WITH cent AS (
            SELECT la.domain_idx AS d, la.subtopic_idx AS s,
                   AVG(n.embedding) AS c, COUNT(*) AS cnt
            FROM leiden_assignments la
            JOIN notes n ON n.id = la.note_id
            WHERE n.embedding IS NOT NULL
            GROUP BY la.domain_idx, la.subtopic_idx
        )
        SELECT p.d, p.s, p.cnt, (p.c <=> seed.c) AS dist
        FROM cent p, cent seed
        WHERE seed.d = :d AND seed.s = :s
          AND p.d != :d
          AND p.cnt >= :min_notes
          AND (p.c <=> seed.c) BETWEEN :dmin AND :dmax
        ORDER BY dist
        LIMIT :k
    """), {"d": domain_idx, "s": subtopic_idx, "min_notes": MIN_PEER_NOTES,
           "dmin": dist_min, "dmax": dist_max, "k": k})).all()
    return [{"domain": int(d), "subtopic": int(s), "notes": int(cnt), "distance": float(dist)}
            for d, s, cnt, dist in rows]


async def _generate_cross_domain_insight_for_pair(domain_idx: int, subtopic_idx: int,
                                                  marker: str, seed_name: str | None) -> None:
    """Leiden 版跨領域抽象連結：seed 配對 + K 個「不同領域」的 peer 配對。

    對齊舊路徑 generate_cross_domain_insight（那邊以 SuperCluster 界定跨領域，
    這邊以 Leiden domain_idx 界定）。找不到 peer 時放寬距離上限一次，再沒有就 skip。"""
    from app.services.ai.draft_generator import generate_cross_domain_insight as ai_generate_cdi
    from app.services.token_tracker import token_tracker
    from app.workers.tasks.generate_draft import _build_cross_domain_source_section
    from app.services.notifications import notification_manager
    from app.config import settings as _settings

    async with AsyncSessionLocal() as db:
        peers = await _find_peer_pairs(
            db, domain_idx, subtopic_idx,
            _settings.cross_domain_distance_min,
            _settings.cross_domain_distance_max,
            _settings.cross_domain_peer_k,
        )
        if not peers:
            logger.info("Leiden cdi (%s,%s): 帶內無 peer，放寬 max→0.60", domain_idx, subtopic_idx)
            peers = await _find_peer_pairs(
                db, domain_idx, subtopic_idx,
                _settings.cross_domain_distance_min,
                max(_settings.cross_domain_distance_max, 0.60),
                max(2, _settings.cross_domain_peer_k - 1),
            )
        if not peers:
            logger.info("Leiden cdi (%s,%s): no_cross_domain_peer, skip", domain_idx, subtopic_idx)
            return

        seed_notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        if len(seed_notes) < 2:
            return
        seed_cap = _settings.cross_domain_seed_notes_cap
        peer_cap = _settings.cross_domain_peer_notes_cap

        domains: list[dict] = [{
            "code": "A",
            "name": seed_name or "(未命名)",
            "notes": [_note_dict(n) for n in seed_notes[:seed_cap]],
        }]
        markers: list[str] = [marker]
        code_ord = ord("B")
        for peer in peers:
            peer_notes = await _fetch_pair_notes(db, peer["domain"], peer["subtopic"])
            if not peer_notes:
                continue
            peer_name = (await _community_name(db, "subtopic", peer["subtopic"], peer["domain"])
                         or await _community_name(db, "domain", peer["domain"]))
            domains.append({
                "code": chr(code_ord),
                "name": peer_name or "(未命名)",
                "notes": [_note_dict(n) for n in peer_notes[:peer_cap]],
            })
            markers.append(_marker(peer["domain"], peer["subtopic"]))
            code_ord += 1

    if len(domains) < 2:
        logger.info("Leiden cdi (%s,%s): peers 無筆記, skip", domain_idx, subtopic_idx)
        return

    logger.info(
        "Leiden cdi: seed=(%s,%s) peers=%s distances=%s",
        domain_idx, subtopic_idx,
        [(p["domain"], p["subtopic"]) for p in peers],
        [f"{p['distance']:.2f}" for p in peers],
    )

    token_stats: dict = {}
    generated = await ai_generate_cdi(domains, token_stats=token_stats,
                                      model=_settings.draft_model)
    if token_stats:
        token_tracker.record("draft", token_stats)
    if not generated:
        logger.warning("Leiden cdi (%s,%s): AI returned None", domain_idx, subtopic_idx)
        return

    source_section = _build_cross_domain_source_section(generated["flat_notes"])
    draft_id = await _save_draft(
        title=generated["title"],
        content=generated["content"] + "\n\n" + source_section,
        draft_type="insight",
        cluster_ids=markers,
    )
    logger.info("Leiden cross-domain insight created: %s (seed=(%s,%s) + %d peers)",
                generated["title"], domain_idx, subtopic_idx, len(markers) - 1)
    await notification_manager.broadcast({
        "type": "insight_analysis_ready",
        "draft_id": draft_id,
        "draft_type": "insight",
        "title": generated["title"],
        "note_count": len(generated["flat_notes"]),
        "cross_domain": True,
        "cluster_ids": markers,
    })


def _build_source(notes_for_ai: list[dict]) -> str:
    from app.workers.tasks.generate_draft import _build_source_section
    return _build_source_section(notes_for_ai)


async def scan_and_trigger(min_notes: int = DEFAULT_MIN_NOTES, dry_run: bool = True,
                           limit: int | None = None, chain: bool = True,
                           concurrency: int = 1) -> dict:
    """掃描所有 Leiden (領域, 子題) 配對，對「筆記數 >= min_notes 且尚未生過」者生草稿。
    limit 非 None 時只取前 N 個（依筆記數 desc），用來先小批測試品質。
    concurrency > 1 時多篇並發生成（有界，避免搶爆 claude.exe）——舊模式又快又多靠的就是並發。"""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT domain_idx, subtopic_idx, COUNT(*) AS c FROM leiden_assignments "
            "GROUP BY domain_idx, subtopic_idx HAVING COUNT(*) >= :m ORDER BY c DESC"
        ), {"m": min_notes})).all()
        done = await _done_markers(db)

    candidates = [(int(d), int(s)) for d, s, _c in rows if not _is_done(int(d), int(s), done)]
    if limit is not None:
        candidates = candidates[:limit]

    if dry_run:
        results = [await generate_draft_for_leiden_subtopic(d, s, dry_run=True, chain=chain)
                   for d, s in candidates]
    else:
        sem = asyncio.Semaphore(max(1, concurrency))

        async def _one(d: int, s: int):
            async with sem:
                try:
                    return await generate_draft_for_leiden_subtopic(d, s, dry_run=False, chain=chain)
                except Exception as exc:  # 單篇失敗不拖垮整批；error 帶回去讓心跳/前台看得到原因
                    logger.error("Leiden 配對 (%s,%s) 生成失敗：%s", d, s, exc)
                    return {"domain": d, "subtopic": s, "generated": False, "error": str(exc)}

        results = await asyncio.gather(*[_one(d, s) for d, s in candidates])

    return {
        "eligible_pairs": len(rows),
        "already_done": len(done),
        "to_generate": len(candidates),
        "dry_run": dry_run,
        "results": results,
    }


async def scan_status(min_notes: int = DEFAULT_MIN_NOTES) -> dict:
    """唯讀狀態：成熟配對數 / 已生成 / 待生成。

    只跑計數查詢，不呼叫 LLM、不寫 DB、也不逐配對抓筆記（比 scan_and_trigger(dry_run=True)
    輕很多），給筆記頁狀態列高頻輪詢用。"""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT domain_idx, subtopic_idx FROM leiden_assignments "
            "GROUP BY domain_idx, subtopic_idx HAVING COUNT(*) >= :m"
        ), {"m": min_notes})).all()
        done = await _done_markers(db)
    pending = sum(1 for d, s, *_ in rows if not _is_done(int(d), int(s), done))
    return {
        "eligible_pairs": len(rows),
        "already_done": len(done),
        "pending": pending,
    }


async def backfill_analyses_for_pair(domain_idx: int, subtopic_idx: int, missing: set[str]) -> dict:
    """為『已有文章但缺分析』的配對補生缺的 gap / contradiction / 跨領域 insight。

    idempotent：只生 missing 集合裡的類型；上輪失敗的分析下輪會再被叫進來補，不永久漏。"""
    from app.services.ai.draft_generator import (
        MAX_NOTES_IN_PROMPT,
        generate_gap_analysis as ai_generate_gap,
        generate_contradiction_analysis as ai_generate_contradiction,
    )
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    marker = _marker(domain_idx, subtopic_idx)
    async with AsyncSessionLocal() as db:
        notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        sub_name = await _community_name(db, "subtopic", subtopic_idx, domain_idx)
        dom_name = await _community_name(db, "domain", domain_idx)
    if len(notes) < 2:
        return {"generated": []}

    notes_for_ai = [_note_dict(n) for n in notes][: min(len(notes), MAX_NOTES_IN_PROMPT)]
    threshold = _settings.draft_small_cluster_threshold
    draft_model = (_settings.draft_small_cluster_model
                   if threshold > 0 and len(notes_for_ai) < threshold
                   else _settings.draft_model)

    # 缺漏/矛盾需比文章更多筆記，否則只是硬湊（與 _chain_analyses 同門檻）。
    enough_for_analysis = len(notes_for_ai) >= _settings.analysis_min_notes

    generated: list[str] = []
    for dtype, fn in (("gap", ai_generate_gap), ("contradiction", ai_generate_contradiction)):
        if dtype not in missing or not enough_for_analysis:
            continue
        try:
            stats: dict = {}
            result = await fn(notes_for_ai, token_stats=stats, model=draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if result:
                await _save_draft(
                    title=result["title"],
                    content=result["content"] + "\n\n" + _build_source(notes_for_ai),
                    draft_type=dtype,
                    cluster_ids=[marker],
                )
                generated.append(dtype)
        except Exception as exc:
            logger.error("Leiden backfill %s (%s,%s) failed: %s", dtype, domain_idx, subtopic_idx, exc)

    if "insight" in missing:
        # 無 peer 的配對這裡會走 skip（只做一次便宜的向量查詢、不呼叫 LLM），可安全地每輪重試
        try:
            await _generate_cross_domain_insight_for_pair(
                domain_idx, subtopic_idx, marker, sub_name or dom_name,
            )
            generated.append("insight")
        except Exception as exc:
            logger.error("Leiden backfill insight (%s,%s) failed: %s", domain_idx, subtopic_idx, exc)

    return {"generated": generated}


async def run_auto_generation(
    article_limit: int = 3,
    analysis_limit: int = 3,
    min_notes: int = DEFAULT_MIN_NOTES,
    call_timeout: float | None = 240.0,
) -> dict:
    """自動生成主流程（兩階段，文章優先）。

    Phase A：對『缺文章』的成熟配對只生文章（chain=False），讓文章連續冒出來、節奏快。
    Phase B：文章全部追平後，才對『有文章但缺分析』的配對補生 gap/contradiction/insight
             （idempotent，可續生：上輪失敗的分析下輪會補上，不再永久漏掉）。
    每次生成加 wall-clock 逾時，單一配對卡住就跳過、下輪重試，不拖垮整個 worker
    （文章未存檔才逾時 → 下輪乾淨重生，不會出半篇）。
    """
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT domain_idx, subtopic_idx FROM leiden_assignments "
            "GROUP BY domain_idx, subtopic_idx HAVING COUNT(*) >= :m ORDER BY COUNT(*) DESC"
        ), {"m": min_notes})).all()
        article_done = await _markers_with_type(db, "article")
        gap_done = await _markers_with_type(db, "gap")
        contra_done = await _markers_with_type(db, "contradiction")
        insight_done = await _markers_with_type(db, "insight")

    pairs = [(int(d), int(s)) for d, s, *_ in rows]

    # 本輪失敗收集：worker 心跳靠這個把「每篇都在失敗」攤到前台（不再吞掉只寫 log）。
    errors: list[str] = []
    usage_limited = {"hit": False}

    async def _guarded(coro, tag: str, d: int, s: int, timeout):
        # 不再用 asyncio.wait_for 包：claude-agent-sdk 底層是 anyio，用 asyncio.wait_for
        # 把它的 query() 丟到另一個 task 跑會破壞 anyio 的 cancel scope / task group，
        # 造成當場 deadlock（2026-07-06 自動生成卡死後端的真因）。手動路徑本來就沒包、能跑，
        # 這裡對齊：直接 await，靠單篇 try/except 隔離失敗即可（timeout 參數保留但不再使用）。
        try:
            return await coro
        except Exception as exc:
            errors.append(f"{tag} ({d},{s}): {exc}")
            if _is_usage_limit_error(exc):
                usage_limited["hit"] = True
                logger.warning("Leiden %s (%s,%s) 撞到 Claude 用量上限，本輪剩餘配對不再嘗試：%s",
                               tag, d, s, exc)
            else:
                logger.error("Leiden %s (%s,%s) failed: %s", tag, d, s, exc)
        return None

    # ── Phase A：文章優先（有界並發，快速把文章冒出來）──
    from app.config import settings as _settings
    need_article = [(d, s) for (d, s) in pairs if not _is_done(d, s, article_done)]
    articles_made = 0
    sem = asyncio.Semaphore(max(1, _settings.draft_generation_concurrency))

    async def _one_article(d: int, s: int):
        async with sem:
            if usage_limited["hit"]:
                return None  # 用量已耗盡，這輪不再白燒 claude.exe
            return await _guarded(
                generate_draft_for_leiden_subtopic(d, s, dry_run=False, chain=False),
                "article", d, s, call_timeout,
            )

    a_results = await asyncio.gather(*[_one_article(d, s) for d, s in need_article[:article_limit]])
    articles_made = sum(1 for r in a_results if r and r.get("generated"))

    # ── Phase B：文章追平後才補分析（可續生）──
    analyses_made = 0
    if len(need_article) - articles_made <= 0:
        cands: list[tuple[int, int, set[str]]] = []
        for (d, s) in pairs:
            if not _is_done(d, s, article_done):
                continue  # 剛生的文章這輪不補分析（marker 尚未反映），留到下輪
            mk = _marker(d, s)
            missing = set()
            if mk not in gap_done:
                missing.add("gap")
            if mk not in contra_done:
                missing.add("contradiction")
            if mk not in insight_done:
                missing.add("insight")
            if missing:
                cands.append((d, s, missing))
        # 缺 gap/contradiction（要真的跑 LLM）排前面；只缺 insight 的排後面（多半是無 peer 的便宜 skip）
        cands.sort(key=lambda c: 0 if (c[2] & {"gap", "contradiction"}) else 1)
        async def _one_backfill(d: int, s: int, missing: set[str]):
            async with sem:  # 與文章共用同一個並發上限：draft_generation_concurrency
                if usage_limited["hit"]:
                    return None
                return await _guarded(
                    backfill_analyses_for_pair(d, s, missing),
                    "analyses", d, s, (call_timeout * 3 if call_timeout else None),
                )

        b_results = await asyncio.gather(
            *[_one_backfill(d, s, m) for d, s, m in cands[:analysis_limit]]
        )
        for res in b_results:
            if res:
                analyses_made += len(res.get("generated", []))

    return {
        "articles_made": articles_made,
        "analyses_made": analyses_made,
        "articles_pending": max(0, len(need_article) - articles_made),
        "errors": len(errors),
        "last_error": errors[-1] if errors else None,
        "usage_limited": usage_limited["hit"],
    }
