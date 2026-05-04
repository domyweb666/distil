"""
Readwise sync worker task.
Pulls new/updated highlights from Readwise API, creates Note + NoteTag records.
"""
import logging
from datetime import datetime

from app.models.integration import Integration

logger = logging.getLogger(__name__)


async def run_readwise_sync(row: Integration) -> dict:
    """
    Sync Readwise highlights into notes.
    row: Integration ORM object (already loaded, session still open).
    Returns a summary dict.
    """
    from app.services.integrations.readwise_client import fetch_highlights
    from app.services.ingestion.readwise_parser import _book_to_note
    from app.services.ingestion.text_cleaner import clean_text
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.models.tag import Tag, NoteTag
    from sqlalchemy import select

    token = row.token
    updated_after = row.last_cursor  # ISO timestamp of last sync

    try:
        books = await fetch_highlights(token, updated_after=updated_after)
    except Exception as exc:
        row.error_message = str(exc)
        row.updated_at = datetime.utcnow().isoformat()
        logger.error(f"Readwise fetch failed: {exc}")
        return {"ok": False, "error": str(exc)}

    imported = 0
    skipped = 0

    async with AsyncSessionLocal() as db:
        tag_cache: dict[str, str] = {}

        for book in books:
            item = _book_to_note(book)
            if not item:
                skipped += 1
                continue

            text = clean_text(item.get("content", ""))
            if not text or len(text) < 10:
                skipped += 1
                continue

            title = (item.get("title") or "").strip()[:200] or None
            source_url = (item.get("source_url") or "").strip()[:2048] or None

            # Deduplicate: skip if a note with same title+source already exists
            dup = (await db.execute(
                select(Note).where(Note.title == title, Note.source_type == "readwise").limit(1)
            )).scalar_one_or_none()
            if dup:
                skipped += 1
                continue

            note = Note(
                raw_content=text,
                source_type="readwise",
                title=title,
                source_url=source_url,
                status="pending",
                text_cleaned=True,
            )
            db.add(note)
            await db.flush()

            for tag_name in (item.get("tags") or []):
                tag_name = str(tag_name).strip()[:100]
                if not tag_name:
                    continue
                if tag_name not in tag_cache:
                    existing = (await db.execute(select(Tag).where(Tag.name == tag_name))).scalar_one_or_none()
                    if existing:
                        tag_cache[tag_name] = existing.id
                    else:
                        new_tag = Tag(name=tag_name)
                        db.add(new_tag)
                        await db.flush()
                        tag_cache[tag_name] = new_tag.id
                db.add(NoteTag(note_id=note.id, tag_id=tag_cache[tag_name]))

            imported += 1

        await db.commit()

    # Update sync cursor to now
    now = datetime.utcnow().isoformat()
    row.last_synced_at = now
    row.last_cursor = now
    row.error_message = None
    row.updated_at = now

    logger.info(f"Readwise sync done: imported={imported}, skipped={skipped}")
    return {"ok": True, "imported": imported, "skipped": skipped}
