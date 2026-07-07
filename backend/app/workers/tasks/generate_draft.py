"""
Draft generation task — only creates Draft record AFTER successful AI generation.
No more empty "pending" drafts cluttering the UI.
"""
import asyncio
import html
import logging

logger = logging.getLogger(__name__)


def _to_traditional_zh(text: str) -> str:
    """Simplified → Traditional Chinese (character-level s2t, no phrase substitution)."""
    _TW_COMMON = str.maketrans({'羣': '群', '峯': '峰', '爲': '為', '裏': '裡', '衆': '眾', '纔': '才'})
    try:
        import opencc
        return opencc.OpenCC('s2t').convert(text).translate(_TW_COMMON)
    except Exception:
        pass
    try:
        import zhconv
        return zhconv.convert(text, 'zh-tw')
    except Exception:
        return text


# 批次分析任務用的全域 semaphore（gap / contradiction / cross-domain insight 共用）
# 避免使用者按「立即抽象連結分析」時 124×3 個 task 同時打 LLM + pgvector，
# 把 DB session pool 和 Claude CLI circuit breaker 打爆。
_ANALYSIS_SEMAPHORE: "asyncio.Semaphore | None" = None


def _get_analysis_semaphore() -> "asyncio.Semaphore":
    global _ANALYSIS_SEMAPHORE
    if _ANALYSIS_SEMAPHORE is None:
        _ANALYSIS_SEMAPHORE = asyncio.Semaphore(3)
    return _ANALYSIS_SEMAPHORE


def _build_cross_domain_source_section(flat_notes: list[dict]) -> str:
    """跨領域 insight 的來源筆記區塊：使用線性編號 source-ref-{n}，與前端 applyFootnoteLinks 相容。"""
    lines = [
        "---",
        "",
        "## 來源筆記",
        "",
    ]
    for n in flat_notes:
        idx = n.get("linear_idx") or 0
        domain_name = n.get("domain_name") or ""
        note_id = n.get("id", "")
        title = n.get("title") or f"筆記 {idx}"
        raw = n.get("processed_text") or n.get("raw_content") or n.get("summary") or ""
        preview = raw.replace("\n", " ").strip()[:120]
        if len(raw) > 120:
            preview += "…"

        lines.append(
            f'<div id="source-ref-{idx}" '
            f'data-note-id="{html.escape(note_id, quote=True)}" class="source-note-item">'
        )
        lines.append(
            f'<p class="source-note-head"><strong>[{idx}]</strong>'
            f'｜【{html.escape(domain_name)}】{html.escape(title)}</p>'
        )
        lines.append(f'<blockquote class="source-note-preview">{html.escape(preview)}</blockquote>')
        lines.append("</div>")
        lines.append("")

    return "\n".join(lines)


def _build_source_section(notes_data: list[dict]) -> str:
    """產生來源筆記區塊（Markdown），附在草稿最後面。
    每篇筆記有編號錨點，讓前端可以做注腳跳轉。"""
    lines = [
        "---",
        "",
        "## 來源筆記",
        "",
    ]
    for i, n in enumerate(notes_data, 1):
        note_id = n.get("id", "")
        title = n.get("title") or f"筆記 {i}"
        # 取前 120 字作為預覽
        raw = n.get("processed_text") or n.get("raw_content") or n.get("summary") or ""
        preview = raw.replace("\n", " ").strip()[:120]
        if len(raw) > 120:
            preview += "…"

        # 結構化 HTML，供前端解析為卡片；內容 escape 避免破版
        lines.append(
            f'<div id="source-ref-{i}" data-note-id="{html.escape(note_id, quote=True)}" class="source-note-item">'
        )
        lines.append(
            f'<p class="source-note-head"><strong>來源 {i}</strong>｜{html.escape(title)}</p>'
        )
        lines.append(f'<blockquote class="source-note-preview">{html.escape(preview)}</blockquote>')
        lines.append("</div>")
        lines.append("")

    return "\n".join(lines)


