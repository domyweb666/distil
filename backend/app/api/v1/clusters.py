"""Cluster diagnostics endpoint.

Exposes read-only stats about topic clusters so the frontend can show users why
gap/contradiction drafts haven't been generated yet (e.g., not enough notes per
cluster, concept score below threshold, in debounce period, etc.).
"""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete as sql_delete
from app.config import settings
from app.db.session import get_db
from app.models.cluster import TopicCluster, TopicClusterNote
from app.models.note import Note
from app.models.draft import Draft

logger = logging.getLogger(__name__)
router = APIRouter()


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", ""))
    except Exception:
        return None


def _minutes_since(iso_str: str | None, now: datetime) -> float | None:
    dt = _parse_iso(iso_str)
    if dt is None:
        return None
    delta = (now - dt).total_seconds() / 60.0
    return max(0.0, round(delta, 1))


@router.get("/stats")
async def cluster_stats(db: AsyncSession = Depends(get_db)):
    """Return per-cluster diagnostic data + global aggregates.

    Response shape matches the frontend `ClusterStats` type used by the
    AnalysisDiagnostic panel on /gaps and /contradictions.
    """
    article_threshold = float(settings.article_threshold or 0.0) or 1.0  # guard against /0
    min_notes = settings.min_cluster_notes_for_draft
    debounce_minutes = settings.draft_debounce_minutes
    now = datetime.utcnow()

    # ── Fetch all clusters ───────────────────────────────────────────────────
    clusters_result = await db.execute(
        select(TopicCluster).order_by(TopicCluster.concept_score.desc())
    )
    clusters = clusters_result.scalars().all()

    # ── Note counts per cluster (single query) ──────────────────────────────
    count_rows = await db.execute(
        select(TopicClusterNote.cluster_id, func.count())
        .group_by(TopicClusterNote.cluster_id)
    )
    note_count_map: dict[str, int] = {cid: int(n) for cid, n in count_rows.all()}

    # ── Pending drafts per cluster (so we can mark "已生成") ────────────────
    draft_rows = await db.execute(
        select(Draft.cluster_id).where(Draft.cluster_id.isnot(None))
    )
    has_drafts_set: set[str] = {row[0] for row in draft_rows.all() if row[0]}

    # ── Notes without embedding (global) ─────────────────────────────────────
    notes_without_embedding = (
        await db.execute(
            select(func.count())
            .select_from(Note)
            .where(Note.status == "ready")
            .where(Note.embedding.is_(None))
        )
    ).scalar_one()

    # ── Build per-cluster list with blocker_reason ──────────────────────────
    cluster_list: list[dict] = []
    ready_to_generate = 0
    below_threshold = 0

    for c in clusters:
        note_cnt = note_count_map.get(c.id, 0)
        concept = float(c.concept_score or 0.0)
        progress = min(1.0, concept / article_threshold) if article_threshold > 0 else 0.0
        minutes_since = _minutes_since(c.last_updated, now)
        in_debounce = (minutes_since is not None) and (minutes_since < debounce_minutes)
        has_pending = c.id in has_drafts_set

        # Blocker reason priority: not_enough_notes > below_score > in_debounce > pending > ready
        if has_pending and c.status in ("ready",):
            blocker = "has_draft"
        elif note_cnt < min_notes:
            blocker = "not_enough_notes"
        elif concept < article_threshold:
            blocker = "below_score"
        elif in_debounce:
            blocker = "in_debounce"
        elif c.status == "growing":
            blocker = "ready"
        elif c.status == "ready":
            # 已被 run_draft_check_once 排入佇列（status 翻成 "ready"），
            # 草稿正在生成中；與 "growing" 的 "ready" 不同，改用 "in_progress" 區分。
            blocker = "in_progress"
        else:
            blocker = c.status  # "drafted" / other states

        can_generate = (
            c.status == "growing"
            and note_cnt >= min_notes
            and concept >= article_threshold
        )

        if can_generate and not in_debounce:
            ready_to_generate += 1
        elif not has_pending and blocker in ("not_enough_notes", "below_score"):
            below_threshold += 1

        cluster_list.append({
            "id": c.id,
            "label": c.name or "（未命名叢集）",
            "note_count": note_cnt,
            "concept_score": round(concept, 2),
            "threshold_progress": round(progress, 3),
            "status": c.status,
            "last_updated": c.last_updated,
            "minutes_since_update": minutes_since,
            "has_pending_drafts": has_pending,
            "can_generate_now": can_generate,
            "blocker_reason": blocker,
            "supercluster_id": getattr(c, "supercluster_id", None),
        })

    return {
        "total_clusters": len(cluster_list),
        "ready_to_generate": ready_to_generate,
        "below_threshold": below_threshold,
        "article_threshold": article_threshold,
        "min_notes_per_cluster": min_notes,
        "draft_debounce_minutes": debounce_minutes,
        "notes_without_embedding": int(notes_without_embedding),
        "clusters": cluster_list,
    }


