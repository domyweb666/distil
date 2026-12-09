import math
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.session import get_db
from app.models.note import Note
from app.models.tag import NoteTag, Tag
from app.services.note_trigram_index import remove_note_trigrams
from app.schemas.note import (
    NoteCreate,
    NoteBulkCreate,
    NoteBulkCreateResponse,
    NoteOut,
    NoteList,
    NoteUpdate,
    ReanalyzeBulkBody,
    ReanalyzeBulkResponse,
    NormalizeTextBulkBody,
    ReanalyzeNoteResponse,
)
from app.config import settings as app_settings, ai_backend_available
import asyncio
from datetime import datetime
from app.workers.tasks.process_note import process_note

router = APIRouter()


async def _tag_names_for_note_ids(db: AsyncSession, note_ids: list) -> dict[str, list[str]]:
    if not note_ids:
        return {}
    result = await db.execute(
        select(NoteTag.note_id, Tag.name)
        .join(Tag, NoteTag.tag_id == Tag.id)
        .where(NoteTag.note_id.in_(note_ids))
        .order_by(Tag.name)
    )
    out: dict[str, list[str]] = {}
    for nid, name in result.all():
        out.setdefault(str(nid), []).append(name)
    return out


def _apply_list_filters(
    q,
    status: str | None,
    tag_name: str | None,
    tag_id: str | None,
    exclude_status: str | None = None,
):
    if status:
        q = q.where(Note.status == status)
    if exclude_status and str(exclude_status).strip():
        q = q.where(Note.status != str(exclude_status).strip())
    if tag_id and str(tag_id).strip():
        tid = str(tag_id).strip()
        tagged = select(NoteTag.note_id).where(NoteTag.tag_id == tid)
        q = q.where(Note.id.in_(tagged))
    elif tag_name and tag_name.strip():
        tn = tag_name.strip()
        tagged = select(NoteTag.note_id).join(Tag, NoteTag.tag_id == Tag.id).where(Tag.name == tn)
        q = q.where(Note.id.in_(tagged))
    return q


@router.post("", response_model=NoteOut, status_code=201)
async def create_note(payload: NoteCreate, db: AsyncSession = Depends(get_db)):
    """建立筆記：先以與「清理文字」相同的規則正規化（去 HTML/CSS、簡轉繁等），
    僅將整理後的正文寫入資料庫並標記 text_cleaned，再交由背景 worker 做 Stage 1。"""
    from app.services.ingestion.ingest import ingest_note

    raw_text = payload.raw_content.strip()

    if raw_text.startswith("http") and " " not in raw_text:
        raise HTTPException(status_code=400, detail="系統判斷這只是單一網址，已擋截儲存")

    # 走統一匯入層：清洗 + content_hash 去重 + 一致的 word_count。
    # 手動建立屬刻意輸入，run_garbage_check=False（保留短句），但空/重複仍回硬錯誤。
    outcome = await ingest_note(
        db,
        raw_content=raw_text,
        source_type=payload.source_type,
        source_url=payload.source_url,
        title=payload.external_title,
        already_clean=False,
        run_garbage_check=False,
        dedup=True,
        dedup_by_url=False,  # 手動建立：同網址不同段落是合法新內容，只靠 content_hash 去重
    )
    if outcome.status == "skipped":
        raise HTTPException(status_code=400, detail="清理後正文為空，請輸入有效內容")
    if outcome.status == "duplicate":
        raise HTTPException(status_code=409, detail="資料庫內已存在完全相同的文字 (自動去重)")

    await db.commit()

    result = await db.execute(select(Note).where(Note.id == outcome.note_id))
    return _to_note_out(result.scalar_one())


