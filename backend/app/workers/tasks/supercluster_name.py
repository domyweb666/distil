"""AI-name a supercluster (領域層) based on its top child clusters' names."""
import asyncio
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
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.models.note import Note
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        sc = (
            await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
        ).scalar_one_or_none()
        if not sc or sc.name:
            return  # already named / not found

        # 主路徑：抓此 supercluster 下 concept_score 最高的 5 個【已命名】子叢集
        named_children = (
            await db.execute(
                select(TopicCluster.name)
                .where(TopicCluster.supercluster_id == supercluster_id)
                .where(TopicCluster.name.isnot(None))
                .order_by(TopicCluster.concept_score.desc())
                .limit(5)
            )
        ).scalars().all()

        if named_children:
            material = "\n".join(f"- {n}" for n in named_children if n)
            source_label = "子主題名稱"
        else:
            # Fallback：子叢集都還沒命名 → 改用底下的代表性筆記標題 + 摘要
            top_cluster_ids = (
                await db.execute(
                    select(TopicCluster.id)
                    .where(TopicCluster.supercluster_id == supercluster_id)
                    .order_by(TopicCluster.concept_score.desc())
                    .limit(5)
                )
            ).scalars().all()
            if not top_cluster_ids:
                return

            notes = (
                await db.execute(
                    select(Note.title, Note.summary)
                    .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
                    .where(TopicClusterNote.cluster_id.in_(top_cluster_ids))
                    .order_by(TopicClusterNote.membership.desc())
                    .limit(8)
                )
            ).all()
            if not notes:
                return

            material = "\n".join(
                f"- {(t or '(untitled)')}: {((s or '')[:80])}" for t, s in notes
            )
            source_label = "筆記摘要"

        prompt = (
            f"以下是同一領域下的{source_label}，請用 4–8 個繁體中文字（台灣用字）"
            "為這個領域命名，只回傳名稱，不加任何說明。"
            "禁止使用簡體字，若素材含簡體請轉為繁體再命名：\n\n"
            + material
        )
        raw_name = await run_once(
            prompt, model=settings.analyzer_model, max_tokens=32
        )
        name = _to_traditional_zh((raw_name or "").strip())[:100]
        if name:
            sc.name = name
            await db.commit()
            logger.info(
                "SuperCluster %s named: %s (via %s)",
                supercluster_id[:8], name, source_label,
            )
