"""
Notion sync worker task.
Pulls pages accessible to the Integration token, converts blocks to text, creates notes.
"""
import logging
from datetime import datetime

from app.models.integration import Integration

logger = logging.getLogger(__name__)


async def run_notion_sync(row: Integration) -> dict:
    """
    Sync Notion pages into notes.
    row: Integration ORM object (session still open for updating row fields).
    """
    from app.services.integrations.notion_client import (
        search_pages, get_page_blocks, blocks_to_text, page_title, page_url, page_last_edited
    )
    from app.services.ingestion.text_cleaner import clean_text
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select

    token = row.token
    last_cursor = row.last_cursor  # Notion search cursor (opaque string)

    imported = 0
    skipped = 0
    errors = 0

    try:
        # Fetch pages (one batch up to 100; use last_cursor for pagination resumption)
        search_result = await search_pages(token, start_cursor=last_cursor if last_cursor else None)
    except Exception as exc:
        row.error_message = str(exc)
        row.updated_at = datetime.utcnow().isoformat()
        logger.error(f"Notion search failed: {exc}")
        return {"ok": False, "error": str(exc)}

    pages = search_result.get("results", [])
    next_cursor = search_result.get("next_cursor")

    async with AsyncSessionLocal() as db:
        for page in pages:
            page_id = page.get("id", "").replace("-", "")
            title = page_title(page) or "Notion 頁面"
            url = page_url(page)
            last_edited = page_last_edited(page)

            # Skip if already imported (dedup by source_url)
            if url:
                dup = (await db.execute(
                    select(Note).where(Note.source_url == url).limit(1)
                )).scalar_one_or_none()
                if dup:
                    skipped += 1
                    continue

            try:
                blocks = await get_page_blocks(token, page_id)
                text = blocks_to_text(blocks)
                text = clean_text(text)
            except Exception as exc:
                logger.warning(f"Failed to fetch blocks for page {page_id}: {exc}")
                errors += 1
                continue

            if not text or len(text) < 10:
                skipped += 1
                continue

            note = Note(
                raw_content=text,
                source_type="notion",
                title=title[:200],
                source_url=url,
                status="pending",
                text_cleaned=True,
            )
            db.add(note)
            imported += 1

        await db.commit()

    now = datetime.utcnow().isoformat()
    row.last_synced_at = now
    # Store next_cursor so the next sync resumes from here
    row.last_cursor = next_cursor or row.last_cursor
    row.error_message = None
    row.updated_at = now

    logger.info(f"Notion sync done: imported={imported}, skipped={skipped}, errors={errors}")
    return {"ok": True, "imported": imported, "skipped": skipped, "errors": errors}