@router.post("/bulk", response_model=NoteBulkCreateResponse, status_code=200)
async def create_notes_bulk(body: NoteBulkCreate, db: AsyncSession = Depends(get_db)):
    """批次建立筆記：給 Chrome 剪藏外掛的離線佇列一次沖出用。
    每則獨立走 ingest_note（與單筆建立同規則：清洗＋content_hash 去重、保留短句），
    逐則 commit 使批內重複也能被後一則偵測到；單則失敗不影響其餘。"""
    from app.services.ingestion.ingest import ingest_note

    created = duplicate = skipped = 0

    for item in body.items:
        raw_text = (item.raw_content or "").strip()
        # 單一裸網址不入庫（與單筆端點一致），歸為 skipped
        if not raw_text or (raw_text.startswith("http") and " " not in raw_text):
            skipped += 1
            continue
        try:
            outcome = await ingest_note(
                db,
                raw_content=raw_text,
                source_type=item.source_type,
                source_url=item.source_url,
                title=item.external_title,
                already_clean=False,
                run_garbage_check=False,
                dedup=True,
                dedup_by_url=False,
            )
            if outcome.status == "created":
                await db.commit()
                created += 1
            elif outcome.status == "duplicate":
                await db.rollback()
                duplicate += 1
            else:
                await db.rollback()
                skipped += 1
        except Exception:
            await db.rollback()
            skipped += 1

    return NoteBulkCreateResponse(
        total=len(body.items), created=created, duplicate=duplicate, skipped=skipped
    )


@router.get("", response_model=NoteList)
async def list_notes(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=500),
    status: str | None = Query(None),  # pending | processing | ready | error
    tag: str | None = Query(None, description="依標籤名稱篩選（精確比對）"),
    tag_id: str | None = Query(None, description="依標籤 ID 篩選（優先於 tag 名稱）"),
    exclude_status: str | None = Query(
        None,
        description="排除此狀態（例如 error＝不列出分析失敗），與 status 並用時兩者皆生效",
    ),
    include_tags: bool = Query(False, description="是否一併回傳每筆筆記的標籤名稱列表"),
    connectivity: str | None = Query(
        None,
        description="連結度篩選：isolated＝孤島（已分析但 0 連結）、hub＝樞紐（依連結數排序）",
    ),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * size
    q = select(Note)
    q = _apply_list_filters(q, status, tag, tag_id, exclude_status)

    # 連結度篩選（孤島/樞紐）：把原本埋在知識圖譜裡的診斷視角改成清單篩選
    from app.models.connection import Connection as _Conn
    from sqlalchemy import exists as _exists
    order_clause = Note.updated_at.desc()
    if connectivity in ("isolated", "hub"):
        conn_exists = _exists().where(
            (_Conn.source_note_id == Note.id) | (_Conn.target_note_id == Note.id)
        )
        if connectivity == "isolated":
            # 只算「已分析完卻仍 0 連結」的筆記；pending/processing 只是還沒分析，不算孤島
            q = q.where(~conn_exists).where(Note.status.in_(["ready", "linking_pending"]))
        else:  # hub：依連結數由多到少
            deg = (
                select(func.count()).select_from(_Conn)
                .where((_Conn.source_note_id == Note.id) | (_Conn.target_note_id == Note.id))
                .scalar_subquery()
            )
            q = q.where(conn_exists)
            order_clause = deg.desc()

    total_q = select(func.count()).select_from(q.subquery())
    total = (await db.execute(total_q)).scalar_one()

    q = q.order_by(order_clause).offset(offset).limit(size)
    notes = (await db.execute(q)).scalars().all()

    note_ids = [n.id for n in notes]
    conn_counts = await _connection_counts(db, note_ids)

    tag_map: dict[str, list[str]] = {}
    if include_tags and note_ids:
        tag_map = await _tag_names_for_note_ids(db, note_ids)

    return NoteList(
        items=[
            _to_note_out(
                n,
                conn_counts.get(n.id, 0),
                tag_names=tag_map.get(str(n.id)) if include_tags else None,
                preview=True,
            )
            for n in notes
        ],
        total=total,
        page=page,
        size=size,
    )


