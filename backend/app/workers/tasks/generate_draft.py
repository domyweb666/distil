"""
Draft generation task — only creates Draft record AFTER successful AI generation.
No more empty "pending" drafts cluttering the UI.
"""
import html
import logging

logger = logging.getLogger(__name__)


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
    try:
        await _generate_from_cluster(cluster_id, draft_type="gap")
    except Exception as exc:
        logger.error(f"generate_gap_for_cluster failed: {exc}")


async def generate_contradiction_for_cluster(cluster_id: str):
    """Generate a contradiction analysis from a topic cluster."""
    try:
        await _generate_from_cluster(cluster_id, draft_type="contradiction")
    except Exception as exc:
        logger.error(f"generate_contradiction_for_cluster failed: {exc}")


async def generate_insight_for_cluster(cluster_id: str):
    """Generate an abstract-insight analysis (cross-domain analogies / underlying isomorphisms)."""
    try:
        await _generate_from_cluster(cluster_id, draft_type="insight")
    except Exception as exc:
        logger.error(f"generate_insight_for_cluster failed: {exc}")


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

    # 小叢集用便宜模型（Haiku）；threshold=0 則全部走 draft_model
    from app.config import settings as _settings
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
    if not generated:
        logger.warning(f"AI {type_label} generation returned None for cluster {cluster_id[:8]}")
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
    if draft_type == "article":
        import asyncio as _asyncio
        _asyncio.create_task(generate_gap_for_cluster(cluster_id))
        _asyncio.create_task(generate_contradiction_for_cluster(cluster_id))
        _asyncio.create_task(generate_insight_for_cluster(cluster_id))
        logger.info(
            "Article done → chain queued gap/contradiction/insight for cluster=%s",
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


# ─── Cluster auto-naming ──────────────────────────────────────────────────────

async def name_cluster(cluster_id: str) -> None:
    """Generate a short name for a topic cluster using its top notes.
    Safe to call multiple times — skips clusters that already have a name.
    """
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
            "以下是同一主題群的筆記摘要，請用 4–8 個中文字為此群命名，只回傳名稱，不加任何說明：\n\n"
            + summary_block
        )
        raw_name = await run_once(
            prompt, model=settings.analyzer_model, max_tokens=32
        )
        name = raw_name.strip()[:100]
        if name:
            cluster.name = name
            await db.commit()
            logger.info("Cluster %s named: %s", cluster_id[:8], name)
