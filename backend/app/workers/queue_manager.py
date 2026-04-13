"""
Background queue manager — two-stage worker pool.

Stage 1 Workers (analysis):
  Pick pending notes → run Claude analysis → note becomes "ready".

Stage 2 Workers (linking):
  Pick "ready" notes without embeddings → run OpenAI embedding +
  connection detection + clustering + threshold check → auto-generate drafts.

This separation means:
  - "Reanalyze" only costs Claude (Stage 1), NOT OpenAI.
  - Linking runs automatically in the background.
  - When enough notes cluster together, drafts are auto-generated.
"""
import asyncio
import logging

from app.workers import analysis_circuit

logger = logging.getLogger(__name__)

# Stage 1：一次只跑一筆分析，避免 API 錯誤時大量並行、也符合「一筆接一筆」預期
ANALYSIS_CONCURRENCY = 1
_LINKING_CONCURRENCY = 1     # Stage 2 — 一次只跑一個，避免 SQLite 鎖定
_ANALYSIS_POLL        = 3     # seconds between polls for pending notes
_LINKING_POLL          = 10    # seconds between polls for unlinked notes

_started = False


async def start():
    """Call once from FastAPI lifespan on startup."""
    global _started
    if _started:
        return
    _started = True

    await _reset_stuck_notes()

    # Stage 1 workers: Claude analysis
    for i in range(ANALYSIS_CONCURRENCY):
        asyncio.create_task(_analysis_worker(i), name=f"analysis-worker-{i}")

    # Stage 2 workers: OpenAI linking
    for i in range(_LINKING_CONCURRENCY):
        asyncio.create_task(_linking_worker(i), name=f"linking-worker-{i}")

    # Stage 3 workers: Draft checker
    asyncio.create_task(_draft_worker(), name="draft-worker-0")

    logger.info(
        "Queue manager started (%d analysis workers, %d linking workers, 1 draft worker)",
        ANALYSIS_CONCURRENCY, _LINKING_CONCURRENCY
    )


async def enqueue(note_id: str):
    """Called by create_note / 單筆 reanalyze — 盡快跑 Stage 1（熔斷開啟時略過，交給 worker 稍後重試）。"""
    asyncio.create_task(_run_analysis(note_id), name=f"note-{note_id}")


async def enqueue_linking(note_id: str):
    """Manually trigger Stage 2 for a specific note."""
    asyncio.create_task(_run_linking(note_id), name=f"link-{note_id}")


# ──────────────────────────────────────────────
# Stage 1: Analysis Workers
# ──────────────────────────────────────────────

async def _analysis_worker(worker_id: int):
    """Persistent worker: pick pending → Stage 1 → pick next."""
    while True:
        try:
            from app.config import settings
            if not settings.anthropic_configured:
                await asyncio.sleep(_ANALYSIS_POLL)
                continue
            if analysis_circuit.is_open():
                await asyncio.sleep(min(30.0, max(5.0, analysis_circuit.seconds_remaining() or 5.0)))
                continue
            note_id = await _pick_one_pending()
            if note_id:
                await _run_analysis(note_id)
            else:
                await asyncio.sleep(_ANALYSIS_POLL)
        except Exception as exc:
            logger.error("Analysis worker %d error: %s", worker_id, exc)
            await asyncio.sleep(2)


async def _revert_processing_to_pending(note_id: str) -> None:
    """熔斷期間不應讓筆記卡在 processing。"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if note and note.status == "processing":
            note.status = "pending"
            await db.commit()


async def _run_analysis(note_id: str):
    """Run Stage 1 (Claude analysis) for a single note."""
    try:
        from app.config import settings
        if not settings.anthropic_configured:
            return
        if analysis_circuit.is_open():
            await _revert_processing_to_pending(note_id)
            return
        from app.workers.tasks.process_note import _process_stage1
        await _process_stage1(note_id, skip_status_set=True)
        analysis_circuit.record_success()
    except Exception as exc:
        analysis_circuit.record_failure(exc)
        logger.error("Stage 1 failed for note %s: %s", note_id, exc)


async def _pick_one_pending() -> str | None:
    """Atomically claim one pending note → mark it 'processing'."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Note.id)
            .where(Note.status == "pending")
            .where(Note.text_cleaned.is_(True))
            .limit(1)
        )
        row = result.first()
        if not row:
            return None

        note_id = str(row[0])
        note_result = await db.execute(select(Note).where(Note.id == note_id))
        note = note_result.scalar_one_or_none()
        if note and note.status == "pending":
            note.status = "processing"
            await db.commit()
            return note_id
        return None


# ──────────────────────────────────────────────
# Stage 2: Linking Workers
# ──────────────────────────────────────────────

