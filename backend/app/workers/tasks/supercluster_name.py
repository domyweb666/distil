"""AI-name a supercluster (領域層) based on its top child clusters' names."""
import asyncio
import logging

logger = logging.getLogger(__name__)

_NAME_SEMAPHORE: "asyncio.Semaphore | None" = None


def _get_semaphore() -> "asyncio.Semaphore":
    global _NAME_SEMAPHORE
    if _NAME_SEMAPHORE is None:
        _NAME_SEMAPHORE = asyncio.Semaphore(5)
    return _NAME_SEMAPHORE


async def name_supercluster(supercluster_id: str) -> None:
    async with _get_semaphore():
        try:
            await _name_supercluster(supercluster_id)
        except Exception as exc:
            logger.error("name_supercluster failed for %s: %s", supercluster_id[:8], exc)


async def _name_supercluster(supercluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.supercluster import SuperCluster
    from app.models.cluster import TopicCluster
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        sc = (
            await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
        ).scalar_one_or_none()
        if not sc or sc.name:
            return  # already named / not found

        # 抓此 supercluster 下 concept_score 最高的 5 個子叢集名稱
        children = (
            await db.execute(
                select(TopicCluster.name)
                .where(TopicCluster.supercluster_id == supercluster_id)
                .where(TopicCluster.name.isnot(None))
                .order_by(TopicCluster.concept_score.desc())
                .limit(5)
            )
        ).scalars().all()
        if not children:
            return

        child_list = "\n".join(f"- {name}" for name in children if name)
        prompt = (
            "以下是同一領域下的子主題名稱，請用 4–8 個繁體中文字為這個領域命名，"
            "只回傳名稱，不加任何說明：\n\n" + child_list
        )
        raw_name = await run_once(
            prompt, model=settings.analyzer_model, max_tokens=32
        )
        name = (raw_name or "").strip()[:100]
        if name:
            sc.name = name
            await db.commit()
            logger.info("SuperCluster %s named: %s", supercluster_id[:8], name)
