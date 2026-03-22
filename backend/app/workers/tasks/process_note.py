"""
Note processing pipeline — two-stage architecture.

Stage 1 (per-note, Claude):
  1. Ingestion   — extract text from raw_content / file / URL
  2. Clean       — strip HTML/CSS, convert to Traditional Chinese
  3. Filter      — detect junk / garbage content
  4. Analysis    — Claude extracts title, concept_count, summary
  → Result: note.status = "ready"

Stage 2 (cross-note, OpenAI + Claude connector):
  5. Embedding   — OpenAI generates 1536-dim vector
  6. Connection  — 2-phase semantic connection detection
  7. Clustering  — assign to nearest topic cluster
  8. Threshold   — check if cluster is article-ready → auto-generate draft
  → Result: note has embedding + connections + cluster membership

Stage 1 runs immediately on note creation or "reanalyze".
Stage 2 runs automatically in the background for all "ready" notes without embeddings.
"""
import asyncio
import logging

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════

async def process_note(note_id: str):
    """Stage 1 only — for new text notes. Called from queue worker."""
    try:
        await _process_stage1(note_id)
    except Exception as exc:
        logger.error(f"process_note (stage1) failed for {note_id}: {exc}")


async def process_upload(note_id: str, content: bytes | None, filename: str | None, content_type: str | None):
    """Stage 1 for file/URL uploads."""
    try:
        await _process_upload_stage1(note_id, content, filename, content_type)
    except Exception as exc:
        logger.error(f"process_upload (stage1) failed for {note_id}: {exc}")


async def process_linking(note_id: str):
    """Stage 2 only — embedding + connections + clustering.
    Called by background linker worker."""
    try:
        await _process_stage2(note_id)
    except Exception as exc:
        logger.error(f"process_linking (stage2) failed for {note_id}: {exc}")


# ═══════════════════════════════════════════════════
# Stage 1: Per-note Analysis (Claude)
# ═══════════════════════════════════════════════════

async def _process_stage1(note_id: str, skip_status_set: bool = False):
    """Clean → Filter → Claude Analysis → status='ready'"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select
    from datetime import datetime

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if not note:
            return

        try:
            if not skip_status_set:
                note.status = "processing"
                await db.commit()
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "processing", "step": "analyzing", "step_label": "AI 分析標籤與摘要中"})

            # Step 1: 清理 HTML/CSS、簡轉繁
            from app.services.ingestion.text_cleaner import clean_text, is_garbage
            text = clean_text(note.raw_content)
            note.raw_content = text

            # Step 2: 本地快速篩選垃圾
            garbage, reason = is_garbage(text)
            if garbage:
                note.processed_text = text
                note.summary = reason
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            # Step 3: Claude AI 分析（標題、摘要、標籤、概念數）
            is_junk = await _run_analysis(db, note, text)

            if is_junk:
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            # Stage 1 完成 → 標記為 ready
            note.status = "ready"
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

            await _notify({"type": "processing_complete", "note_id": str(note_id), "summary": note.summary})
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "analysis_done", "step_label": "分析完成，等待語意連結"})

        except Exception as exc:
            note.status = "error"
            note.error_message = str(exc)
            await db.commit()
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "error", "step": "error", "step_label": _error_label(exc)})
            raise


async def _process_upload_stage1(note_id: str, content: bytes | None, filename: str | None, content_type: str | None):
    """File/URL upload → ingest → Stage 1 analysis."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select
    from datetime import datetime

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if not note:
            return

        try:
            note.status = "processing"
            await db.commit()
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "processing", "step": "ingesting", "step_label": "讀取檔案內容中"})

            text = await _ingest(note, content, filename, content_type)
            from app.services.ingestion.text_cleaner import clean_text
            text = clean_text(text)
            note.raw_content = text
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "processing", "step": "analyzing", "step_label": "AI 分析標籤與摘要中"})

            is_junk = await _run_analysis(db, note, text)

            if is_junk:
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            note.status = "ready"
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

            await _notify({"type": "processing_complete", "note_id": str(note_id), "summary": note.summary})
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "analysis_done", "step_label": "分析完成，等待語意連結"})

        except Exception as exc:
            note.status = "error"
            note.error_message = str(exc)
            await db.commit()
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "error", "step": "error", "step_label": _error_label(exc)})
            raise


# ═══════════════════════════════════════════════════
# Stage 2: Cross-note Linking (OpenAI + Connections)
# ═══════════════════════════════════════════════════

