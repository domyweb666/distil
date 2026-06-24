"""
Plan B 階段 3c：從 Leiden 子題生成草稿（Option C 平行路徑）。

與舊的 per-cluster 草稿觸發完全並存：
  - 舊路徑：TopicCluster.concept_score >= article_threshold → _generate_from_cluster
  - 新路徑（本檔）：Leiden 子題筆記數 >= 門檻 → 從 leiden_assignments 抓筆記生草稿

Leiden 草稿用 Draft.cluster_id = NULL + cluster_ids = ["leiden-sub-{idx}"] 標記，
跟舊草稿區隔、可去重。重用既有 draft_generator 的 ai_generate，不改生成邏輯。

預設 dry_run：只回報「會生哪些子題」，不呼叫 LLM、不寫 Draft。
"""
import logging

from sqlalchemy import text, select
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

LEIDEN_SUB_MARKER = "leiden-sub-"
DEFAULT_MIN_NOTES = 8  # 子題至少幾則筆記才值得生草稿


def _marker(subtopic_idx: int) -> str:
    return f"{LEIDEN_SUB_MARKER}{subtopic_idx}"


async def _done_subtopics(db) -> set[str]:
    """已生過 Leiden 草稿的子題 marker 集合（去重用）。"""
    from app.models.draft import Draft
    rows = (await db.execute(
        select(Draft.cluster_ids).where(Draft.cluster_id.is_(None)).where(Draft.cluster_ids.isnot(None))
    )).scalars().all()
    done = set()
    for ids in rows:
        if isinstance(ids, list):
            for x in ids:
                if isinstance(x, str) and x.startswith(LEIDEN_SUB_MARKER):
                    done.add(x)
    return done


async def _fetch_subtopic_notes(db, subtopic_idx: int):
    from app.models.note import Note
    rows = (await db.execute(text(
        "SELECT note_id FROM leiden_assignments WHERE subtopic_idx = :idx"
    ), {"idx": subtopic_idx})).scalars().all()
    if not rows:
        return []
    notes = (await db.execute(
        select(Note).where(Note.id.in_(list(rows)))
    )).scalars().all()
    return notes


async def generate_draft_for_leiden_subtopic(subtopic_idx: int, dry_run: bool = True) -> dict:
    """從單一 Leiden 子題生草稿。dry_run=True 只回報，不呼叫 LLM、不寫 DB。"""
    from app.models.draft import Draft
    from app.models.draft_version import DraftVersion
    from app.services.ai.draft_generator import MAX_NOTES_IN_PROMPT, generate_draft as ai_generate
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    async with AsyncSessionLocal() as db:
        notes = await _fetch_subtopic_notes(db, subtopic_idx)
        # 子題名稱（給回報用）
        name = (await db.execute(text(
            "SELECT name FROM leiden_communities WHERE level='subtopic' AND idx=:idx"
        ), {"idx": subtopic_idx})).scalar()

    notes_data = [
        {"id": str(n.id), "title": n.title or "", "summary": n.summary,
         "processed_text": n.processed_text, "raw_content": n.raw_content}
        for n in notes
    ]
    if dry_run:
        return {"subtopic": subtopic_idx, "name": name, "notes": len(notes_data), "generated": False}

    notes_for_ai = notes_data[: min(len(notes_data), MAX_NOTES_IN_PROMPT)]
    threshold = _settings.draft_small_cluster_threshold
    draft_model = (_settings.draft_small_cluster_model
                   if threshold > 0 and len(notes_for_ai) < threshold
                   else _settings.draft_model)

    stats: dict = {}
    generated = await ai_generate(notes_for_ai, token_stats=stats, model=draft_model)
    if stats:
        token_tracker.record("draft", stats)
    if not generated:
        logger.warning("Leiden 子題 %s 生成回傳 None", subtopic_idx)
        return {"subtopic": subtopic_idx, "name": name, "notes": len(notes_data), "generated": False}

    source_section = _build_source(notes_for_ai)
    full_content = generated["content"] + "\n\n" + source_section

    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=None,
            title=generated["title"],
            content=full_content,
            draft_type="article",
            status="generated",
            cluster_ids=[_marker(subtopic_idx)],
        )
        db.add(draft)
        await db.flush()
        db.add(DraftVersion(draft_id=draft.id, title=draft.title,
                            content=draft.content, version_type="ai_generated"))
        await db.commit()
    logger.info("Leiden 子題 %s 草稿生成: %s", subtopic_idx, generated["title"])
    return {"subtopic": subtopic_idx, "name": name, "notes": len(notes_data),
            "generated": True, "title": generated["title"]}


def _build_source(notes_for_ai: list[dict]) -> str:
    from app.workers.tasks.generate_draft import _build_source_section
    return _build_source_section(notes_for_ai)


async def scan_and_trigger(min_notes: int = DEFAULT_MIN_NOTES, dry_run: bool = True,
                           limit: int | None = None) -> dict:
    """掃描所有 Leiden 子題，對「筆記數 >= min_notes 且尚未生過 Leiden 草稿」者生草稿。
    limit 非 None 時只取前 N 個（依筆記數 desc），用來先小批測試品質。"""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT subtopic_idx, COUNT(*) AS c FROM leiden_assignments "
            "GROUP BY subtopic_idx HAVING COUNT(*) >= :m ORDER BY c DESC"
        ), {"m": min_notes})).all()
        done = await _done_subtopics(db)

    candidates = [int(idx) for idx, _c in rows if _marker(int(idx)) not in done]
    if limit is not None:
        candidates = candidates[:limit]
    results = []
    for idx in candidates:
        results.append(await generate_draft_for_leiden_subtopic(idx, dry_run=dry_run))

    return {
        "eligible_subtopics": len(rows),
        "already_done": len(done),
        "to_generate": len(candidates),
        "dry_run": dry_run,
        "results": results,
    }