@router.get("/stats")
async def get_notes_stats(db: AsyncSession = Depends(get_db)):
    """Return note counts by status and estimated queue time."""
    counts = {}
    for status in ["pending", "processing", "linking_pending", "ready", "error", "junk", "duplicate"]:
        count = (
            await db.execute(
                select(func.count()).select_from(Note).where(Note.status == status)
            )
        ).scalar_one()
        counts[status] = count

    pending_awaits_clean = (
        await db.execute(
            select(func.count()).select_from(Note).where(
                Note.status == "pending",
                Note.text_cleaned.is_(False),
            )
        )
    ).scalar_one()
    pending_ready_analysis = (
        await db.execute(
            select(func.count()).select_from(Note).where(
                Note.status == "pending",
                Note.text_cleaned.is_(True),
            )
        )
    ).scalar_one()

    queued = counts["pending"] + counts["processing"] + counts.get("linking_pending", 0)
    queued_for_analysis = pending_ready_analysis + counts["processing"]
    from app.workers.queue_manager import ANALYSIS_CONCURRENCY
    from app.workers import analysis_circuit
    # 單筆 Stage 1 粗估 ~30s；並行數見 ANALYSIS_CONCURRENCY（仍受 API 限速、熔斷影響）
    estimated_seconds = (
        math.ceil(queued_for_analysis * 30 / max(1, ANALYSIS_CONCURRENCY))
        if queued_for_analysis
        else 0
    )

    # 語意連結統計
    ready_unlinked = (await db.execute(
        select(func.count()).select_from(Note)
        .where(Note.status == "ready")
        .where(Note.embedding.is_(None))
    )).scalar_one()

    ready_linked = (await db.execute(
        select(func.count()).select_from(Note)
        .where(Note.status == "ready")
        .where(Note.embedding.isnot(None))
    )).scalar_one()

    # 連結重驗進度：linking_version 落後的 ready 筆記數（relink worker 會低優先補跑）
    from app.services.ai.connector import LINKING_VERSION
    relink_pending = (await db.execute(
        select(func.count()).select_from(Note)
        .where(Note.status == "ready")
        .where(Note.embedding.isnot(None))
        .where(func.coalesce(Note.linking_version, 0) < LINKING_VERSION)
    )).scalar_one()

    from app.services.ai import embedder

    emb_paused = embedder.embedding_service_paused()
    emb_reason = embedder.embedding_pause_reason() if emb_paused else ""

    return {
        "pending": counts["pending"],
        "pending_awaits_text_clean": pending_awaits_clean,
        "pending_ready_for_analysis": pending_ready_analysis,
        "processing": counts["processing"] + counts.get("linking_pending", 0),
        "linking_pending": counts.get("linking_pending", 0),
        "ready": counts["ready"],
        "error": counts["error"],
        "junk": counts["junk"],
        "duplicate": counts["duplicate"],
        "total": sum(counts.values()),
        "estimated_seconds": estimated_seconds,
        "analysis_parallelism": ANALYSIS_CONCURRENCY,
        "analysis_circuit_open": analysis_circuit.is_open(),
        "analysis_circuit_seconds_remaining": int(analysis_circuit.seconds_remaining()),
        "relink_pending": relink_pending,
        "openai_embedding_paused": emb_paused,
        "openai_embedding_pause_reason": emb_reason or None,
        "ready_unlinked": ready_unlinked,
        "ready_linked": ready_linked,
    }


@router.post("/normalize-text-bulk", status_code=200)
async def normalize_text_bulk(body: NormalizeTextBulkBody, db: AsyncSession = Depends(get_db)):
    """批量清理正文：HTML/CSS 實體與樣式、簡轉繁。純本地運算，不計 AI 費用。"""
    from app.services.ingestion.text_cleaner import clean_text

    lim = max(1, min(body.limit, 10_000))
    q = select(Note)
    if body.note_ids:
        q = q.where(Note.id.in_(body.note_ids))
    elif body.only_status is not None:
        q = q.where(Note.status == body.only_status)
    q = q.limit(lim)
    result = await db.execute(q)
    notes = result.scalars().all()
    from app.services.ingestion.text_cleaner import content_hash as _content_hash
    updated = 0
    for note in notes:
        new_text = clean_text(note.raw_content)
        if new_text != note.raw_content:
            note.raw_content = new_text
            note.word_count = len(new_text)
            note.updated_at = datetime.utcnow().isoformat()
            # 正文被清洗改寫 → 同步重算去重指紋，否則之後重匯入原內容會被誤殺（2026-07-11）
            note.content_hash = _content_hash(new_text) or None
            updated += 1
        note.text_cleaned = True
    await db.commit()
    return {"updated": updated, "scanned": len(notes), "marked_text_cleaned": len(notes)}


@router.post("/reanalyze-bulk", response_model=ReanalyzeBulkResponse, status_code=200)
async def reanalyze_notes_bulk(body: ReanalyzeBulkBody, db: AsyncSession = Depends(get_db)):
    """批量重置並重新排入 AI 分析佇列。預設只含待重跑狀態，不含已完成／廢棄。"""
    from sqlalchemy import update

    if body.note_ids:
        target_ids = list(body.note_ids)
    elif body.scope == "all":
        rows = await db.execute(select(Note.id))
        target_ids = [str(r[0]) for r in rows.all()]
    elif body.scope == "non_pending":
        rows = await db.execute(select(Note.id).where(Note.status != "pending"))
        target_ids = [str(r[0]) for r in rows.all()]
    else:
        # retry_eligible（預設）與未知 scope：僅未處理、分析失敗、處理中
        rows = await db.execute(
            select(Note.id).where(Note.status.in_(("pending", "error", "processing")))
        )
        target_ids = [str(r[0]) for r in rows.all()]

    analysis_queued = ai_backend_available()
    if not target_ids:
        return ReanalyzeBulkResponse(reset=0, queued=0, analysis_queued=analysis_queued)

    eligible = (
        await db.execute(
            select(Note.id).where(Note.id.in_(target_ids)).where(Note.text_cleaned.is_(True))
        )
    ).scalars().all()
    target_ids = [str(x) for x in eligible]
    if not target_ids:
        return ReanalyzeBulkResponse(reset=0, queued=0, analysis_queued=analysis_queued)

    await db.execute(
        update(Note).where(Note.id.in_(target_ids)).values(
            status="pending",
            title=None,
            summary=None,
            processed_text=None,
            concept_count=0,
            abstract_weight=0.0,
            error_message=None,
        )
    )
    await db.commit()
    n = len(target_ids)
    # 不再對每筆 asyncio.create_task(enqueue)：改由背景 worker 依序從 pending 取件，
    # 避免模型／金鑰錯誤時瞬間建立上萬並行任務、筆筆標成 error。
    return ReanalyzeBulkResponse(reset=n, queued=n if analysis_queued else 0, analysis_queued=analysis_queued)