async def _process_stage2(note_id: str, _retry: int = 0):
    """Embedding → Connection Detection → Clustering → Threshold → Draft
    每個步驟用獨立的 db session，減少 SQLite 鎖定時間。"""
    import asyncio
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select
    from datetime import datetime

    # 先檢查筆記狀態
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if not note or note.status != "ready":
            return

    try:
        # Step 5: OpenAI embedding（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "embedding", "step_label": "生成語意向量中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_embedding(db, note)
            await db.commit()

        # Step 6: 偵測與其他筆記的連結（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "connecting", "step_label": "偵測與其他筆記的關聯中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_connection_detection(db, note)
            await db.commit()

        # Step 7+8: 叢集歸類 + 門檻檢測（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "clustering", "step_label": "歸類主題中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_cluster_and_threshold(db, note)
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "linked", "step_label": "語意連結完成"})

    except Exception as exc:
        err_str = str(exc)
        if "database is locked" in err_str and _retry < 3:
            logger.warning(f"Stage 2 locked for {note_id}, retry {_retry + 1}/3...")
            await asyncio.sleep(3 + _retry * 2)
            return await _process_stage2(note_id, _retry + 1)

        logger.error(f"Stage 2 failed for {note_id}: {exc}")
        try:
            async with AsyncSessionLocal() as db2:
                r = await db2.execute(select(Note).where(Note.id == note_id))
                n = r.scalar_one_or_none()
                if n:
                    n.error_message = f"[linking] {exc}"
                    await db2.commit()
        except Exception:
            pass


# ═══════════════════════════════════════════════════
# Shared Internal Functions
# ═══════════════════════════════════════════════════

async def _ingest(note, content, filename, content_type) -> str:
    if note.source_type == "pdf":
        from app.services.ingestion.pdf_parser import extract_pdf_text
        return extract_pdf_text(content)
    elif note.source_type == "image":
        from app.services.ingestion.image_ocr import extract_image_text
        return await extract_image_text(content)
    elif note.source_type == "youtube":
        from app.services.ingestion.youtube import extract_youtube_transcript
        return await extract_youtube_transcript(note.source_url)
    elif note.source_type == "podcast":
        from app.services.ingestion.podcast import transcribe_podcast
        return await transcribe_podcast(note.source_url)
    return note.raw_content


async def _run_analysis(db, note, text: str) -> bool:
    """回傳 True 代表是垃圾內容或 API 失敗，應跳過後續處理。
    API 失敗時會拋出 RuntimeError，讓上層設 status='error'。"""
    from app.services.ai.analyzer import analyze_note

    result = await analyze_note(text)

    # API 失敗 → 不要假裝分析成功
    if result.get("api_failed"):
        error_msg = result.get("api_error", "AI API unavailable")
        logger.warning(f"Analysis API failed for note {note.id[:8]}: {error_msg}")
        raise RuntimeError(f"AI 分析失敗：{error_msg}")

    # 垃圾偵測
    if result.get("is_junk"):
        note.processed_text = text
        note.summary = result.get("junk_reason") or "AI 判定為無效內容"
        note.word_count = len(text.split())
        await db.flush()
        return True

    note.processed_text = text
    note.title = result.get("title")
    note.summary = result["summary"]
    note.concept_count = result["concept_count"]
    note.abstract_weight = result["abstract_weight"]
    note.word_count = _count_words(text)

    await db.flush()
    return False


async def _run_embedding(db, note):
    from app.services.ai.embedder import generate_embedding

    embedding = await generate_embedding(note.processed_text or note.raw_content)
    if embedding:
        note.embedding = embedding
    await db.flush()


async def _run_connection_detection(db, note):
    from app.services.ai.connector import detect_connections

    if note.embedding is None:
        return
    await detect_connections(db, note)


async def _run_cluster_and_threshold(db, note):
    from app.services.ai.threshold import assign_cluster_and_check_threshold

    await assign_cluster_and_check_threshold(db, note)


def _error_label(exc: Exception) -> str:
    """根據錯誤類型回傳使用者看得懂的提示"""
    err = str(exc)
    if "credit balance" in err or "too low" in err:
        return "API 額度不足，請至 Anthropic 加值"
    if "api_key" in err.lower() or "authentication" in err.lower() or "401" in err:
        return "API 金鑰無效，請至設定頁更新"
    if "rate_limit" in err.lower() or "429" in err:
        return "API 請求過於頻繁，稍後自動重試"
    return "AI 分析失敗"


def _count_words(text: str) -> int:
    """中英文混合字數計算：中文按字，英文按詞"""
    import re
    chinese = len(re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]', text))
    latin = len(re.findall(r'\b[a-zA-Z]+\b', text))
    return chinese + latin


async def _notify(payload: dict):
    from app.services.notifications import notification_manager
    await notification_manager.broadcast(payload)
