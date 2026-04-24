"""Analyze prerequisite relationships between article drafts in a SuperCluster."""
import json
import logging

logger = logging.getLogger(__name__)


async def analyze_prerequisites_for_supercluster(supercluster_id: str) -> None:
    try:
        await _analyze(supercluster_id)
    except Exception as exc:
        logger.error("prerequisite_analysis failed for sc=%s: %s", supercluster_id[:8], exc)


async def _analyze(supercluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster
    from app.models.draft import Draft
    from app.models.draft_prerequisite import DraftPrerequisite
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select, delete

    async with AsyncSessionLocal() as db:
        # 1. Get child cluster ids
        cluster_ids = (
            await db.execute(
                select(TopicCluster.id)
                .where(TopicCluster.supercluster_id == supercluster_id)
            )
        ).scalars().all()
        if not cluster_ids:
            return

        # 2. Get article drafts (max 8)
        drafts = (
            await db.execute(
                select(Draft)
                .where(Draft.cluster_id.in_(cluster_ids))
                .where(Draft.draft_type == "article")
                .where(Draft.status != "pending")
                .order_by(Draft.updated_at.desc())
                .limit(8)
            )
        ).scalars().all()

        if len(drafts) < 2:
            return

        # 3. Build prompt
        articles_text = ""
        for i, d in enumerate(drafts, start=1):
            snippet = (d.content or "")[:200].replace("\n", " ").strip()
            articles_text += f"{i}. 《{d.title or '(無標題)'}》：{snippet}…\n"

        prompt = (
            "以下是同一知識領域的文章（編號 1–N），請判斷哪些文章之間存在「先備知識關係」"
            "——即：先讀 A 文章，更容易理解 B 文章的核心概念。\n\n"
            f"文章清單：\n{articles_text}\n\n"
            "請以 JSON 格式回傳，格式如下（source 先備知識→target 需要先備知識才能理解）：\n"
            '{"edges": [{"source": 1, "target": 3, "reason": "說明", "strength": 0.8}]}\n\n'
            "strength 為 0–1 的強度（1 = 強先備，0.5 = 輕度相關）。"
            "若沒有顯著先備關係，回傳 {\"edges\": []}。"
            "只回傳 JSON，不要有額外說明。"
        )

        raw = await run_once(prompt, model=settings.analyzer_model, max_tokens=1024)
        if not raw:
            return

        # 4. Parse JSON
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:])
                text = text.rstrip("`").strip()
            data = json.loads(text)
            edges = data.get("edges", [])
        except (json.JSONDecodeError, AttributeError) as exc:
            logger.warning("prerequisite_analysis: JSON parse failed for sc=%s: %s", supercluster_id[:8], exc)
            return

        # 5. Get all affected draft ids to clean up old edges for this SC
        draft_ids = [d.id for d in drafts]
        await db.execute(
            delete(DraftPrerequisite)
            .where(DraftPrerequisite.source_draft_id.in_(draft_ids))
        )

        # 6. Write new edges
        count = 0
        for edge in edges:
            src_idx = int(edge.get("source", 0))
            tgt_idx = int(edge.get("target", 0))
            if src_idx == tgt_idx:
                continue
            if not (1 <= src_idx <= len(drafts) and 1 <= tgt_idx <= len(drafts)):
                continue
            strength = float(edge.get("strength", 1.0))
            reason = str(edge.get("reason", ""))[:500]
            db.add(DraftPrerequisite(
                source_draft_id=drafts[src_idx - 1].id,
                target_draft_id=drafts[tgt_idx - 1].id,
                reason=reason or None,
                strength=max(0.0, min(1.0, strength)),
            ))
            count += 1

        await db.commit()
        logger.info(
            "prerequisite_analysis: wrote %d edges for sc=%s",
            count, supercluster_id[:8],
        )
