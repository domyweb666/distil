"""SuperCluster (領域層) API endpoints."""
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.session import get_db
from app.models.supercluster import SuperCluster
from app.models.cluster import TopicCluster

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("")
async def list_superclusters(db: AsyncSession = Depends(get_db)):
    """List superclusters ordered by concept_score desc."""
    result = await db.execute(
        select(SuperCluster).order_by(
            SuperCluster.concept_score.desc(), SuperCluster.cluster_count.desc()
        )
    )
    rows = result.scalars().all()
    return {
        "superclusters": [
            {
                "id": sc.id,
                "name": sc.name,
                "cluster_count": int(sc.cluster_count or 0),
                "concept_score": round(float(sc.concept_score or 0.0), 2),
                "last_rebuilt_at": sc.last_rebuilt_at,
            }
            for sc in rows
        ]
    }


@router.get("/rebuild/status")
async def rebuild_status_endpoint():
    from app.services.ai.supercluster import get_rebuild_status
    return get_rebuild_status()


@router.post("/rebuild")
async def rebuild_endpoint():
    """Kick off a full rebuild as a background task (mirror of rebuild-embeddings)."""
    from app.services.ai.supercluster import get_rebuild_status, rebuild_all_superclusters

    status = get_rebuild_status()
    logger.info("rebuild_endpoint called (status.running=%s)", status.get("running"))
    if status.get("running"):
        return {"status": "already_running", **status}

    asyncio.create_task(rebuild_all_superclusters(), name="sc-rebuild-all")
    logger.info("rebuild_endpoint: task created")
    return {"status": "started"}


@router.get("/{supercluster_id}/clusters")
async def supercluster_clusters(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """List child topic clusters for a supercluster."""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    rows = (
        await db.execute(
            select(TopicCluster)
            .where(TopicCluster.supercluster_id == supercluster_id)
            .order_by(TopicCluster.concept_score.desc())
        )
    ).scalars().all()

    return {
        "supercluster": {
            "id": sc.id,
            "name": sc.name,
            "cluster_count": int(sc.cluster_count or 0),
            "concept_score": round(float(sc.concept_score or 0.0), 2),
        },
        "clusters": [
            {
                "id": c.id,
                "name": c.name,
                "concept_score": round(float(c.concept_score or 0.0), 2),
                "status": c.status,
                "last_updated": c.last_updated,
            }
            for c in rows
        ],
    }


class SuperClusterUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)


