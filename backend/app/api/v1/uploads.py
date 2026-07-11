import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
import asyncio

from app.db.session import get_db
from app.models.note import Note
from app.schemas.note import NoteOut
from app.config import get_uploads_dir

router = APIRouter()

ALLOWED_TYPES = {
    "application/pdf": "pdf",
    "image/jpeg": "image",
    "image/png": "image",
    "image/webp": "image",
    "image/gif": "image",
}

# 單檔上限（與匯入端點的 200MB 對齊概念，但 PDF/圖片給 100MB）：
# 沒有上限時 file.read() 會把整包吃進記憶體，誤拖 2GB 掃描 PDF 可能把單機後端 OOM。
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024


@router.post("", response_model=NoteOut, status_code=201)
async def upload_file(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail=f"Unsupported file type: {file.content_type}")

    source_type = ALLOWED_TYPES[file.content_type]
    content = await file.read()
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"檔案過大（{len(content) // (1024*1024)}MB），上限 {_MAX_UPLOAD_BYTES // (1024*1024)}MB。",
        )

    # Save file locally
    ext = Path(file.filename or "upload").suffix or ".bin"
    file_id = str(uuid.uuid4())
    file_path = get_uploads_dir() / f"{file_id}{ext}"
    file_path.write_bytes(content)

    note = Note(
        raw_content=f"[Uploaded file: {file.filename}]",
        source_type=source_type,
        file_path=str(file_path),
        status="pending",
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)

    from app.workers.tasks.process_note import process_upload
    asyncio.create_task(process_upload(note.id, content, file.filename, file.content_type))

    return _note_to_out(note)


def _reject_ssrf_url(url: str) -> None:
    """伺服器端會抓取的 URL（podcast→yt-dlp、url→HTTP GET）先擋內網/loopback，
    避免被當成 SSRF 跳板探測內網或其他 localhost 服務（跨站已由 main 中介層擋，這是縱深防護）。"""
    import ipaddress
    import socket
    from urllib.parse import urlparse

    parsed = urlparse(url if "://" in url else "https://" + url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="只接受 http/https URL")
    host = parsed.hostname
    if not host:
        raise HTTPException(status_code=400, detail="無效的 URL")
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        raise HTTPException(status_code=400, detail="無法解析主機")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise HTTPException(status_code=400, detail="拒絕抓取內網/本機位址")


@router.post("/url", response_model=NoteOut, status_code=201)
async def upload_url(
    url: str = Form(...),
    source_type: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    if source_type not in ("youtube", "podcast", "url"):
        raise HTTPException(status_code=400, detail="source_type must be youtube, podcast, or url")
    _reject_ssrf_url(url)

    note = Note(
        raw_content=f"[URL: {url}]",
        source_type=source_type,
        source_url=url,
        status="pending",
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)

    from app.workers.tasks.process_note import process_upload
    asyncio.create_task(process_upload(note.id, None, None, None))

    return _note_to_out(note)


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
        text_cleaned=bool(note.text_cleaned),
        created_at=note.created_at,
        updated_at=note.updated_at,
    )
