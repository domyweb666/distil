"""Generate an AI-ordered learning path for a SuperCluster domain."""
import json
import logging

logger = logging.getLogger(__name__)


async def generate_learning_path(supercluster_id: str) -> None:
    try:
        await _generate_learning_path(supercluster_id)
    except Exception as exc:
        logger.error("generate_learning_path failed for %s: %s", supercluster_id[:8], exc)


async def _generate_learning_path(supercluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.supercluster import SuperCluster
    from app.models.cluster import TopicCluster
    from app.models.draft import Draft
    from app.models.draft_prerequisite import DraftPrerequisite
    from app.models.learning_path import LearningPath
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select, delete

    # 先跑前置知識分析，結果寫入 DraftPrerequisite 後再讀出來
    from app.workers.tasks.prerequisite_analysis import analyze_prerequisites_for_supercluster
    await analyze_prerequisites_for_supercluster(supercluster_id)

    async with AsyncSessionLocal() as db:
        # 1. Verify SC exists
        sc = (
            await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
        ).scalar_one_or_none()
        if not sc:
            return

        # 2. Get all child cluster ids
        cluster_ids = (
            await db.execute(
                select(TopicCluster.id)
                .where(TopicCluster.supercluster_id == supercluster_id)
            )
        ).scalars().all()

        if not cluster_ids:
            logger.info("learning_path: no clusters for sc=%s", supercluster_id[:8])
            return

        # 3. Get article drafts from those clusters (max 10, most recent)
        drafts = (
            await db.execute(
                select(Draft)
                .where(Draft.cluster_id.in_(cluster_ids))
                .where(Draft.draft_type == "article")
                .where(Draft.status != "pending")
                .order_by(Draft.updated_at.desc())
                .limit(10)
            )
        ).scalars().all()

        if len(drafts) < 2:
            logger.info("learning_path: not enough drafts (%d) for sc=%s", len(drafts), supercluster_id[:8])
            # 通知前端「草稿不足」，讓 UI 能顯示有意義的錯誤訊息
            from app.services.notifications import notification_manager
            await notification_manager.broadcast({
                "type": "learning_path_skipped",
                "supercluster_id": supercluster_id,
                "reason": "not_enough_drafts",
                "draft_count": len(drafts),
            })
            return

        # 4. Read prerequisite edges for these drafts
        draft_ids = [d.id for d in drafts]
        draft_index = {d.id: i + 1 for i, d in enumerate(drafts)}
        prereq_rows = (
            await db.execute(
                select(DraftPrerequisite)
                .where(DraftPrerequisite.source_draft_id.in_(draft_ids))
                .where(DraftPrerequisite.target_draft_id.in_(draft_ids))
                .order_by(DraftPrerequisite.strength.desc())
            )
        ).scalars().all()

        # 5. Build prompt
        articles_text = ""
        for i, d in enumerate(drafts, start=1):
            snippet = (d.content or "")[:200].replace("\n", " ").strip()
            articles_text += f"{i}. 《{d.title or '(無標題)'}》：{snippet}…\n"

        prereq_text = ""
        if prereq_rows:
            prereq_text = "\n先備知識關係（先讀 source 有助理解 target）：\n"
            for r in prereq_rows:
                src = draft_index.get(r.source_draft_id)
                tgt = draft_index.get(r.target_draft_id)
                if src and tgt:
                    prereq_text += f"  {src} → {tgt}（強度 {r.strength:.1f}）\n"

        prompt = (
            "以下是同一知識領域的文章草稿（編號 1–N），請根據概念的難易度與邏輯先後，"
            "決定最佳閱讀順序（從基礎到進階），並為每篇文章說明為什麼放在這個位置（2–3 句繁體中文）。\n\n"
            f"文章清單：\n{articles_text}"
            f"{prereq_text}\n"
            "請以 JSON 格式回傳，格式如下（index 為原始編號，從 1 開始）：\n"
            '{"steps": [{"index": 1, "reason": "說明文字"}, ...]}\n\n'
            "只回傳 JSON，不要有額外說明。"
        )

        raw = await run_once(prompt, model=settings.analyzer_model, max_tokens=1024)
        if not raw:
            return

        # 5. Parse JSON
        try:
            # Strip markdown code fences if present
            text = raw.strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:])
                text = text.rstrip("`").strip()
            data = json.loads(text)
            steps = data.get("steps", [])
        except (json.JSONDecodeError, AttributeError) as exc:
            logger.warning("learning_path: JSON parse failed for sc=%s: %s", supercluster_id[:8], exc)
            return

        # 6. Map indices → draft ids
        ordered_ids: list[str] = []
        explanations: list[str] = []
        for step in steps:
            idx = int(step.get("index", 0))
            if 1 <= idx <= len(drafts):
                ordered_ids.append(drafts[idx - 1].id)
                explanations.append(str(step.get("reason", "")))

        if not ordered_ids:
            return

        # 7. Upsert — delete old path for this SC, create new
        await db.execute(
            delete(LearningPath).where(LearningPath.supercluster_id == supercluster_id)
        )
        lp = LearningPath(
            supercluster_id=supercluster_id,
            ordered_draft_ids=json.dumps(ordered_ids, ensure_ascii=False),
            step_explanations=json.dumps(explanations, ensure_ascii=False),
        )
        db.add(lp)
        await db.commit()
        logger.info(
            "learning_path: generated %d-step path for sc=%s",
            len(ordered_ids), supercluster_id[:8],
        )
