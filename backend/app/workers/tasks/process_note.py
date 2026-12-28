"""
Note processing pipeline — two-stage architecture.

Stage 1 (per-note, Claude):
  1. Ingestion   — extract text from raw_content / file / URL
  2. Clean       — strip HTML/CSS, convert to Traditional Chinese
  3. Filter      — detect junk / garbage content
  4. Analysis    — Claude extracts title, concept_count, summary
  → Result: note.status = "ready"

Stage 2 (cross-note, OpenAI + Claude connector):
  5. Embedding   — OpenAI 或本機模型產生語意向量
  6. Connection  — 2-phase semantic connection detection
  7. Clustering  — assign to nearest topic cluster
  8. Threshold   — check if cluster is article-ready → auto-generate draft
  → Result: note has embedding + connections + cluster membership

Stage 1 runs when note is pending 且 text_cleaned=True（手動新建已於 API 內先 clean 入庫；reanalyze 須已清理）。
Stage 2 runs automatically: Stage 1 完成後會立刻排入該筆，並由背景 worker 依序處理其餘 ready 且無向量者。
"""
import asyncio
import logging

logger = logging.getLogger(__name__)

# 同一筆記避免並行 Stage 2（enqueue_linking 與 background worker 同時挑到）
_stage2_locks: dict[str, asyncio.Lock] = {}
_stage2_locks_registry = asyncio.Lock()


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


async def _note_lock(nid: str) -> asyncio.Lock:
    async with _stage2_locks_registry:
        if nid not in _stage2_locks:
            _stage2_locks[nid] = asyncio.Lock()
        return _stage2_locks[nid]


async def _drop_note_lock(nid: str) -> None:
    # 用完清掉這把鎖，避免 dict 隨處理過的筆記數只增不減吃記憶體（2026-07-11）。
    # 只在沒有其他協程正持有/等待時才移除（locked() 為 False），否則留給對方。
    async with _stage2_locks_registry:
        lk2 = _stage2_locks.get(nid)
        if lk2 is not None and not lk2.locked():
            _stage2_locks.pop(nid, None)


async def process_linking(note_id: str):
    """Stage 2 only — embedding + connections + clustering.
    Called by background linker worker 或 Stage 1 完成後的 enqueue_linking。"""
    nid = str(note_id)
    lk = await _note_lock(nid)
    async with lk:
        try:
            await _process_stage2(nid)
        except Exception as exc:
            logger.error(f"process_linking (stage2) failed for {nid}: {exc}")
    await _drop_note_lock(nid)