async def generate_draft_for_cluster(cluster_id: str):
    """Generate a draft from a topic cluster. Called as asyncio.create_task().
    Draft record is created only after successful generation."""
    try:
        await _generate_from_cluster(cluster_id, draft_type="article")
    except Exception as exc:
        logger.error(f"generate_draft_for_cluster failed: {exc}")


async def generate_gap_for_cluster(cluster_id: str):
    """Generate a gap analysis from a topic cluster."""
    async with _get_analysis_semaphore():
        try:
            await _generate_from_cluster(cluster_id, draft_type="gap")
        except Exception as exc:
            logger.error(f"generate_gap_for_cluster failed: {exc}")


async def generate_contradiction_for_cluster(cluster_id: str):
    """Generate a contradiction analysis from a topic cluster."""
    async with _get_analysis_semaphore():
        try:
            await _generate_from_cluster(cluster_id, draft_type="contradiction")
        except Exception as exc:
            logger.error(f"generate_contradiction_for_cluster failed: {exc}")


async def _generate_from_cluster(cluster_id: str, draft_type: str = "article"):
    from app.db.session import AsyncSessionLocal
    from app.models.draft import Draft
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.models.note import Note
    from app.services.ai.draft_generator import (
        MAX_NOTES_IN_PROMPT,
        generate_draft as ai_generate,
        generate_gap_analysis as ai_generate_gap,
        generate_contradiction_analysis as ai_generate_contradiction,
        generate_insight_analysis as ai_generate_insight,
    )
    from app.services.notifications import notification_manager
    from app.services.token_tracker import token_tracker
    from sqlalchemy import select
    from datetime import datetime

    async with AsyncSessionLocal() as db:
        # 抓取叢集內的所有筆記
        result = await db.execute(
            select(Note)
            .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
            .where(TopicClusterNote.cluster_id == cluster_id)
            .order_by(TopicClusterNote.membership.desc())
        )
        notes = result.scalars().all()

        if len(notes) < 2:
            logger.warning(f"Cluster {cluster_id[:8]} only has {len(notes)} notes, skipping draft")
            return

        notes_data = [
            {
                "id": str(n.id),
                "title": n.title or "",
                "summary": n.summary,
                "processed_text": n.processed_text,
                "raw_content": n.raw_content,
            }
            for n in notes
        ]

    # 與 draft_generator 使用相同切片，注腳 [n] 與「來源筆記」編號一致
    notes_for_ai = notes_data[: min(len(notes_data), MAX_NOTES_IN_PROMPT)]

    from app.config import settings as _settings

    # 缺漏/矛盾比文章需要更多筆記才有料，不足時跳過避免硬湊（article/insight 不受此限）。
    if draft_type in ("gap", "contradiction") and len(notes_for_ai) < _settings.analysis_min_notes:
        logger.info("Cluster %s 筆記 %d < 分析門檻 %d，跳過 %s",
                    cluster_id[:8], len(notes_for_ai), _settings.analysis_min_notes, draft_type)
        return

    # 小叢集用便宜模型（Haiku）；threshold=0 則全部走 draft_model
    threshold = _settings.draft_small_cluster_threshold
    if threshold > 0 and len(notes_for_ai) < threshold:
        draft_model = _settings.draft_small_cluster_model
    else:
        draft_model = _settings.draft_model

    # AI 生成（在 db session 外面跑，不佔 SQLite 鎖）
    draft_token_stats: dict = {}
    if draft_type == "gap":
        generated = await ai_generate_gap(notes_for_ai, token_stats=draft_token_stats, model=draft_model)
    elif draft_type == "contradiction":
        generated = await ai_generate_contradiction(notes_for_ai, token_stats=draft_token_stats, model=draft_model)
    elif draft_type == "insight":
        generated = await ai_generate_insight(notes_for_ai, token_stats=draft_token_stats, model=draft_model)
    else:
        generated = await ai_generate(notes_for_ai, token_stats=draft_token_stats, model=draft_model)
    if draft_token_stats:
        token_tracker.record("draft", draft_token_stats)

    type_label = {
        "article": "Draft",
        "gap": "Gap analysis",
        "contradiction": "Contradiction analysis",
        "insight": "Insight analysis",
    }.get(draft_type, "Draft")
    # None = 生成失敗；content 全空 = 空殼（run_once 空回應時 generator 已回 None，
    # 這裡再擋一層，確保任何路徑都不會把「未命名草稿 + 空正文」落庫）。
    if not generated or not (generated.get("content") or "").strip():
        logger.warning(f"AI {type_label} generation empty/None for cluster {cluster_id[:8]} — 不建立草稿")
        return

    # 附加來源筆記區塊（由後端產生，確保資料正確）
    source_section = _build_source_section(notes_for_ai)
    full_content = generated["content"] + "\n\n" + source_section

    # 生成成功 → 才建立 Draft 記錄
    from app.models.draft_version import DraftVersion

    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=cluster_id,
            title=generated["title"],
            content=full_content,
            draft_type=draft_type,
            status="generated",
        )
        db.add(draft)
        await db.flush()  # 取得 draft.id

        # 存 AI 生成版本
        version = DraftVersion(
            draft_id=draft.id,
            title=draft.title,
            content=draft.content,
            version_type="ai_generated",
        )
        db.add(version)

        # 更新叢集狀態（僅 article 類型改變叢集狀態）
        if draft_type == "article":
            cluster_result = await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))
            cluster = cluster_result.scalar_one_or_none()
            if cluster:
                cluster.status = "drafted"

        await db.commit()

    # Article 完成後自動接力 gap / contradiction / insight（在 db session 外排 task）。
    # 之前是「懶生成」：使用者打開頁面才觸發；加上 Bug（濾 status=="ready" 永遠空）
    # → 分析草稿永遠跑不出來。現在改為自動鏈式生成。
    # 舊路徑落日（legacy_draft_auto_trigger=False）時連這條接力鏈也一併停用，
    # 否則手動觸發的舊 article 仍會自動燒 token 生三篇分析，落日就不算數。
    from app.config import settings as _settings
    if draft_type == "article" and _settings.legacy_draft_auto_trigger:
        import asyncio as _asyncio
        _asyncio.create_task(generate_gap_for_cluster(cluster_id))
        _asyncio.create_task(generate_contradiction_for_cluster(cluster_id))
        # insight 改走跨叢集版本（generate_cross_domain_insight）；舊 per-cluster insight 版已移除
        _asyncio.create_task(generate_cross_domain_insight(cluster_id))
        logger.info(
            "Article done → chain queued gap/contradiction/cross_domain_insight for cluster=%s",
            cluster_id[:8],
        )

    logger.info(f"{type_label} created: {generated['title']}")

    notification_type = {
        "article": "article_ready",
        "gap": "gap_analysis_ready",
        "contradiction": "contradiction_analysis_ready",
        "insight": "insight_analysis_ready",
    }.get(draft_type, "article_ready")
    await notification_manager.broadcast({
        "type": notification_type,
        "draft_id": str(draft.id),
        "draft_type": draft_type,
        "title": draft.title,
        "note_count": len(notes_for_ai),
    })


