"""
Bulk import API endpoint.

Accepts:
  - ZIP file (Notion / Google Keep / Obsidian vault / Evernote via zip / generic)
  - ENEX file (Evernote native export)
  - JSON file (Readwise API export)
  - CSV file (Readwise CSV export)
"""
import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter()

_SOURCE_TO_TYPE = {
    "keep": "keep",
    "notion": "notion",
    "obsidian": "obsidian",
    "evernote": "evernote",
    "readwise": "readwise",
    "apple_notes": "apple_notes",
    "generic": "text",
}


class ImportResult(BaseModel):
    total_found: int
    imported: int
    skipped: int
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
            parsed_notes = parse_enex(content)
        elif fname.endswith(".json") or fname.endswith(".csv"):
            from app.services.ingestion.readwise_parser import parse_readwise
            parsed_notes = parse_readwise(content, filename=fname)
        else:
            from app.services.ingestion.bulk_import import parse_zip
            parsed_notes = parse_zip(content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not parsed_notes:
        raise HTTPException(status_code=422, detail="找不到可匯入的筆記")

    note_ids: list[str] = []
    skipped = 0

    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.models.tag import Tag, NoteTag
    from app.models.attachment import Attachment
    from app.services.ingestion.text_cleaner import clean_text
    from app.config import get_uploads_dir
    from pathlib import Path
    from sqlalchemy import select

    uploads_dir = get_uploads_dir()

    async with AsyncSessionLocal() as db:
        tag_cache: dict[str, str] = {}

        for item in parsed_notes:
            text = (item.get("content") or "").strip()
            text = clean_text(text)
            if not text or len(text) < 10:
                skipped += 1
                continue

            source = item.get("source", "generic")
            source_type = _SOURCE_TO_TYPE.get(source, "text")
            fallback_title = (item.get("title") or "").strip()[:200] or None
            source_url = (item.get("source_url") or "").strip()[:2048] or None

            note = Note(
                raw_content=text,
                source_type=source_type,
                title=fallback_title,
                source_url=source_url,
                status="pending",
                text_cleaned=True,
            )
            db.add(note)
            await db.flush()

            # Attach frontmatter / export tags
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

            # Save binary attachments (Evernote resources)
            for att in (item.get("attachments") or []):
                try:
                    raw_bytes: bytes = att["data"]
                    filename: str = att["filename"]
                    dest = uploads_dir / f"{uuid.uuid4().hex}_{filename}"
                    dest.write_bytes(raw_bytes)
                    db.add(Attachment(
                        note_id=note.id,
                        filename=filename,
                        file_path=str(dest),
                        mime_type=att.get("mime_type"),
                        size=len(raw_bytes),
                        created_at=datetime.utcnow().isoformat(),
                    ))
                except Exception as exc:
                    logger.warning(f"Failed to save attachment for note {note.id}: {exc}")

            note_ids.append(note.id)

        await db.commit()

    return ImportResult(
        total_found=len(parsed_notes),
        imported=len(note_ids),
        skipped=skipped,
        note_ids=note_ids,
    )
