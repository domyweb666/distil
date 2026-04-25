import uuid
from datetime import datetime
from sqlalchemy import String, Text, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    cluster_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("topic_clusters.id"), nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_type: Mapped[str] = mapped_column(String(20), default="article")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # 跨叢集 insight（draft_type="insight" 新版）用：[seed_id, peer1_id, ...]；article/gap/contradiction 留 NULL
    cluster_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    cluster: Mapped["TopicCluster"] = relationship("TopicCluster", back_populates="drafts")
