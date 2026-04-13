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
    )
    from app.services.notifications import notification_manager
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

    # AI 生成（在 db session 外面跑，不佔 SQLite 鎖）
    if draft_type == "gap":
        generated = await ai_generate_gap(notes_for_ai)
    elif draft_type == "contradiction":
        generated = await ai_generate_contradiction(notes_for_ai)
    else:
        generated = await ai_generate(notes_for_ai)

    type_label = {"article": "Draft", "gap": "Gap analysis", "contradiction": "Contradiction analysis"}.get(draft_type, "Draft")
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

        logger.info(f"{type_label} created: {generated['title']}")

        notification_type = {
            "article": "article_ready",
            "gap": "gap_analysis_ready",
            "contradiction": "contradiction_analysis_ready",
        }.get(draft_type, "article_ready")
        await notification_manager.broadcast({
            "type": notification_type,
            "draft_id": str(draft.id),
            "draft_type": draft_type,
            "title": draft.title,
            "note_count": len(notes_for_ai),
        })