@router.patch("/{supercluster_id}")
async def update_supercluster(
    supercluster_id: str,
    body: SuperClusterUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Manually set a supercluster's name."""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")
    sc.name = body.name.strip()
    await db.commit()
    return {"id": sc.id, "name": sc.name}


@router.post("/{supercluster_id}/name")
async def trigger_supercluster_name(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """Queue an AI naming job for a single supercluster."""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    from app.workers.tasks.supercluster_name import name_supercluster
    asyncio.create_task(name_supercluster(supercluster_id), name=f"name-sc-{supercluster_id}")
    return {"status": "queued", "supercluster_id": supercluster_id}


@router.post("/name-all-unnamed")
async def name_all_unnamed_superclusters(db: AsyncSession = Depends(get_db)):
    """Queue AI naming for all unnamed superclusters (max 200 per call)."""
    BATCH = 200
    total_unnamed = (
        await db.execute(
            select(func.count()).select_from(SuperCluster).where(SuperCluster.name.is_(None))
        )
    ).scalar_one()

    # Order by child cluster count DESC (largest domains first)
    from app.models.cluster import TopicCluster as _TC
    rows = (
        await db.execute(
            select(SuperCluster.id, func.count(_TC.id).label("child_cnt"))
            .outerjoin(_TC, _TC.supercluster_id == SuperCluster.id)
            .where(SuperCluster.name.is_(None))
            .group_by(SuperCluster.id)
            .order_by(func.count(_TC.id).desc())
            .limit(BATCH)
        )
    ).all()

    from app.workers.tasks.supercluster_name import name_supercluster
    for row in rows:
        asyncio.create_task(name_supercluster(row[0]), name=f"name-sc-{row[0]}")

    remaining = max(0, int(total_unnamed) - len(rows))
    return {"queued": len(rows), "remaining": remaining}


# ── 缺口聚合（feature ①）─────────────────────────────────

@router.get("/{supercluster_id}/gaps")
async def supercluster_gaps(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """聚合此領域底下叢集已產出的 gap / contradiction 草稿，回答『這領域少講/矛盾在哪』。

    純讀：撈現有 draft，不觸發任何生成。
    """
    from app.models.draft import Draft

    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    # 子叢集 id → name
    cluster_rows = (
        await db.execute(
            select(TopicCluster.id, TopicCluster.name)
            .where(TopicCluster.supercluster_id == supercluster_id)
        )
    ).all()
    cluster_name = {row.id: row.name for row in cluster_rows}
    cluster_ids = list(cluster_name.keys())

    items: list[dict] = []
    if cluster_ids:
        drafts = (
            await db.execute(
                select(Draft)
                .where(Draft.cluster_id.in_(cluster_ids))
                .where(Draft.draft_type.in_(("gap", "contradiction")))
                .where(Draft.status != "pending")
                .order_by(Draft.updated_at.desc())
            )
        ).scalars().all()
        for d in drafts:
            items.append({
                "draft_id": d.id,
                "draft_type": d.draft_type,
                "cluster_id": d.cluster_id,
                "cluster_name": cluster_name.get(d.cluster_id),
                "title": d.title,
                "snippet": (d.content or "")[:200].replace("\n", " ").strip(),
                "updated_at": d.updated_at,
            })

    return {
        "supercluster": {"id": sc.id, "name": sc.name},
        "gap_count": sum(1 for i in items if i["draft_type"] == "gap"),
        "contradiction_count": sum(1 for i in items if i["draft_type"] == "contradiction"),
        "items": items,
    }


# ── 領域覆蓋盤點（feature ③）──────────────────────────────

@router.post("/{supercluster_id}/coverage")
async def trigger_coverage_audit(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """觸發 AI 對整個領域做覆蓋盤點（『這主題還缺哪些面向是你完全沒筆記的』）。"""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    from app.workers.tasks.coverage_audit import generate_coverage_audit
    asyncio.create_task(
        generate_coverage_audit(supercluster_id),
        name=f"coverage-{supercluster_id}",
    )
    return {"status": "queued", "supercluster_id": supercluster_id}


@router.get("/{supercluster_id}/coverage")
async def get_coverage_audit(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """回傳此領域已儲存的覆蓋盤點結果。"""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")
    if not sc.coverage_report:
        raise HTTPException(status_code=404, detail="No coverage audit generated yet")

    return {
        "supercluster_id": sc.id,
        "name": sc.name,
        "report": sc.coverage_report,
        "generated_at": sc.coverage_generated_at,
    }


# ── Learning Path ─────────────────────────────────────────

@router.post("/{supercluster_id}/learning-path")
async def generate_learning_path_endpoint(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """Trigger AI generation of a learning path for this supercluster."""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    from app.workers.tasks.learning_path import generate_learning_path
    asyncio.create_task(
        generate_learning_path(supercluster_id),
        name=f"learning-path-{supercluster_id}",
    )
    return {"status": "queued", "supercluster_id": supercluster_id}


@router.get("/{supercluster_id}/learning-path")
async def get_learning_path_endpoint(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """Return the stored learning path for this supercluster, with draft titles."""
    from app.models.learning_path import LearningPath
    from app.models.draft import Draft
    import json as _json

    lp = (
        await db.execute(
            select(LearningPath).where(LearningPath.supercluster_id == supercluster_id)
        )
    ).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="No learning path generated yet")

    ordered_ids: list[str] = _json.loads(lp.ordered_draft_ids or "[]")
    explanations: list[str] = _json.loads(lp.step_explanations or "[]")

    # Fetch draft titles in bulk
    drafts = (
        await db.execute(
            select(Draft.id, Draft.title).where(Draft.id.in_(ordered_ids))
        )
    ).all()
    title_map = {row.id: row.title for row in drafts}

    steps = [
        {
            "draft_id": did,
            "title": title_map.get(did),
            "explanation": explanations[i] if i < len(explanations) else "",
        }
        for i, did in enumerate(ordered_ids)
    ]

    return {
        "id": lp.id,
        "supercluster_id": lp.supercluster_id,
        "steps": steps,
        "generated_at": lp.generated_at,
    }


# ── Prerequisite Analysis ─────────────────────────────────

@router.post("/{supercluster_id}/analyze-prerequisites")
async def analyze_prerequisites_endpoint(supercluster_id: str, db: AsyncSession = Depends(get_db)):
    """Trigger AI prerequisite analysis for article drafts in this supercluster."""
    sc = (
        await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
    ).scalar_one_or_none()
    if sc is None:
        raise HTTPException(status_code=404, detail="SuperCluster not found")

    from app.workers.tasks.prerequisite_analysis import analyze_prerequisites_for_supercluster
    asyncio.create_task(
        analyze_prerequisites_for_supercluster(supercluster_id),
        name=f"prereq-{supercluster_id}",
    )
    return {"status": "queued", "supercluster_id": supercluster_id}
