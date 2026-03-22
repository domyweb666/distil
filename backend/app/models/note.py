import uuid
import json
from datetime import datetime
from sqlalchemy import String, Text, Integer, Float, DateTime, Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base
import enum


class SourceType(str, enum.Enum):
    text = "text"
    pdf = "pdf"
    image = "image"
    youtube = "youtube"
    podcast = "podcast"
    url = "url"


class NoteStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    error = "error"
    junk = "junk"      # AI 判斷為垃圾/亂碼，移至廢棄區等待人工審核


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    processed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(20), default="text")
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Embedding stored as JSON text: "[0.1, 0.2, ...]"
    embedding_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    concept_count: Mapped[int] = mapped_column(Integer, default=0)
    abstract_weight: Mapped[float] = mapped_column(Float, default=0.0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)   # AI 自動生成的標題
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    tags: Mapped[list["NoteTag"]] = relationship("NoteTag", back_populates="note", cascade="all, delete-orphan")
    source_connections: Mapped[list["Connection"]] = relationship("Connection", foreign_keys="Connection.source_note_id", back_populates="source_note", cascade="all, delete-orphan")
    target_connections: Mapped[list["Connection"]] = relationship("Connection", foreign_keys="Connection.target_note_id", back_populates="target_note")
    cluster_memberships: Mapped[list["TopicClusterNote"]] = relationship("TopicClusterNote", back_populates="note", cascade="all, delete-orphan")

    @property
    def embedding(self) -> list[float] | None:
        if self.embedding_json:
            return json.loads(self.embedding_json)
        return None

    @embedding.setter
    def embedding(self, value: list[float] | None):
        self.embedding_json = json.dumps(value) if value is not None else None
