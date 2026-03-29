"""
Duplicate note detection and cleanup.

Two levels:
1. Exact duplicates  — identical word_count + text hash → auto-merge (keep oldest)
2. Near duplicates   — cosine similarity > 0.97 → surface for user review
"""
import hashlib
import logging
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from app.db.session import get_db
from app.models.note import Note

logger = logging.getLogger(__name__)
router = APIRouter()


class DuplicateGroup(BaseModel):
    keep_id: str
    keep_summary: str | None
    keep_created: str
    duplicate_ids: list[str]
    duplicate_summaries: list[str | None]
    reason: str  # "exact" or "similar"
    similarity: float


class DedupReport(BaseModel):
    exact_groups: list[DuplicateGroup]
    similar_groups: list[DuplicateGroup]
    total_removable: int


class DedupAction(BaseModel):
    delete_ids: list[str]


@router.get("/scan", response_model=DedupReport)
async def scan_duplicates(db: AsyncSession = Depends(get_db)):
    """Scan all notes and return duplicate groups."""
    result = await db.execute(
        select(Note).where(Note.status == "ready").order_by(Note.created_at)
    )
    notes = result.scalars().all()

    exact_groups = _find_exact_duplicates(notes)
    similar_groups = await _find_similar_duplicates(notes, exact_groups)

    total_removable = sum(len(g.duplicate_ids) for g in exact_groups + similar_groups)

    return DedupReport(
        exact_groups=exact_groups,
        similar_groups=similar_groups,
        total_removable=total_removable,
    )


@router.post("/clean")
async def delete_duplicates(action: DedupAction, db: AsyncSession = Depends(get_db)):
    """Delete the specified note IDs."""
    if not action.delete_ids:
        return {"deleted": 0}

    await db.execute(delete(Note).where(Note.id.in_(action.delete_ids)))
    await db.commit()
    return {"deleted": len(action.delete_ids)}


@router.post("/auto-clean")
async def auto_clean_exact(db: AsyncSession = Depends(get_db)):
    """Automatically delete exact duplicates, keeping the oldest note."""
    result = await db.execute(
        select(Note).where(Note.status == "ready").order_by(Note.created_at)
    )
    notes = result.scalars().all()
    groups = _find_exact_duplicates(notes)

    ids_to_delete = [nid for g in groups for nid in g.duplicate_ids]
    if ids_to_delete:
        await db.execute(delete(Note).where(Note.id.in_(ids_to_delete)))
        await db.commit()

    return {"deleted": len(ids_to_delete), "groups_cleaned": len(groups)}


def _content_hash(note: Note) -> str:
    text = (note.processed_text or note.raw_content).strip().lower()
    # Normalize whitespace
    import re
    text = re.sub(r"\s+", " ", text)
    return hashlib.sha256(text.encode()).hexdigest()


def _find_exact_duplicates(notes: list[Note]) -> list[DuplicateGroup]:
    """Group notes with identical content hash."""
    hash_map: dict[str, list[Note]] = {}
    for note in notes:
        h = _content_hash(note)
        hash_map.setdefault(h, []).append(note)

    groups = []
    for note_list in hash_map.values():
        if len(note_list) < 2:
            continue
        # Keep the oldest (first created), delete the rest
        keep = note_list[0]
        dupes = note_list[1:]
        groups.append(DuplicateGroup(
            keep_id=keep.id,
            keep_summary=keep.summary or keep.raw_content[:80],
            keep_created=keep.created_at,
            duplicate_ids=[n.id for n in dupes],
            duplicate_summaries=[n.summary or n.raw_content[:80] for n in dupes],
            reason="exact",
            similarity=1.0,
        ))

    return groups


async def _find_similar_duplicates(
    notes: list[Note],
    exact_groups: list[DuplicateGroup],
) -> list[DuplicateGroup]:
    """Find near-duplicate notes using cosine similarity (threshold 0.97)."""
    import math

    def cosine_similarity(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0

    # Skip notes that are already in exact duplicate groups
    exact_ids = {nid for g in exact_groups for nid in [g.keep_id] + g.duplicate_ids}
    candidates = [n for n in notes if n.id not in exact_ids and n.embedding is not None]

    THRESHOLD = 0.97
    groups: list[DuplicateGroup] = []
    processed = set()

    for i, note_a in enumerate(candidates):
        if note_a.id in processed:
            continue

        emb_a = note_a.embedding
        similar = []

        for note_b in candidates[i + 1:]:
            if note_b.id in processed:
                continue
            emb_b = note_b.embedding
            sim = cosine_similarity(emb_a, emb_b)
            if sim >= THRESHOLD:
                similar.append((note_b, sim))

        if similar:
            processed.add(note_a.id)
            for n, _ in similar:
                processed.add(n.id)

            groups.append(DuplicateGroup(
                keep_id=note_a.id,
                keep_summary=note_a.summary or note_a.raw_content[:80],
                keep_created=note_a.created_at,
                duplicate_ids=[n.id for n, _ in similar],
                duplicate_summaries=[n.summary or n.raw_content[:80] for n, _ in similar],
                reason="similar",
                similarity=max(s for _, s in similar),
            ))

    return groups
