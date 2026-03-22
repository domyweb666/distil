import uuid
from datetime import datetime
from pydantic import BaseModel
from app.models.note import SourceType, NoteStatus


class NoteCreate(BaseModel):
    raw_content: str
    source_type: SourceType = SourceType.text
    source_url: str | None = None


class NoteUpdate(BaseModel):
    raw_content: str | None = None


class NoteOut(BaseModel):
    id: uuid.UUID
    raw_content: str
    processed_text: str | None
    title: str | None
    summary: str | None
    source_type: SourceType
    source_url: str | None
    concept_count: int
    word_count: int
    status: NoteStatus
    has_embedding: bool = False       # 是否已完成語意向量（Stage 2）
    connection_count: int = 0         # 與其他筆記的連結數
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class NoteList(BaseModel):
    items: list[NoteOut]
    total: int
    page: int
    size: int