# ─── Cross-domain insight（真正跨叢集的抽象連結）──────────────────────────────
#
# 與 `_generate_from_cluster(draft_type="insight")` 不同：
#   - 舊版只看單一叢集內部，產物與 article 重複
#   - 新版以種子叢集 + K 個不同 SuperCluster 的 peer 叢集為輸入，
#     強制結構性跨領域。
#
# 寫入規則：Draft.cluster_id 仍填 seed_id（保持 UI chip / related 查詢相容），
# Draft.cluster_ids 填 [seed_id, peer1_id, ...]（前端優先讀此欄位）。

async def generate_cross_domain_insight(seed_cluster_id: str) -> None:
    """article 完成後觸發的跨領域抽象連結。失敗時降級或 skip，不 raise。"""
    async with _get_analysis_semaphore():
        try:
            await _generate_cross_domain_insight(seed_cluster_id)
        except Exception as exc:
            logger.error("cross_domain_insight failed for %s: %s", seed_cluster_id[:8], exc)


async def _generate_cross_domain_insight(seed_cluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.draft import Draft
    from app.models.draft_version import DraftVersion
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.models.note import Note
    from app.services.ai.draft_generator import generate_cross_domain_insight as ai_generate_cdi
    from app.services.notifications import notification_manager
    from app.services.token_tracker import token_tracker
    from app.services.vector_search import find_cross_domain_peers
    from app.config import settings as _settings
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        seed = (
            await db.execute(select(TopicCluster).where(TopicCluster.id == seed_cluster_id))
        ).scalar_one_or_none()
        if not seed:
            logger.warning("cross_domain_insight: seed cluster %s not found", seed_cluster_id[:8])
            return
        if seed.centroid is None:
            logger.info("cross_domain_insight: seed %s has no centroid, skip", seed_cluster_id[:8])
            return

        seed_centroid = list(seed.centroid)
        seed_sc = seed.supercluster_id

        # 第一輪：嚴格跨 SuperCluster
        peers = await find_cross_domain_peers(
            db,
            seed_centroid=seed_centroid,
            seed_cluster_id=seed_cluster_id,
            exclude_supercluster_id=seed_sc,
            distance_min=_settings.cross_domain_distance_min,
            distance_max=_settings.cross_domain_distance_max,
            k=_settings.cross_domain_peer_k,
            require_article_draft=True,
        )

        # 降級 1：放寬距離上限、允許無 SuperCluster 限制
        if not peers:
            logger.info(
                "cross_domain_insight: no strict peers for %s, relaxing (no SC constraint, max→0.60)",
                seed_cluster_id[:8],
            )
            peers = await find_cross_domain_peers(
                db,
                seed_centroid=seed_centroid,
                seed_cluster_id=seed_cluster_id,
                exclude_supercluster_id=None,
                distance_min=_settings.cross_domain_distance_min,
                distance_max=max(_settings.cross_domain_distance_max, 0.60),
                k=max(2, _settings.cross_domain_peer_k - 1),
                require_article_draft=True,
            )

        # 降級 2：連 article draft 要求也放掉（素材取自任何有 centroid 的 cluster）
        if not peers:
            peers = await find_cross_domain_peers(
                db,
                seed_centroid=seed_centroid,
                seed_cluster_id=seed_cluster_id,
                exclude_supercluster_id=None,
                distance_min=_settings.cross_domain_distance_min,
                distance_max=max(_settings.cross_domain_distance_max, 0.60),
                k=max(2, _settings.cross_domain_peer_k - 1),
                require_article_draft=False,
            )

        if not peers:
            logger.info(
                "cross_domain_insight: no_cross_domain_peer seed=%s (sc=%s)",
                seed_cluster_id[:8], (seed_sc or "none"),
            )
            return

        # 取 seed + peer 的代表筆記
        seed_cap = _settings.cross_domain_seed_notes_cap
        peer_cap = _settings.cross_domain_peer_notes_cap

        async def _load_notes(cluster_id: str, cap: int) -> list[Note]:
            res = await db.execute(
                select(Note)
                .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
                .where(TopicClusterNote.cluster_id == cluster_id)
                .order_by(TopicClusterNote.membership.desc())
                .limit(cap)
            )
            return list(res.scalars().all())

        seed_notes = await _load_notes(seed_cluster_id, seed_cap)
        if len(seed_notes) < 2:
            logger.info(
                "cross_domain_insight: seed %s has only %d notes, skip",
                seed_cluster_id[:8], len(seed_notes),
            )
            return

        def _note_dict(n: Note) -> dict:
            return {
                "id": str(n.id),
                "title": n.title or "",
                "summary": n.summary,
                "processed_text": n.processed_text,
                "raw_content": n.raw_content,
            }

        # Domain A = seed，B/C/... = peers
        domains: list[dict] = [{
            "code": "A",
            "cluster_id": seed_cluster_id,
            "name": seed.name or "(未命名)",
            "notes": [_note_dict(n) for n in seed_notes],
        }]
        ordered_cluster_ids: list[str] = [seed_cluster_id]
        used_peers: list[dict] = []
        code_ord = ord("B")
        for peer in peers:
            peer_notes = await _load_notes(peer["id"], peer_cap)
            if len(peer_notes) < 1:
                continue
            code = chr(code_ord)
            code_ord += 1
            domains.append({
                "code": code,
                "cluster_id": peer["id"],
                "name": peer.get("name") or "(未命名)",
                "notes": [_note_dict(n) for n in peer_notes],
            })
            ordered_cluster_ids.append(peer["id"])
            used_peers.append(peer)

        if len(domains) < 2:
            logger.info(
                "cross_domain_insight: peers had no notes, skip seed=%s",
                seed_cluster_id[:8],
            )
            return

    # DB session 之外跑 LLM，避免佔鎖
    logger.info(
        "cross_domain_insight: seed=%s peers=%s distances=%s",
        seed_cluster_id[:8],
        [p["id"][:8] for p in used_peers],
        [f"{p['distance']:.2f}" for p in used_peers],
    )

    token_stats: dict = {}
    generated = await ai_generate_cdi(domains, token_stats=token_stats, model=_settings.draft_model)
    if token_stats:
        token_tracker.record("draft", token_stats)

    if not generated:
        logger.warning("cross_domain_insight: AI returned None for seed=%s", seed_cluster_id[:8])
        return

    source_section = _build_cross_domain_source_section(generated["flat_notes"])
    full_content = generated["content"] + "\n\n" + source_section

    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=seed_cluster_id,
            cluster_ids=ordered_cluster_ids,
            title=generated["title"],
            content=full_content,
            draft_type="insight",
            status="generated",
        )
        db.add(draft)
        await db.flush()
        version = DraftVersion(
            draft_id=draft.id,
            title=draft.title,
            content=draft.content,
            version_type="ai_generated",
        )
        db.add(version)
        await db.commit()

        logger.info(
            "Cross-domain insight created: %s (seed=%s + %d peers)",
            generated["title"], seed_cluster_id[:8], len(used_peers),
        )

        await notification_manager.broadcast({
            "type": "insight_analysis_ready",
            "draft_id": str(draft.id),
            "draft_type": "insight",
            "title": draft.title,
            "note_count": len(generated["flat_notes"]),
            "cross_domain": True,
            "cluster_ids": ordered_cluster_ids,
        })


