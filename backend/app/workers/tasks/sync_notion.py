"""
Notion sync worker task.
Pulls pages accessible to the Integration token, converts blocks to text, creates notes.

增量同步：last_cursor 存「上次成功同步時最新頁的 last_edited_time」當浮水印。
Notion /search 依 last_edited_time 由新到舊排序，所以掃到 <= 浮水印的頁就代表其後全是
上次已看過的，可提早停。只有「完整掃完（未截斷）」才把浮水印推進到本次最新頁；一旦超過
單次頁數上限就不推進、也不謊稱下次會續抓，而是誠實回報尚未全數同步。
"""
import logging
from datetime import datetime

from app.models.integration import Integration

logger = logging.getLogger(__name__)

MAX_BATCHES = 100  # 單次 sync 最多抓幾批（每批 100 頁）≈ 10000 頁，上限保護


async def run_notion_sync(row: Integration) -> dict:
    """
    Sync Notion pages into notes.
    row: Integration ORM object (session still open for updating row fields).
    """
    from app.services.integrations.notion_client import (
        search_pages, get_page_blocks, blocks_to_text, page_title, page_url, page_last_edited,
    )
    from app.services.ingestion.ingest import ingest_note
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select
    from app.models.note import Note

    token = row.token
    watermark = row.last_cursor  # 上次成功同步的最新 last_edited_time（ISO 字串）或 None

    imported = skipped = duplicates = errors = 0
    truncated = False
    newest_seen = None

    async with AsyncSessionLocal() as db:
        seen_hashes: set[str] = set()
        cursor = None
        stop = False
        for batch in range(MAX_BATCHES):
            try:
                search_result = await search_pages(token, start_cursor=cursor)
            except Exception as exc:
                row.error_message = str(exc)
                row.updated_at = datetime.utcnow().isoformat()
                logger.error(f"Notion search failed: {exc}")
                await db.commit()  # 已處理的先保留
                return {"ok": False, "error": str(exc),
                        "imported": imported, "skipped": skipped, "errors": errors}

            pages = search_result.get("results", [])
            for page in pages:
                le = page_last_edited(page)
                if newest_seen is None and le:
                    newest_seen = le  # 首頁即最新（依 last_edited desc）
                # 掃到浮水印：其後全是上次已同步的，提早停
                if watermark and le and le <= watermark:
                    stop = True
                    break

                page_id = page.get("id", "").replace("-", "")
                title = page_title(page) or "Notion 頁面"
                url = page_url(page)

                # 已匯入（source_url 命中）→ 早退，省下抓 blocks 的成本
                if url:
                    dup = (await db.execute(
                        select(Note.id).where(Note.source_url == url).limit(1)
                    )).scalar_one_or_none()
                    if dup:
                        duplicates += 1
                        continue

                try:
                    blocks = await get_page_blocks(token, page_id)
                    text = blocks_to_text(blocks)
                except Exception as exc:
                    logger.warning(f"Failed to fetch blocks for page {page_id}: {exc}")
                    errors += 1
                    continue

                try:
                    async with db.begin_nested():
                        outcome = await ingest_note(
                            db,
                            raw_content=text,
                            source_type="notion",
                            title=title,
                            source_url=url,
                            already_clean=False,
                            run_garbage_check=True,
                            dedup=True,
                            seen_hashes=seen_hashes,
                        )
                except Exception as exc:
                    logger.warning(f"Notion ingest failed for {page_id}: {exc}")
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

            if stop:
                break
            cursor = search_result.get("next_cursor")
            if not cursor:
                break
            if batch == MAX_BATCHES - 1 and cursor:
                truncated = True

        await db.commit()

    now = datetime.utcnow().isoformat()
    row.last_synced_at = now
    if not truncated:
        # 完整掃到浮水印或末頁 → 推進浮水印到本次最新頁
        row.last_cursor = newest_seen or watermark
        row.error_message = None
    else:
        # 尾端未掃完：不推進浮水印（下次重掃），誠實回報
        row.error_message = f"頁數超過單次上限（>{MAX_BATCHES * 100}），本次僅同步較新頁，其餘尚未同步"
    row.updated_at = now

    logger.info(f"Notion sync done: imported={imported}, duplicates={duplicates}, skipped={skipped}, errors={errors}, truncated={truncated}")
    return {"ok": True, "imported": imported, "duplicates": duplicates,
            "skipped": skipped, "errors": errors, "truncated": truncated}