@router.get("/{note_id}", response_model=NoteOut)
async def get_note(note_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    # 詳情頁頂端顯示「連結 N 則」：要跟清單同一套算法，不能吃預設 0
    conn_counts = await _connection_counts(db, [note.id])
    return _to_note_out(note, conn_counts.get(note.id, 0))


@router.patch("/{note_id}", response_model=NoteOut)
async def update_note(note_id: str, payload: NoteUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    if payload.raw_content is not None:
        content_changed = (payload.raw_content != note.raw_content)
        note.raw_content = payload.raw_content
        from datetime import datetime
        note.word_count = len(payload.raw_content)
        note.updated_at = datetime.utcnow().isoformat()
        # 重算去重指紋：否則 content_hash 停在入庫當下，日後重匯入這份新內容會被
        # 誤判 duplicate 而靜默丟棄（資料無聲流失，2026-07-11 修）。
        from app.services.ingestion.text_cleaner import content_hash as _content_hash
        note.content_hash = _content_hash(payload.raw_content) or None

        # 內容有變更 → 清除舊 embedding，背景 worker 會自動重新連結
        if content_changed and note.embedding is not None:
            note.embedding = None
            from sqlalchemy import delete as sql_delete
            from app.models.connection import Connection
            await db.execute(sql_delete(Connection).where(
                (Connection.source_note_id == note.id) | (Connection.target_note_id == note.id)
            ))

    await db.commit()
    result2 = await db.execute(select(Note).where(Note.id == note.id))
    note = result2.scalar_one()
    conn_counts = await _connection_counts(db, [note.id])
    return _to_note_out(note, conn_counts.get(note.id, 0))


@router.post("/{note_id}/normalize-text", response_model=NoteOut)
async def normalize_note_text(note_id: str, db: AsyncSession = Depends(get_db)):
    """單筆清理正文（免費、無 LLM）。"""
    from app.services.ingestion.text_cleaner import clean_text

    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    new_text = clean_text(note.raw_content)
    if new_text != note.raw_content:
        note.raw_content = new_text
        note.word_count = len(new_text)
        note.updated_at = datetime.utcnow().isoformat()
    note.text_cleaned = True
    await db.commit()
    result2 = await db.execute(select(Note).where(Note.id == note_id))
    conn_counts = await _connection_counts(db, [note_id])
    return _to_note_out(result2.scalar_one(), conn_counts.get(note_id, 0))


@router.post("/{note_id}/reanalyze", response_model=ReanalyzeNoteResponse)
async def reanalyze_note(note_id: str, db: AsyncSession = Depends(get_db)):
    """重置單筆筆記為 pending，立刻通知佇列重新分析"""
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    if not note.text_cleaned:
        raise HTTPException(
            status_code=400,
            detail="請先使用「清理文字」處理正文後，才能重新進行 AI 分析。",
        )
    # 只清除 Stage 1 分析結果（保留 embedding 和連結，不需重花 OpenAI 費用）
    note.status = "pending"
    note.title = None
    note.summary = None
    note.processed_text = None
    note.concept_count = 0
    note.abstract_weight = 0.0
    note.error_message = None
    # 被標為重複的筆記重新分析＝要求重新判定：先解除指向，Stage 2 仍是近重複就會再併回去
    note.duplicate_of = None
    await db.commit()
    analysis_queued = ai_backend_available()
    if analysis_queued:
        from app.workers.queue_manager import enqueue
        await enqueue(str(note.id))
    result2 = await db.execute(select(Note).where(Note.id == note.id))
    conn_counts = await _connection_counts(db, [note.id])
    base = _to_note_out(result2.scalar_one(), conn_counts.get(note.id, 0))
    return ReanalyzeNoteResponse(**base.model_dump(), analysis_queued=analysis_queued)


@router.post("/{note_id}/relink")
async def relink_note(note_id: str, db: AsyncSession = Depends(get_db)):
    """手動觸發 Stage 2：清除舊 embedding + 連結，由背景 worker 重新連結"""
    from sqlalchemy import delete as sql_delete
    from app.models.connection import Connection

    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    if note.status != "ready":
        raise HTTPException(status_code=400, detail="只有分析完成的筆記才能重新連結")

    # 清除舊的 embedding 和連結；版本戳也清掉，Stage 2 若失敗會由 relink worker 補跑
    note.embedding = None
    note.linking_version = None
    await db.execute(sql_delete(Connection).where(
        (Connection.source_note_id == note.id) | (Connection.target_note_id == note.id)
    ))
    await db.commit()

    # 背景 linking worker 會自動偵測 ready + 無 embedding 的筆記
    # 也可以手動立刻觸發
    from app.workers.queue_manager import enqueue_linking
    await enqueue_linking(str(note.id))

    return {"status": "queued", "note_id": note_id}


@router.delete("/{note_id}", status_code=204)
async def delete_note(note_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import delete as sql_delete, text
    from app.models.connection import Connection
    from app.models.cluster import TopicClusterNote

    # 先確認筆記存在
    result = await db.execute(select(Note.id).where(Note.id == note_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Note not found")

    # 全部用原生 SQL 刪除，避免 ORM cascade 觸發多餘查詢
    await db.execute(sql_delete(Connection).where(
        (Connection.source_note_id == note_id) | (Connection.target_note_id == note_id)
    ))
    await db.execute(sql_delete(TopicClusterNote).where(TopicClusterNote.note_id == note_id))
    # 清除可能殘留的舊標籤關聯
    await db.execute(text("DELETE FROM note_tags WHERE note_id = :nid"), {"nid": note_id})
    # 被併進這篇的近重複筆記還原成一般筆記，內容不跟著消失
    await db.execute(text(
        "UPDATE notes SET status = 'ready', duplicate_of = NULL WHERE duplicate_of = :nid"
    ), {"nid": note_id})
    # sql_delete 繞過 ORM 事件，trigram 側表要自己清
    await remove_note_trigrams(db, note_id)
    await db.execute(sql_delete(Note).where(Note.id == note_id))
    await db.commit()


@router.get("/{note_id}/connections")
async def get_note_connections(note_id: str, db: AsyncSession = Depends(get_db)):
    """回傳與此筆記有語意連結的其他筆記（backlinks）"""
    from app.models.connection import Connection

    # 同時抓「此筆記為來源」和「此筆記為目標」的連結
    result = await db.execute(
        select(Connection, Note).join(
            Note,
            (Note.id == Connection.target_note_id) | (Note.id == Connection.source_note_id)
        ).where(
            ((Connection.source_note_id == str(note_id)) & (Note.id == Connection.target_note_id)) |
            ((Connection.target_note_id == str(note_id)) & (Note.id == Connection.source_note_id))
        ).order_by(Connection.strength.desc())
        .limit(20)
    )
    rows = result.all()

    return [
        {
            "note": _to_note_out(row.Note),
            "connection_type": row.Connection.connection_type,
            "strength": row.Connection.strength,
            "explanation": row.Connection.explanation,
        }
        for row in rows
    ]


# ── 筆記詳情：長在哪個子題、被哪些文章用到（唯讀）────────────────────
# 位置與 leiden.py 同一套：leiden_assignments 認當下地圖；文章用 drafts.meta.note_ids 反查。
_NOTE_PLACE_SQL = """
SELECT la.domain_idx, la.subtopic_idx, dc.name, sc.name
FROM leiden_assignments la
LEFT JOIN leiden_communities dc ON dc.level = 'domain' AND dc.idx = la.domain_idx
LEFT JOIN leiden_communities sc
       ON sc.level = 'subtopic' AND sc.domain_idx = la.domain_idx AND sc.idx = la.subtopic_idx
WHERE la.note_id = :nid
LIMIT 1
"""

_NOTE_DRAFTS_SQL = """
SELECT d.id, d.title, d.draft_type, d.created_at
FROM drafts d
WHERE d.meta IS NOT NULL AND json_type(d.meta, '$.note_ids') = 'array'
  AND d.status NOT IN ('pending', 'archived')
  AND EXISTS (SELECT 1 FROM json_each(d.meta, '$.note_ids') je WHERE je.value = :nid)
ORDER BY d.created_at DESC
LIMIT 50
"""


def build_note_usage(place: tuple | None, draft_rows: list[tuple]) -> dict:
    """SQL 結果 → usage 回傳格式（純函式，供測試）。

    place: (domain_idx, subtopic_idx, domain_name, subtopic_name) 或 None（還沒進地圖）。
    名稱空白時補「領域 N／子題 N」，跟 /leiden/map 一致。"""
    domain = subtopic = None
    if place is not None:
        d_idx, s_idx, d_name, s_name = place
        if d_idx is not None:
            domain = {"idx": int(d_idx), "name": (d_name or "").strip() or f"領域 {int(d_idx)}"}
            if s_idx is not None:
                subtopic = {"idx": int(s_idx), "name": (s_name or "").strip() or f"子題 {int(s_idx)}"}
    seen: set[str] = set()
    drafts = []
    for did, title, dtype, created_at in draft_rows:
        did = str(did)
        if did in seen:
            continue
        seen.add(did)
        drafts.append({
            "id": did,
            "title": (title or "").strip() or "未命名文章",
            "draft_type": dtype,
            "created_at": created_at,
        })
    return {"domain": domain, "subtopic": subtopic, "drafts": drafts}


@router.get("/{note_id}/usage")
async def get_note_usage(note_id: str, db: AsyncSession = Depends(get_db)):
    """這則筆記長在哪個領域／子題、被哪些文章用到。唯讀，不呼叫 LLM。"""
    from sqlalchemy import text

    exists = (await db.execute(select(Note.id).where(Note.id == str(note_id)))).scalar()
    if not exists:
        raise HTTPException(status_code=404, detail="Note not found")
    place = (await db.execute(text(_NOTE_PLACE_SQL), {"nid": str(note_id)})).first()
    draft_rows = (await db.execute(text(_NOTE_DRAFTS_SQL), {"nid": str(note_id)})).all()
    return build_note_usage(
        tuple(place) if place is not None else None,
        [tuple(r) for r in draft_rows],
    )


@router.delete("", status_code=204)
async def delete_notes_bulk(note_ids: list[str], db: AsyncSession = Depends(get_db)):
    """批量刪除多筆筆記"""
    from sqlalchemy import delete as sql_delete, update as sql_update
    from app.models.connection import Connection
    from app.models.cluster import TopicClusterNote
    from app.models.tag import NoteTag

    if not note_ids:
        return  # 空陣列直接返回：手刻 SQL 會組出 `IN ()` 語法錯誤 500（2026-07-11 修）
    if len(note_ids) > 10_000:
        raise HTTPException(status_code=413, detail="一次刪除的筆記數過多（上限 10000）")

    await db.execute(sql_delete(Connection).where(
        Connection.source_note_id.in_(note_ids) | Connection.target_note_id.in_(note_ids)
    ))
    await db.execute(sql_delete(TopicClusterNote).where(TopicClusterNote.note_id.in_(note_ids)))
    # 用 ORM 的 .in_() 取代手刻 f-string SQL（空陣列安全、也免手綁參數）
    await db.execute(sql_delete(NoteTag).where(NoteTag.note_id.in_(note_ids)))
    # 被併進這批的近重複筆記還原成一般筆記（本批同時被刪的那些，下一行就刪掉了）
    await db.execute(
        sql_update(Note).where(Note.duplicate_of.in_(note_ids)).values(status="ready", duplicate_of=None)
    )
    # sql_delete 繞過 ORM 事件，trigram 側表要自己清
    await remove_note_trigrams(db, note_ids)
    await db.execute(sql_delete(Note).where(Note.id.in_(note_ids)))
    await db.commit()


# 清單卡片只顯示前若干字，全文在點開 modal 時另走 GET /notes/{id}。
# 清單直接回全文會讓含 YouTube 轉錄等長筆記的一頁 payload 到 MB 級、且每次輪詢重傳（2026-07-11）。
_LIST_PREVIEW_CHARS = 300


async def _connection_counts(db: AsyncSession, note_ids: list[str]) -> dict[str, int]:
    """每則筆記的連結數（自己當 source 或 target 都算）。source / target 各一次 GROUP BY，避免逐筆 N+1。"""
    from app.models.connection import Connection
    counts: dict[str, int] = {}
    if not note_ids:
        return counts
    src_rows = await db.execute(
        select(Connection.source_note_id, func.count())
        .where(Connection.source_note_id.in_(note_ids))
        .group_by(Connection.source_note_id)
    )
    tgt_rows = await db.execute(
        select(Connection.target_note_id, func.count())
        .where(Connection.target_note_id.in_(note_ids))
        .group_by(Connection.target_note_id)
    )
    for nid, cnt in list(src_rows.all()) + list(tgt_rows.all()):
        counts[nid] = counts.get(nid, 0) + cnt
    return counts


def _to_note_out(
    note: Note,
    connection_count: int = 0,
    tag_names: list[str] | None = None,
    preview: bool = False,
) -> NoteOut:
    raw = note.raw_content or ""
    processed = note.processed_text
    if preview:
        raw = raw[:_LIST_PREVIEW_CHARS]
        if processed:
            processed = processed[:_LIST_PREVIEW_CHARS]
    return NoteOut(
        id=note.id,
        raw_content=raw,
        processed_text=processed,
        title=note.title,
        summary=note.summary,
        source_type=note.source_type,
        source_url=note.source_url,
        concept_count=note.concept_count,
        word_count=note.word_count,
        status=note.status,
        has_embedding=note.embedding is not None,
        connection_count=connection_count,
        error_message=note.error_message,
        duplicate_of=note.duplicate_of,
        text_cleaned=bool(note.text_cleaned),
        created_at=note.created_at,
        updated_at=note.updated_at,
        tag_names=tag_names,
    )
