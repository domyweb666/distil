"""LearningPath — AI-generated ordered reading sequence for a SuperCluster domain."""
import uuid
from datetime import datetime
from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


class LearningPath(Base):
    __tablename__ = "learning_paths"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    supercluster_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("superclusters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # JSON array of draft_id strings, in recommended reading order
    ordered_draft_ids: Mapped[str] = mapped_column(Text, default="[]")
    # JSON array of explanation strings (parallel to ordered_draft_ids)
    step_explanations: Mapped[str] = mapped_column(Text, default="[]")
    generated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
