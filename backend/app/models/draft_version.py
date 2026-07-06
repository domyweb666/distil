import uuid
from datetime import datetime
from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


class DraftVersion(Base):
    """草稿版本紀錄 — 每次 AI 生成或用戶手動儲存都會留一筆"""
    __tablename__ = "draft_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("drafts.id", ondelete="CASCADE"), index=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    version_type: Mapped[str] = mapped_column(String(20), default="auto")  # "ai_generated" | "user_edit" | "auto"
    # 該快照關聯的動作補充；目前用於「風格潤飾前」記下套用的風格名（前端徽章顯示）
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
