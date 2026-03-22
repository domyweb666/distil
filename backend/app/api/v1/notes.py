import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteCreate, NoteOut, NoteList, NoteUpdate
import asyncio
from app.workers.tasks.process_note import process_note

router = APIRouter()


@router.post("", response_model=NoteOut, status_code=201)
async def create_note(payload: NoteCreate, db: AsyncSession = Depends(get_db)):
    note = Note(
        raw_content=payload.raw_content,
        source_type=payload.source_type,
        source_url=payload.source_url,
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)

    # 交給佇列管理器處理（限制並發，避免 API 過載）
    from app.workers.queue_manager import enqueue
    await enqueue(str(note.id))

    # Reload
    result = await db.execute(select(Note).where(Note.id == note.id))
    return _to_note_out(result.scalar_one())


@router.get("", response_model=NoteList)
async def list_notes(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=500),
    status: str | None = Query(None),  # pending | processing | ready | error
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * size
    q = select(Note)

    if status:
        q = q.where(Note.status == status)

    total_q = select(func.count()).select_from(q.subquery())
    total = (await db.execute(total_q)).scalar_one()

    q = q.order_by(Note.created_at.desc()).offset(offset).limit(size)
    notes = (await db.execute(q)).scalars().all()

    # 批量查詢每個筆記的連結數
    from app.models.connection import Connection
    note_ids = [n.id for n in notes]
    conn_counts: dict[str, int] = {}
    if note_ids:
        for nid in note_ids:
            count_q = select(func.count()).select_from(Connection).where(
                (Connection.source_note_id == nid) | (Connection.target_note_id == nid)
            )
            conn_counts[nid] = (await db.execute(count_q)).scalar_one()

    return NoteList(
        items=[_to_note_out(n, conn_counts.get(n.id, 0)) for n in notes],
        total=total,
        page=page,
        size=size,
    )


@router.get("/ids")
async def list_note_ids(
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """回傳符合篩選條件的所有筆記 ID（用於跨頁全選）"""
    q = select(Note.id)
    if status:
        q = q.where(Note.status == status)
    q = q.order_by(Note.created_at.desc())
    result = await db.execute(q)
    return {"ids": [str(row) for row in result.scalars().all()]}


@router.get("/stats")
async def get_notes_stats(db: AsyncSession = Depends(get_db)):
    """Return note counts by status and estimated queue time."""
    counts = {}
    for status in ["pending", "processing", "ready", "error", "junk"]:
        count = (
            await db.execute(
                select(func.count()).select_from(Note).where(Note.status == status)
            )
        ).scalar_one()
        counts[status] = count

    queued = counts["pending"] + counts["processing"]
    estimated_seconds = queued * 30  # ~30s per note

    # 語意連結統計
    ready_unlinked = (await db.execute(
        select(func.count()).select_from(Note)
        .where(Note.status == "ready")
        .where(Note.embedding_json.is_(None))
    )).scalar_one()

    ready_linked = (await db.execute(
        select(func.count()).select_from(Note)
        .where(Note.status == "ready")
        .where(Note.embedding_json.isnot(None))
    )).scalar_one()

    return {
        "pending": counts["pending"],
        "processing": counts["processing"],
        "ready": counts["ready"],
        "error": counts["error"],
        "junk": counts["junk"],
        "total": sum(counts.values()),
        "estimated_seconds": estimated_seconds,
        "ready_unlinked": ready_unlinked,
        "ready_linked": ready_linked,
    }


@router.get("/{note_id}", response_model=NoteOut)
async def get_note(note_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return _to_note_out(note)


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

        # 內容有變更 → 清除舊 embedding，背景 worker 會自動重新連結
        if content_changed and note.embedding_json is not None:
            note.embedding_json = None
            from sqlalchemy import delete as sql_delete
            from app.models.connection import Connection
            await db.execute(sql_delete(Connection).where(
                (Connection.source_note_id == note.id) | (Connection.target_note_id == note.id)
            ))

    await db.commit()
    result2 = await db.execute(select(Note).where(Note.id == note.id))
    return _to_note_out(result2.scalar_one())


@router.post("/{note_id}/reanalyze", response_model=NoteOut)
async def reanalyze_note(note_id: str, db: AsyncSession = Depends(get_db)):
    """重置單筆筆記為 pending，立刻通知佇列重新分析"""
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    # 只清除 Stage 1 分析結果（保留 embedding 和連結，不需重花 OpenAI 費用）
    note.status = "pending"
    note.title = None
    note.summary = None
    note.processed_text = None
    note.concept_count = 0
    note.abstract_weight = 0.0
    note.error_message = None
    await db.commit()
    # 立刻加入佇列（不等 polling）
    from app.workers.queue_manager import enqueue
    await enqueue(str(note.id))
    result2 = await db.execute(select(Note).where(Note.id == note.id))
    return _to_note_out(result2.scalar_one())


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

    # 清除舊的 embedding 和連結
    note.embedding_json = None
    await db.execute(sql_delete(Connection).where(
        (Connection.source_note_id == note.id) | (Connection.target_note_id == note.id)
    ))
    await db.commit()

    # 背景 linking worker 會自動偵測 ready + 無 embedding 的筆記
    # 也可以手動立刻觸發
    from app.workers.queue_manager import enqueue_linking
    await enqueue_linking(str(note.id))

    return {"status": "queued", "note_id": note_id}


@router.post("/reanalyze-bulk", status_code=200)
async def reanalyze_notes_bulk(note_ids: list[str], db: AsyncSession = Depends(get_db)):
    """批量重置多筆筆記為 pending（傳空陣列代表重置全部非 pending 筆記）"""
    from sqlalchemy import update

    if note_ids:
        target_ids = note_ids
    else:
        rows = await db.execute(
            select(Note.id).where(Note.status != "pending")
        )
        target_ids = [str(r[0]) for r in rows.all()]

    if not target_ids:
        return {"reset": 0}

    await db.execute(
        update(Note).where(Note.id.in_(target_ids)).values(
            status="pending",
            title=None,
            summary=None,
            processed_text=None,
            # 保留 embedding_json — 不需重花 OpenAI 費用
            concept_count=0,
            abstract_weight=0.0,
            error_message=None,
        )
    )
    await db.commit()
    return {"reset": len(target_ids)}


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


@router.delete("", status_code=204)
async def delete_notes_bulk(note_ids: list[str], db: AsyncSession = Depends(get_db)):
    """批量刪除多筆筆記"""
    from sqlalchemy import delete as sql_delete, text
    from app.models.connection import Connection
    from app.models.cluster import TopicClusterNote

    await db.execute(sql_delete(Connection).where(
        Connection.source_note_id.in_(note_ids) | Connection.target_note_id.in_(note_ids)
    ))
    await db.execute(sql_delete(TopicClusterNote).where(TopicClusterNote.note_id.in_(note_ids)))
    await db.execute(text(
        f"DELETE FROM note_tags WHERE note_id IN ({','.join(':id' + str(i) for i in range(len(note_ids)))})"
    ), {f"id{i}": nid for i, nid in enumerate(note_ids)})
    await db.execute(sql_delete(Note).where(Note.id.in_(note_ids)))
    await db.commit()


def _to_note_out(note: Note, connection_count: int = 0) -> NoteOut:
    return NoteOut(
        id=note.id,
        raw_content=note.raw_content,
        processed_text=note.processed_text,
        title=note.title,
        summary=note.summary,
        source_type=note.source_type,
        source_url=note.source_url,
        concept_count=note.concept_count,
        word_count=note.word_count,
        status=note.status,
        has_embedding=note.embedding_json is not None,
        connection_count=connection_count,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )
