"""
Bulk import API endpoint.
Accepts a ZIP file and creates notes from all parseable files inside.
"""
import logging
from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter()


class ImportResult(BaseModel):
    total_found: int
    imported: int
    skipped: int
    note_ids: list[str]


@router.post("", response_model=ImportResult)
async def bulk_import(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=415, detail="請上傳 ZIP 格式的檔案")

    content = await file.read()
    if len(content) > 200 * 1024 * 1024:  # 200MB limit
        raise HTTPException(status_code=413, detail="ZIP 檔案太大（上限 200MB）")

    try:
        from app.services.ingestion.bulk_import import parse_zip
        parsed_notes = parse_zip(content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not parsed_notes:
        raise HTTPException(status_code=422, detail="ZIP 內找不到可匯入的筆記")

    # Create notes in DB and enqueue AI processing
    note_ids = []
    skipped = 0

    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.services.ingestion.text_cleaner import clean_text

    async with AsyncSessionLocal() as db:
        for item in parsed_notes:
            text = item.get("content", "").strip()
            text = clean_text(text)
            if not text or len(text) < 10:
                skipped += 1
                continue

            note = Note(
                raw_content=text,
                source_type="text",
                status="pending",
                text_cleaned=True,
            )
            db.add(note)
            await db.flush()
            note_ids.append(note.id)

        await db.commit()

    # 筆記已為 pending；由 queue_manager 背景 worker 依序分析，避免匯入大量筆記時並行打爆 API。

    return ImportResult(
        total_found=len(parsed_notes),
        imported=len(note_ids),
        skipped=skipped,
        note_ids=note_ids,
    )