async def _linking_worker(worker_id: int):
    """Persistent worker: pick unlinked ready notes → Stage 2 → pick next."""
    # 啟動後等一下，讓 Stage 1 先跑
    await asyncio.sleep(8)

    # 重置 embedder（避免上次啟動時被停用）
    try:
        from app.services.ai.embedder import reset as reset_embedder
        reset_embedder()
    except Exception:
        pass

    logger.info("Linking worker %d: started, polling every %ds", worker_id, _LINKING_POLL)

    # 啟動時先報告待處理數量
    try:
        from app.db.session import AsyncSessionLocal
        from app.models.note import Note
        from sqlalchemy import select, func
        async with AsyncSessionLocal() as db:
            unlinked = (await db.execute(
                select(func.count()).select_from(Note)
                .where(Note.status == "ready")
                .where(Note.embedding.is_(None))
            )).scalar_one()
            linked = (await db.execute(
                select(func.count()).select_from(Note)
                .where(Note.status == "ready")
                .where(Note.embedding.isnot(None))
            )).scalar_one()
            logger.info("Linking worker %d: ready=%d (linked=%d, unlinked=%d)", worker_id, linked + unlinked, linked, unlinked)
    except Exception:
        pass

    while True:
        try:
            from app.services.ai import embedder
            if embedder.embedding_service_paused():
                logger.warning(
                    "Linking worker %d: OpenAI embedding 已暫停（%s），稍後再試",
                    worker_id,
                    embedder.embedding_pause_reason() or "原因不明",
                )
                await asyncio.sleep(30)
                continue
            note_id = await _pick_one_unlinked()
            if note_id:
                logger.info("Linking worker %d: start linking note=%s", worker_id, note_id[:8])
                await _run_linking(note_id)
                logger.info("Linking worker %d: done linking note=%s", worker_id, note_id[:8])
            else:
                await asyncio.sleep(_LINKING_POLL)
        except Exception as exc:
            logger.error("Linking worker %d error: %s", worker_id, exc)
            await asyncio.sleep(5)


async def _run_linking(note_id: str):
    """Run Stage 2 (embedding + connections + clustering) for a single note."""
    try:
        from app.workers.tasks.process_note import process_linking
        await process_linking(note_id)
    except Exception as exc:
        logger.error("Stage 2 failed for note %s: %s", note_id, exc)


async def _pick_one_unlinked() -> str | None:
    """Find a 'ready' note that hasn't been embedded yet."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as db:
        # 先統計有多少待連結筆記
        total_unlinked = (await db.execute(
            select(func.count()).select_from(Note)
            .where(Note.status == "ready")
            .where(Note.embedding.is_(None))
        )).scalar_one()

        if total_unlinked > 0:
            logger.debug("待連結筆記數量: %d", total_unlinked)

        result = await db.execute(
            select(Note.id)
            .where(Note.status == "ready")
            .where(Note.embedding.is_(None))
            # 剛完成 Stage 1 的筆記 updated_at 最新，優先連結（避免永遠卡在大量舊匯入之後）
            .order_by(Note.updated_at.desc(), Note.id.desc())
            .limit(1)
        )
        row = result.first()
        if not row:
            return None
        return str(row[0])


# ──────────────────────────────────────────────
# Stage 3: Draft Debounce Worker
# ──────────────────────────────────────────────

async def _draft_worker():
    """Poll for clusters that reached the threshold and passed the debounce period."""
    # 啟動後等待 15 秒，避免與其他初始化搶奪資源
    await asyncio.sleep(15)
    
    logger.info("Draft worker 0: started")
    
    from app.config import settings
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select, func
    from app.models.cluster import TopicCluster, TopicClusterNote
    from datetime import datetime, timedelta
    
    while True:
        try:
            async with AsyncSessionLocal() as db:
                # 找出最後更新時間早於 (現在 - 防抖分鐘數) 的叢集
                debounce_cutoff = (datetime.utcnow() - timedelta(minutes=settings.draft_debounce_minutes)).isoformat()
                
                result = await db.execute(
                    select(TopicCluster)
                    .where(TopicCluster.status == "growing")
                    .where(TopicCluster.concept_score >= settings.article_threshold)
                    .where(TopicCluster.last_updated < debounce_cutoff)
                    .limit(5)
                )
                
                clusters = result.scalars().all()
                for cluster in clusters:
                    note_cnt = (
                        await db.execute(
                            select(func.count())
                            .select_from(TopicClusterNote)
                            .where(TopicClusterNote.cluster_id == cluster.id)
                        )
                    ).scalar_one()
                    min_notes = settings.min_cluster_notes_for_draft
                    if note_cnt < min_notes:
                        logger.info(
                            "Draft worker 0: skip cluster=%s (notes=%d < min_cluster_notes=%d)",
                            cluster.id[:8],
                            note_cnt,
                            min_notes,
                        )
                        continue

                    logger.info("Draft worker 0: 觸發草稿生成 cluster=%s", cluster.id[:8])
                    cluster.status = "ready"
                    await db.flush()
                    await db.commit()

                    from app.workers.tasks.generate_draft import (
                        generate_draft_for_cluster,
                        generate_gap_for_cluster,
                        generate_contradiction_for_cluster,
                    )
                    asyncio.create_task(generate_draft_for_cluster(cluster.id))
                    asyncio.create_task(generate_gap_for_cluster(cluster.id))
                    asyncio.create_task(generate_contradiction_for_cluster(cluster.id))
                    
        except Exception as exc:
            logger.error("Draft worker 0 error: %s", exc)
            
        # 每分鐘巡邏一次
        await asyncio.sleep(60)


# ──────────────────────────────────────────────
# Startup helpers
# ──────────────────────────────────────────────

async def _reset_stuck_notes():
    """Reset notes that were left in 'processing' state from a previous crash."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import update

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(Note)
            .where(Note.status == "processing")
            .values(status="pending")
        )
        count = result.rowcount
        await db.commit()
        if count:
            logger.info("Reset %d stuck-processing notes → pending", count)