@router.get("/{cluster_id}/notes")
async def cluster_notes(cluster_id: str, db: AsyncSession = Depends(get_db)):
    """Return the notes that belong to a specific cluster, ordered by membership desc."""
    # Verify cluster exists
    cluster = (await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))).scalar_one_or_none()
    if cluster is None:
        raise HTTPException(status_code=404, detail="Cluster not found")

    rows = await db.execute(
        select(Note, TopicClusterNote.membership)
        .join(TopicClusterNote, TopicClusterNote.note_id == Note.id)
        .where(TopicClusterNote.cluster_id == cluster_id)
        .order_by(TopicClusterNote.membership.desc())
    )
    items = []
    for note, membership in rows.all():
        items.append({
            "id": note.id,
            "title": note.title,
            "summary": note.summary,
            "status": note.status,
            "source_type": note.source_type,
            "word_count": note.word_count,
            "created_at": note.created_at,
            "updated_at": note.updated_at,
            "membership": round(float(membership or 1.0), 3),
        })
    return {"cluster_id": cluster_id, "notes": items}


@router.post("/{cluster_id}/name")
async def trigger_cluster_name(cluster_id: str, db: AsyncSession = Depends(get_db)):
    """Queue an AI naming job for a single cluster."""
    import asyncio
    cluster = (await db.execute(select(TopicCluster).where(TopicCluster.id == cluster_id))).scalar_one_or_none()
    if cluster is None:
        raise HTTPException(status_code=404, detail="Cluster not found")
    from app.workers.tasks.generate_draft import name_cluster
    asyncio.create_task(name_cluster(cluster_id), name=f"name-cluster-{cluster_id}")
    return {"status": "queued", "cluster_id": cluster_id}


@router.post("/name-all-unnamed")
async def name_all_unnamed_clusters(db: AsyncSession = Depends(get_db)):
    """Queue AI naming for all unnamed clusters that have ≥ 2 notes (max 500 per call)."""
    import asyncio
    from sqlalchemy import func

    BATCH = 500

    # 全部未命名數量（for remaining count）
    total_unnamed_row = (await db.execute(
        select(func.count())
        .select_from(TopicCluster)
        .where(TopicCluster.name.is_(None))
    )).scalar_one()

    # Find unnamed clusters with ≥ 2 notes, ordered by concept_score DESC (100% first)
    rows = (await db.execute(
        select(TopicClusterNote.cluster_id, func.count().label("cnt"))
        .join(TopicCluster, TopicCluster.id == TopicClusterNote.cluster_id)
        .where(TopicCluster.name.is_(None))
        .group_by(TopicClusterNote.cluster_id, TopicCluster.concept_score)
        .having(func.count() >= 2)
        .order_by(TopicCluster.concept_score.desc())
        .limit(BATCH)
    )).all()

    from app.workers.tasks.generate_draft import name_cluster
    for row in rows:
        asyncio.create_task(name_cluster(row.cluster_id), name=f"name-cluster-{row.cluster_id}")

    remaining = max(0, int(total_unnamed_row) - len(rows))
    return {"queued": len(rows), "remaining": remaining}


@router.delete("/{cluster_id}/notes/{note_id}", status_code=204)
async def remove_note_from_cluster(cluster_id: str, note_id: str, db: AsyncSession = Depends(get_db)):
    """Remove a note from a cluster (does not delete the note itself)."""
    result = await db.execute(
        sql_delete(TopicClusterNote)
        .where(TopicClusterNote.cluster_id == cluster_id)
        .where(TopicClusterNote.note_id == note_id)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Note not found in cluster")
    await db.commit()
