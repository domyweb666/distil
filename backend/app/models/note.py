import uuid
import json
from datetime import datetime
from sqlalchemy import String, Text, Integer, Float, DateTime, Boolean, Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.vector_sqlite import Vector
from app.db.session import Base
import enum


class SourceType(str, enum.Enum):
    text = "text"
    pdf = "pdf"
    image = "image"
    youtube = "youtube"
    podcast = "podcast"
    url = "url"
    notion = "notion"
    obsidian = "obsidian"
    evernote = "evernote"
    readwise = "readwise"
    apple_notes = "apple_notes"
    keep = "keep"


class NoteStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    linking_pending = "linking_pending"  # Stage 1 完成，等待 Stage 2 執行
    ready = "ready"
    error = "error"
    junk = "junk"      # AI 判斷為垃圾/亂碼，移至廢棄區等待人工審核
    duplicate = "duplicate"  # 與另一篇近重複、已併入（duplicate_of 指向留下那篇）；不進連結與分群


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    processed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(20), default="text")
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 內容去重指紋（normalize_for_hash + sha256）。統一匯入層用它做跨入口去重。
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # 近重複合併：status='duplicate' 時指向留下的那篇。不砍 row、保留 embedding，還原只要改回 status。
    duplicate_of: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # 連結規則版本戳（services/ai/connector.LINKING_VERSION）。NULL 或落後 = 還沒用現行規則連過，
    # relink worker 會低優先補跑；Stage 2 連結成功才蓋。
    linking_version: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # Embedding stored via pgvector
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    concept_count: Mapped[int] = mapped_column(Integer, default=0)
    abstract_weight: Mapped[float] = mapped_column(Float, default=0.0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)   # AI 自動生成的標題
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # 手動新建會先 clean 再入庫即為 True；另含「清理文字」、Capture、匯入等；Stage 1 僅處理 True
    text_cleaned: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    tags: Mapped[list["NoteTag"]] = relationship("NoteTag", back_populates="note", cascade="all, delete-orphan")
    attachments: Mapped[list["Attachment"]] = relationship("Attachment", back_populates="note", cascade="all, delete-orphan")  # type: ignore[name-defined]
    source_connections: Mapped[list["Connection"]] = relationship("Connection", foreign_keys="Connection.source_note_id", back_populates="source_note", cascade="all, delete-orphan")
    target_connections: Mapped[list["Connection"]] = relationship("Connection", foreign_keys="Connection.target_note_id", back_populates="target_note")
    cluster_memberships: Mapped[list["TopicClusterNote"]] = relationship("TopicClusterNote", back_populates="note", cascade="all, delete-orphan")