async def process_relink(note_id: str) -> dict:
    """連結重驗（relink worker）：只重做連結，不碰 embedding、不碰分群。

    reverify=True 先刪這篇身上未驗證的邊再召回補位；strict=True 讓 LLM 失敗往上拋，
    呼叫端（worker）決定重試或跳過；成功才蓋 linking_version。跟 Stage 2 共用同一把
    per-note 鎖，使用者同時按「重新連結」不會兩邊改同一篇。"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.services.ai.connector import LINKING_VERSION, detect_connections
    from app.services.ai.embedding_switch import engine_gate
    from app.services.token_tracker import token_tracker
    from sqlalchemy import select

    nid = str(note_id)
    lk = await _note_lock(nid)
    try:
        async with lk, engine_gate.shared():
            async with AsyncSessionLocal() as db:
                note = (await db.execute(select(Note).where(Note.id == nid))).scalar_one_or_none()
                if not note or note.status != "ready" or note.embedding is None:
                    return {"skipped": True}
                token_stats: dict = {}
                try:
                    stats = await detect_connections(
                        db, note, token_stats=token_stats, reverify=True, strict=True, notify=False,
                    )
                finally:
                    if token_stats:
                        token_tracker.record("connector", token_stats)
                note.linking_version = LINKING_VERSION
                await db.commit()
                return stats
    finally:
        await _drop_note_lock(nid)


# ═══════════════════════════════════════════════════
# Stage 1: Per-note Analysis (Claude)
# ═══════════════════════════════════════════════════

async def _process_stage1(note_id: str, skip_status_set: bool = False):
    """Clean → Filter → Claude Analysis → status='ready'"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.config import settings
    from sqlalchemy import select
    from datetime import datetime

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if not note:
            return

        if not note.text_cleaned:
            if note.status == "processing":
                note.status = "pending"
                note.error_message = "請先於筆記列表執行「清理文字」，再進行 AI 分析。"
                await db.commit()
                await _notify(
                    {
                        "type": "note_status_changed",
                        "note_id": str(note_id),
                        "status": "pending",
                        "step": "awaiting_text_clean",
                        "step_label": note.error_message or "待清理文字",
                    }
                )
            return

        try:
            # 先本地清理與垃圾篩選（不需 API）；未設定金鑰時仍應寫回乾淨正文
            from app.services.ingestion.text_cleaner import clean_text, is_garbage, content_hash
            text = clean_text(note.raw_content)
            note.raw_content = text
            note.content_hash = content_hash(text) or None
            await db.commit()
            await db.refresh(note)

            garbage, reason = is_garbage(text)
            if garbage:
                note.processed_text = text
                note.summary = reason
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            from app.config import ai_backend_available
            if not ai_backend_available():
                note.status = "pending"
                note.error_message = None
                await db.commit()
                return

            if not skip_status_set:
                note.status = "processing"
                await db.commit()
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "processing", "step": "analyzing", "step_label": "AI 分析標籤與摘要中"})

            is_junk = await _run_analysis(db, note, text)

            if is_junk:
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            # Stage 1 完成 → 標記為 linking_pending，等待 Stage 2 建立語意連結
            note.status = "linking_pending"
            note.error_message = None
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

            await _notify({"type": "processing_complete", "note_id": str(note_id), "summary": note.summary})
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "linking_pending", "step": "analysis_done", "step_label": "分析完成，等待語意連結"})

            from app.workers.queue_manager import enqueue_linking

            await enqueue_linking(str(note_id))

        except Exception as exc:
            msg = str(exc)
            if _is_quota_or_billing_error(msg):
                note.status = "pending"
                note.error_message = _quota_shelved_user_message(msg)
                await db.commit()
                await _notify(
                    {
                        "type": "note_status_changed",
                        "note_id": str(note_id),
                        "status": "pending",
                        "step": "shelved_quota",
                        "step_label": note.error_message or "API 額度不足，已擱置為未處理",
                    }
                )
            else:
                note.status = "error"
                note.error_message = _friendly_error_message(exc)
                await db.commit()
                await _notify(
                    {
                        "type": "note_status_changed",
                        "note_id": str(note_id),
                        "status": "error",
                        "step": "error",
                        "step_label": _error_label(exc),
                    }
                )
            raise


