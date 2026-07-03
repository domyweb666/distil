"""
Bulk import API endpoint.

Accepts:
  - ZIP file (Notion / Google Keep / Obsidian vault / Evernote via zip / generic)
  - ENEX file (Evernote native export)
  - JSON file (Readwise API export)
  - CSV file (Readwise CSV export)

透明化契約：total_found = 使用者實際提交的項目數（存活 + 所有被丟棄的），
且每個「沒進來」的項目都在 details 裡帶具名理由，不再有靜默消失。
不變量：total_found == imported + duplicates + skipped + dropped。
"""
import logging
from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel

from app.services.ingestion.ingest import (
    ingest_note, ParseResult, DropRecord, DropReason, REASON_LABELS,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_SOURCE_TO_TYPE = {
    "keep": "keep",
    "notion": "notion",
    "obsidian": "obsidian",
    "evernote": "evernote",
    "readwise": "readwise",
    "apple_notes": "apple_notes",
    "image": "image",
    "generic": "text",
}

# details / warnings 上限，避免超大匯入把回應塞爆
_MAX_DETAILS = 300

# 這些理由屬「略過」（曾是筆記但被判空/垃圾/重複）；其餘 parse 階段理由屬「丟棄」
_SKIP_REASONS = {DropReason.EMPTY_CONTENT, DropReason.JUNK}


class DroppedItem(BaseModel):
    name: str
    reason: str
    label: str
    detail: str = ""


class ImportResult(BaseModel):
    total_found: int
    imported: int
    duplicates: int
    skipped: int
    dropped: int
    attachments_saved: int
    attachments_failed: int
    by_reason: dict[str, int]
    details: list[DroppedItem]
    warnings: list[DroppedItem]
    note_ids: list[str]


@router.post("", response_model=ImportResult)
async def bulk_import(file: UploadFile = File(...)):
    fname = (file.filename or "").lower()

    allowed = (".zip", ".enex", ".json", ".csv")
    if not any(fname.endswith(ext) for ext in allowed):
        raise HTTPException(status_code=415, detail="請上傳 ZIP、ENEX、JSON 或 CSV 格式的檔案")

    content = await file.read()
    if len(content) > 200 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="檔案太大（上限 200MB）")

    try:
        if fname.endswith(".enex"):
            from app.services.ingestion.evernote_parser import parse_enex
            parsed = parse_enex(content)
        elif fname.endswith(".json") or fname.endswith(".csv"):
            from app.services.ingestion.readwise_parser import parse_readwise
            parsed = parse_readwise(content, filename=fname)
        else:
            from app.services.ingestion.bulk_import import parse_zip
            parsed = parse_zip(content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not isinstance(parsed, ParseResult):
        # 防禦：理論上三個 parser 都回 ParseResult
        parsed = ParseResult(notes=list(parsed or []))

    if parsed.submitted == 0:
        raise HTTPException(status_code=422, detail="找不到可匯入的筆記")

    from app.db.session import AsyncSessionLocal
    from app.config import get_uploads_dir

    uploads_dir = get_uploads_dir()

    note_ids: list[str] = []
    imported = duplicates = skipped = 0
    att_saved = att_failed = 0
    # parse 階段的丟棄先收進來（unsupported_ext / parse_error / ocr_failed / nested / empty）
    dropped_records: list[DropRecord] = list(parsed.dropped)
    warnings: list[DropRecord] = []

    async with AsyncSessionLocal() as db:
        seen_hashes: set[str] = set()
        tag_cache: dict[str, str] = {}

        for item in parsed.notes:
            title = (item.get("title") or "").strip() or "(未命名)"
            source = item.get("source", "generic")
            source_type = _SOURCE_TO_TYPE.get(source, "text")
            flags = item.get("_flags") or []
            flag_detail = item.get("_flag_detail", "")

            try:
                async with db.begin_nested():
                    outcome = await ingest_note(
                        db,
                        raw_content=item.get("content") or "",
                        source_type=source_type,
                        title=item.get("title"),
                        source_url=item.get("source_url"),
                        tags=item.get("tags") or [],
                        attachments=item.get("attachments") or [],
                        uploads_dir=uploads_dir,
                        already_clean=False,
                        run_garbage_check=True,
                        dedup=True,
                        seen_hashes=seen_hashes,
                        tag_cache=tag_cache,
                    )
            except Exception as e:
                logger.warning(f"Ingest failed for '{title}': {e}")
                dropped_records.append(DropRecord(title, DropReason.PARSE_ERROR, str(e)))
                continue

            if outcome.status == "created":
                imported += 1
                note_ids.append(outcome.note_id)
                att_saved += outcome.attachments_saved
                att_failed += outcome.attachments_failed
                # savepoint 已成功提交，此時才把 hash 記入同批去重集（避免回滾殘留）
                if outcome.content_hash:
                    seen_hashes.add(outcome.content_hash)
                if outcome.attachments_failed:
                    warnings.append(DropRecord(title, DropReason.ATTACHMENT_FAILED,
                                               f"{outcome.attachments_failed} 個附件存檔失敗"))
                if outcome.heavily_cleaned:
                    warnings.append(DropRecord(title, DropReason.HEAVILY_CLEANED,
                                               "清洗後內容大幅刪減，請確認正文未被誤刪"))
                for fl in flags:
                    warnings.append(DropRecord(title, fl, flag_detail))
            elif outcome.status == "duplicate":
                duplicates += 1
                dropped_records.append(DropRecord(title, DropReason.DUPLICATE, outcome.detail))
            else:  # skipped (empty / junk)
                skipped += 1
                dropped_records.append(DropRecord(title, outcome.reason, outcome.detail))

        await db.commit()

    # ─ 彙整回報 ─
    # 顯示桶全部從 by_reason 導出，保證彼此不重疊、且加總等於未匯入總數。
    by_reason: dict[str, int] = {}
    for rec in dropped_records:
        by_reason[rec.reason] = by_reason.get(rec.reason, 0) + 1

    duplicates_ct = by_reason.get(DropReason.DUPLICATE, 0)
    skipped_ct = sum(c for r, c in by_reason.items() if r in _SKIP_REASONS)
    dropped_ct = sum(
        c for r, c in by_reason.items() if r not in _SKIP_REASONS and r != DropReason.DUPLICATE
    )

    details = [DroppedItem(**rec.as_dict()) for rec in dropped_records[:_MAX_DETAILS]]
    warn_items = [DroppedItem(**rec.as_dict()) for rec in warnings[:_MAX_DETAILS]]

    # total_found = 使用者實際提交的項目數 = 已匯入 + 所有未匯入（含 parse 階段的空/垃圾/不支援）
    # 恆等於 imported + duplicates + skipped + dropped，因為 dropped_records 每個未匯入項各佔一筆。
    total_found = imported + len(dropped_records)

    return ImportResult(
        total_found=total_found,
        imported=imported,
        duplicates=duplicates_ct,
        skipped=skipped_ct,
        dropped=dropped_ct,
        attachments_saved=att_saved,
        attachments_failed=att_failed,
        by_reason=by_reason,
        details=details,
        warnings=warn_items,
        note_ids=note_ids,
    )
