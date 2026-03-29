import logging
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteOut
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()

def _note_to_out(note: Note) -> NoteOut:
    return NoteOut(
        id=note.id,
        raw_content=note.raw_content,
        processed_text=note.processed_text,
        title=note.title,
        summary=note.summary,
        source_type=note.source_type,
        source_url=note.source_url,
        concept_count=note.concept_count or 0,
        word_count=note.word_count or 0,
        status=note.status,
        has_embedding=note.embedding is not None,
        connection_count=0,
        error_message=note.error_message,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


@router.post("/webhook")
async def universal_capture_webhook(
    request: Request,
    authorization: Optional[str] = Header(None),
    x_telegram_bot_api_secret_token: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Universal webhook for frictionless capture.
    Handles Telegram Bot payloads, generic JSON (e.g. Browser Extensions, iOS Shortcuts),
    and plain text payloads, securely guarded by capture_api_token (if configured).
    """
    
    # 1. Verification / Authentication
    required_token = settings.capture_api_token
    if required_token:
        auth_header = authorization or ""
        bearer_token = auth_header.replace("Bearer ", "") if "Bearer" in auth_header else auth_header
        
        is_authenticated = (
            bearer_token == required_token or 
            x_telegram_bot_api_secret_token == required_token
        )
        if not is_authenticated:
            # Fallback to query parameter validation
            query_token = request.query_params.get("token")
            if query_token != required_token:
                raise HTTPException(status_code=401, detail="Unauthorized capture request")

    # 2. Parse Payload
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    extracted_text = ""
    source_url = None
    source_type = "text"

    # -- Scenario A: Telegram Webhook --
    if "message" in payload and isinstance(payload["message"], dict):
        message = payload["message"]
        extracted_text = message.get("text") or message.get("caption") or ""
        if not extracted_text:
            return {"status": "ignored", "reason": "No text content in Telegram message"}
            
    # -- Scenario B: Custom Third-Party (Browser Ext, iOS Shortcuts) --
    elif "content" in payload or "text" in payload:
        extracted_text = payload.get("content") or payload.get("text") or ""
        source_url = payload.get("url")
        if source_url:
            source_type = "url"
            
    else:
        # Fallback raw data parameter
        extracted_text = str(payload.get("data", ""))

    extracted_text = extracted_text.strip()
    
    if not extracted_text:
        return {"status": "ignored", "reason": "Extracted content is empty"}

    # Special logic: convert purely URL strings to "url" types automatically
    if extracted_text.startswith("http://") or extracted_text.startswith("https://"):
        if not source_url and len(extracted_text.split()) == 1:
            source_url = extracted_text
            source_type = "url"

    logger.info(f"Capture API received: type={source_type}, text_len={len(extracted_text)}")

    # 3. Create Note record
    note = Note(
        raw_content=extracted_text,
        source_type=source_type,
        source_url=source_url,
        status="pending",
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)

    # 4. Trigger processing queue in background
    from app.workers.tasks.process_note import process_upload
    asyncio.create_task(process_upload(note.id, None, None, None))
    
    return {
        "status": "success",
        "note_id": str(note.id),
        "note": _note_to_out(note).dict()
    }