async def _process_upload_stage1(note_id: str, content: bytes | None, filename: str | None, content_type: str | None):
    """File/URL upload → ingest → Stage 1 analysis."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.config import settings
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
            from app.services.ingestion.text_cleaner import clean_text, content_hash
            text = clean_text(text)
            note.raw_content = text
            note.content_hash = content_hash(text) or None
            note.text_cleaned = True
            await db.commit()
            await db.refresh(note)

            from app.config import ai_backend_available
            if not ai_backend_available():
                note.status = "pending"
                note.error_message = None
                await db.commit()
                return

            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "processing", "step": "analyzing", "step_label": "AI 分析標籤與摘要中"})

            is_junk = await _run_analysis(db, note, text)

            if is_junk:
                note.status = "junk"
                note.updated_at = datetime.utcnow().isoformat()
                await db.commit()
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "junk", "step": "junk", "step_label": "已移至廢棄區"})
                return

            note.status = "linking_pending"
            note.error_message = None
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

            await _notify({"type": "processing_complete", "note_id": str(note_id), "summary": note.summary})
            await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "linking_pending", "step": "analysis_done", "step_label": "分析完成，等待語意連結"})

            from app.workers.queue_manager import enqueue_linking

            await enqueue_linking(str(note_id))

        except Exception as exc:
            msg = str(exc)
            if _is_quota_or_billing_error(msg):
                note.status = "pending"
                note.error_message = _quota_shelved_user_message(msg)
                await db.commit()
                await _notify(
                    {
                        "type": "note_status_changed",
                        "note_id": str(note_id),
                        "status": "pending",
                        "step": "shelved_quota",
                        "step_label": note.error_message or "API 額度不足，已擱置為未處理",
                    }
                )
            else:
                note.status = "error"
                note.error_message = _friendly_error_message(exc)
                await db.commit()
                await _notify(
                    {
                        "type": "note_status_changed",
                        "note_id": str(note_id),
                        "status": "error",
                        "step": "error",
                        "step_label": _error_label(exc),
                    }
                )
            raise


# ═══════════════════════════════════════════════════
# Stage 2: Cross-note Linking (OpenAI + Connections)
# ═══════════════════════════════════════════════════

async def _process_stage2(note_id: str):
    """整個 Stage 2 期間語意引擎不能換（向量維度會對不上），所以外面包一層共享閘門。"""
    from app.services.ai.embedding_switch import engine_gate
    async with engine_gate.shared():
        await _process_stage2_inner(note_id)


async def _process_stage2_inner(note_id: str):
    """Embedding → Connection Detection → Clustering → Threshold → Draft
    每個步驟用獨立的 db session，減少 SQLite 鎖定時間。"""
    import asyncio
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select
    from datetime import datetime

    # 先檢查筆記狀態：接受 linking_pending（正常流程）或 ready（舊版相容）
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if not note or note.status not in ("linking_pending", "ready"):
            return

    try:
        # Step 5: 語意向量（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "linking_pending", "step": "embedding", "step_label": "生成語意向量中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_embedding(db, note)
            await db.commit()

        # Step 5b: 近重複檢查（獨立 session）——最近鄰 ≥0.95 且正規化後一篇包含另一篇，
        # 短的標 duplicate 併進長的。新筆記較長時反過來把舊的降為重複，新的照常往下連結。
        # 這步失敗不擋連結（只記 warning）：連結是加值步驟，重複偵測更是。
        dup_outcome = None
        try:
            from app.services.dedup import resolve_near_duplicate
            async with AsyncSessionLocal() as db:
                result = await db.execute(select(Note).where(Note.id == note_id))
                note = result.scalar_one()
                dup_outcome = await resolve_near_duplicate(db, note)
                await db.commit()
        except Exception as exc:
            logger.warning("near-duplicate check skipped for %s: %s", note_id, exc)
        if dup_outcome:
            if dup_outcome["role"] == "duplicate":
                await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "duplicate", "step": "duplicate", "step_label": "與既有筆記重複，已併入"})
                return
            # 舊筆記被降為重複：通知前端更新那一張卡
            await _notify({"type": "note_status_changed", "note_id": str(dup_outcome["other_id"]), "status": "duplicate", "step": "duplicate", "step_label": "與新筆記重複，已併入"})

        # Step 6: 偵測與其他筆記的連結（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "linking_pending", "step": "connecting", "step_label": "偵測與其他筆記的關聯中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_connection_detection(db, note)
            await db.commit()

        # Step 7+8: 叢集歸類 + 門檻檢測（獨立 session）
        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "linking_pending", "step": "clustering", "step_label": "歸類主題中"})
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Note).where(Note.id == note_id))
            note = result.scalar_one()
            await _run_cluster_and_threshold(db, note)
            # Stage 2 全部完成 → 標記為 ready（使用者可見的最終狀態）
            note.status = "ready"
            note.updated_at = datetime.utcnow().isoformat()
            await db.commit()

        await _notify({"type": "note_status_changed", "note_id": str(note_id), "status": "ready", "step": "linked", "step_label": "語意連結完成"})

    except Exception as exc:
        # 舊 SQLite 時代的 "database is locked" retry 已移除：DB 是 PostgreSQL，不會發這個錯
        # （2026-07-11 死碼清理）。Stage 2 失敗改由 _pick_one_unlinked 冪等重撿。
        logger.error(f"Stage 2 failed for {note_id}: {exc}")
        try:
            async with AsyncSessionLocal() as db2:
                r = await db2.execute(select(Note).where(Note.id == note_id))
                n = r.scalar_one_or_none()
                if n:
                    n.error_message = f"[linking] {exc}"
                    # embedding 已完成（可搜尋）但連結/歸類這步失敗：標 ready 讓它離開 linking
                    # 佇列，否則會停在 linking_pending 被單一 linking worker 每輪重撿、餓死其他
                    # 筆記（連結是加值步驟，缺了不擋筆記可用；下次編輯/重新分析會再補）。
                    # embedding 都還沒有才保留 linking_pending，交給下輪冪等重試（多為暫時性）。
                    if n.embedding is not None and n.status == "linking_pending":
                        n.status = "ready"
                        n.updated_at = datetime.utcnow().isoformat()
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
    from app.services.token_tracker import token_tracker

    token_stats: dict = {}
    result = await analyze_note(text, token_stats=token_stats)
    if token_stats:
        token_tracker.record("analysis", token_stats)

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
    analyzer_title = (result.get("title") or "").strip()
    if analyzer_title:
        note.title = analyzer_title
    # analyzer 沒抽到 title 時保留建立時的 fallback（external_title）
    note.summary = result["summary"]
    note.concept_count = result["concept_count"]
    note.abstract_weight = result["abstract_weight"]
    note.word_count = _count_words(text)

    await db.flush()

    tag_names = result.get("tags") if isinstance(result.get("tags"), list) else []
    if tag_names:
        from app.services.note_tag_assign import assign_tag_names_to_note
        await assign_tag_names_to_note(db, str(note.id), tag_names)

    return False


async def _run_embedding(db, note):
    from app.services.ai.embedder import generate_embedding

    if note.embedding is not None:
        return

    # 用 AI 分析結果增強 embedding：標題+摘要+原文
    # 讓語意向量更精準地反映筆記的核心概念
    from app.services.ai.embedding_switch import embedding_text
    enriched_text = embedding_text(note.title, note.summary, note.processed_text, note.raw_content)

    embedding = await generate_embedding(enriched_text)
    if embedding:
        note.embedding = embedding
    await db.flush()


async def _run_connection_detection(db, note):
    """Stage 2 連結：失敗往上拋（strict），不蓋版本戳，之後由 relink worker 補跑。"""
    from app.services.ai.connector import LINKING_VERSION, detect_connections
    from app.services.token_tracker import token_tracker

    if note.embedding is None:
        return
    token_stats: dict = {}
    try:
        await detect_connections(db, note, token_stats=token_stats, strict=True)
    finally:
        if token_stats:
            token_tracker.record("connector", token_stats)
    note.linking_version = LINKING_VERSION


async def _run_cluster_and_threshold(db, note):
    """舊質心叢集（TopicCluster）歸群。只有舊草稿路徑（legacy_draft_auto_trigger）還開著才做。

    連結層重做第 4 步（2026-11-09）：文章、地圖都走 Leiden，舊叢集只剩舊草稿路徑在讀；
    那條關掉後還替每則新筆記算質心、建叢集，純屬白工（每則一次全叢集向量搜尋）。
    先用既有開關擋，threshold.py 等穩定後再刪。狀態機不變：呼叫端照樣把筆記標成 ready。"""
    from app.config import settings
    if not settings.legacy_draft_auto_trigger:
        return
    from app.services.ai.threshold import assign_cluster_and_check_threshold

    await assign_cluster_and_check_threshold(db, note)


def _is_quota_or_billing_error(message: str) -> bool:
    """Anthropic / OpenAI 帳務、餘額、額度、速率類錯誤（非內容問題）— 應擱置為 pending 而非 error。

    這些都是暫時性系統狀態（訂閱用量耗盡會在 resets_at 後恢復、429 過幾分鐘自己好、
    402 需使用者加值），擱置為 pending 讓熔斷器暫停佇列、冷卻後自動重撿，
    比逐筆標成永久 error（沒有任何 worker 會重撿）正確。"""
    m = message.lower()
    # 訂閱用量耗盡（five_hour cap 等）：ClaudeUsageLimitError 的訊息是「用量已達上限」，
    # 不含 429/rate_limit 底線寫法，過去在這裡漏接導致整條佇列被標 error（2026-07-11 修）。
    if any(k in m for k in ("用量已達上限", "out of extra usage", "usage limit", "usage_limit")):
        return True
    # 速率限制：暫時性，擱置後重試（前台文案本來就承諾「稍後自動重試」，這裡讓它成真）。
    if "429" in m or "rate_limit" in m or "rate limit" in m:
        return True
    if "402" in m or "payment required" in m:
        return True
    if "credit balance" in m or "too low" in m:
        return True
    if "insufficient_quota" in m or "insufficient funds" in m:
        return True
    if "billing_hard_limit" in m or "exceeded your current quota" in m:
        return True
    if "overdue" in m and "invoice" in m:
        return True
    return False


def _quota_shelved_user_message(exc_str: str) -> str:
    low = exc_str.lower()
    if any(k in low for k in ("用量已達上限", "out of extra usage", "usage limit", "usage_limit")):
        return "Claude 訂閱用量已達上限，已將此筆擱置為「未處理」。用量重置後系統會自動重新分析，不需手動處理。"
    if "429" in low or "rate_limit" in low or "rate limit" in low:
        return "API 請求過於頻繁（rate limit），已將此筆擱置為「未處理」。系統會在冷卻後自動重試。"
    if "insufficient_quota" in low or (
        "openai" in low and ("quota" in low or "billing" in low or "insufficient" in low)
    ):
        return "OpenAI API 額度或帳單不足，已將此筆擱置為「未處理」。請至 OpenAI 帳戶加值或檢查方案後，再按重新分析。"
    if (
        "anthropic" in low
        or "claude" in low
        or "credit balance" in low
        or "too low" in low
        or "402" in exc_str
    ):
        return "Anthropic（Claude）API 額度或帳戶餘額不足，已將此筆擱置為「未處理」。請至 Anthropic 控制台加值後，再按重新分析。"
    return "API 額度或帳單不足，已將此筆擱置為「未處理」。請至相關服務商加值後，再按重新分析。"


def _friendly_error_message(exc: Exception) -> str:
    """
    將原始 exception 轉換成使用者可理解的錯誤說明。
    同時用於 note.error_message（儲存至 DB）和 _error_label（WS 通知）。
    """
    err = str(exc)
    low = err.lower()

    # Claude Agent SDK / CLI 無法啟動（本機 CLI 未安裝或未登入）
    if "failed to start claude code" in low or "claude code sdk returned error" in low:
        return (
            "Claude CLI 無法啟動。請確認已安裝（npm install -g @anthropic-ai/claude-code）"
            "並執行 claude login 完成認證。"
        )

    # Claude Agent SDK 傳回 is_error=True 但有具體訊息
    if "claude code sdk returned error" in low:
        detail = err.split(":", 1)[-1].strip()
        return f"Claude 回傳錯誤：{detail or '未知原因'}"

    # Anthropic / API 帳務
    if "credit balance" in err or "too low" in err:
        return "Anthropic API 額度不足，請至 Anthropic Console 加值後重新分析。"
    if "api_key" in low or "authentication" in low or "401" in err:
        return "API 金鑰無效或未設定，請至設定頁更新。"

    # 速率限制
    if "rate_limit" in low or "429" in err:
        return "API 請求過於頻繁（rate limit），稍後系統會自動重試。"

    # 模型不存在
    if "404" in err and ("not_found" in low or "model" in low):
        return (
            "指定的模型已下架或無權限。"
            "請至設定頁將模型改為目前有效型號（如 claude-haiku-4-5-20251001）。"
        )

    # 網路 / 逾時
    if "timeout" in low or "timed out" in low or "connection" in low or "econnrefused" in low:
        return "連線後端或 AI 服務逾時，請確認網路後重試。"

    # JSON 解析失敗
    if "json" in low and ("parse" in low or "decode" in low or "invalid" in low):
        return "AI 回傳內容無法解析（非標準 JSON），已記錄。可嘗試重新分析。"

    # 其他：保留原始訊息但截短，並附上類型
    exc_type = type(exc).__name__
    snippet = err[:200].strip()
    return f"分析失敗（{exc_type}）：{snippet}"


def _error_label(exc: Exception) -> str:
    """回傳 WS 通知用的簡短步驟標籤（≤ 30 字）。"""
    err = str(exc)
    low = err.lower()
    if "failed to start claude code" in low or "claude code sdk returned error" in low:
        return "Claude CLI 無法啟動，請執行 claude login"
    if "credit balance" in err or "too low" in err:
        return "API 額度不足，請至 Anthropic 加值"
    if "api_key" in low or "authentication" in low or "401" in err:
        return "API 金鑰無效，請至設定頁更新"
    if "rate_limit" in low or "429" in err:
        return "API 請求過於頻繁，稍後自動重試"
    if "404" in err and ("not_found" in low or "model" in low):
        return "模型已下架，請至設定頁更新模型"
    if "timeout" in low or "timed out" in low:
        return "連線逾時，請重試"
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