# ─── Cluster auto-naming ──────────────────────────────────────────────────────

import asyncio as _asyncio_naming

# Lazily-initialised semaphore — must be created inside a running event loop
_NAME_SEMAPHORE: "_asyncio_naming.Semaphore | None" = None


def _get_name_semaphore() -> "_asyncio_naming.Semaphore":
    global _NAME_SEMAPHORE
    if _NAME_SEMAPHORE is None:
        _NAME_SEMAPHORE = _asyncio_naming.Semaphore(5)
    return _NAME_SEMAPHORE


async def name_cluster(cluster_id: str) -> None:
    """Generate a short name for a topic cluster using its top notes.
    Safe to call multiple times — skips clusters that already have a name.
    """
    async with _get_name_semaphore():
        try:
            await _name_cluster(cluster_id)
        except Exception as exc:
            logger.error("name_cluster failed for %s: %s", cluster_id[:8], exc)


async def _name_cluster(cluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.models.note import Note
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        cluster = (
            await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))
        ).scalar_one_or_none()
        if not cluster or cluster.name:
            return  # already named or cluster not found

        notes = (
            await db.execute(
                select(Note)
                .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
                .where(TopicClusterNote.cluster_id == cluster_id)
                .order_by(TopicClusterNote.membership.desc())
                .limit(5)
            )
        ).scalars().all()
        if not notes:
            return

        summary_block = "\n".join(
            f"- {n.title or '(untitled)'}: {(n.summary or '')[:100]}"
            for n in notes
        )
        prompt = (
            "以下是同一主題群的筆記摘要，請用 4–8 個繁體中文字（台灣用字）為此群命名，"
            "只回傳名稱，不加任何說明。禁止使用簡體字，若素材含簡體請轉為繁體再命名：\n\n"
            + summary_block
        )
        raw_name = await run_once(
            prompt, model=settings.analyzer_model, tier="low", max_tokens=32
        )
        name = _to_traditional_zh(raw_name.strip())[:100]
        if name:
            cluster.name = name
            await db.commit()
            logger.info("Cluster %s named: %s", cluster_id[:8], name)
