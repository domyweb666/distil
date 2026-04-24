"""DraftPrerequisite — directed prerequisite edge between article drafts.

source IS A PREREQUISITE OF target:
  i.e. understanding `source` helps the reader grasp `target`.
"""
import uuid
from sqlalchemy import String, Text, Float, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


class DraftPrerequisite(Base):
    __tablename__ = "draft_prerequisites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_draft_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("drafts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_draft_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("drafts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    strength: Mapped[float] = mapped_column(Float, default=1.0)
