"""
Readwise sync worker task.
Pulls new/updated highlights from Readwise API, creates Note + NoteTag records.

修正：只有整批「零錯誤」才把 last_cursor 推進到 now()；一旦有書處理失敗就保留舊游標，
讓暫時失敗的書下次仍落在 updatedAfter 視窗內被重試，而不是被永久略過。
去重改走 content_hash / source_url（統一匯入層），修正原本「同名書摘互相蓋掉」的 bug。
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
    from app.services.ingestion.ingest import ingest_note
    from app.db.session import AsyncSessionLocal

    token = row.token
    updated_after = row.last_cursor  # ISO timestamp of last sync

    try:
        books = await fetch_highlights(token, updated_after=updated_after)
    except Exception as exc:
        row.error_message = str(exc)
        row.updated_at = datetime.utcnow().isoformat()
        logger.error(f"Readwise fetch failed: {exc}")
        return {"ok": False, "error": str(exc)}

    imported = skipped = duplicates = errors = 0

    async with AsyncSessionLocal() as db:
        seen_hashes: set[str] = set()
        tag_cache: dict[str, str] = {}

        for book in books:
            item = _book_to_note(book)
            if not item:
                skipped += 1
                continue

            try:
                async with db.begin_nested():
                    outcome = await ingest_note(
                        db,
                        raw_content=item.get("content", ""),
                        source_type="readwise",
                        title=item.get("title"),
                        source_url=item.get("source_url"),
                        tags=item.get("tags") or [],
                        already_clean=False,
                        run_garbage_check=True,
                        dedup=True,
                        seen_hashes=seen_hashes,
                        tag_cache=tag_cache,
                    )
            except Exception as exc:
                logger.warning(f"Readwise ingest failed for '{item.get('title')}': {exc}")
                errors += 1
                continue

            if outcome.status == "created":
                imported += 1
                if outcome.content_hash:
                    seen_hashes.add(outcome.content_hash)
            elif outcome.status == "duplicate":
                duplicates += 1
            else:
                skipped += 1

        await db.commit()

    now = datetime.utcnow().isoformat()
    row.last_synced_at = now
    # 只有零錯誤才推進游標；有失敗就保留舊 cursor，讓失敗的書下次重試
    if errors == 0:
        row.last_cursor = now
    row.error_message = None if errors == 0 else f"{errors} 本書同步失敗，將於下次重試"
    row.updated_at = now

    logger.info(f"Readwise sync done: imported={imported}, duplicates={duplicates}, skipped={skipped}, errors={errors}")
    return {"ok": True, "imported": imported, "duplicates": duplicates, "skipped": skipped, "errors": errors}
