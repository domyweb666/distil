import uuid
from datetime import datetime
from sqlalchemy import String, Text, Float, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


class Connection(Base):
    __tablename__ = "connections"
    __table_args__ = (UniqueConstraint("source_note_id", "target_note_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_note_id: Mapped[str] = mapped_column(String(36), ForeignKey("notes.id", ondelete="CASCADE"), nullable=False)
    target_note_id: Mapped[str] = mapped_column(String(36), ForeignKey("notes.id", ondelete="CASCADE"), nullable=False)
    connection_type: Mapped[str] = mapped_column(String(50), nullable=False)
    strength: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    source_note: Mapped["Note"] = relationship("Note", foreign_keys=[source_note_id], back_populates="source_connections")
    target_note: Mapped["Note"] = relationship("Note", foreign_keys=[target_note_id], back_populates="target_connections")
