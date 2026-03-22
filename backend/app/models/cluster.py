import uuid
import json
from datetime import datetime
from sqlalchemy import String, Float, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


class TopicCluster(Base):
    __tablename__ = "topic_clusters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    centroid_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    concept_score: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="growing")
    last_updated: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    note_memberships: Mapped[list["TopicClusterNote"]] = relationship("TopicClusterNote", back_populates="cluster", cascade="all, delete-orphan")
    drafts: Mapped[list["Draft"]] = relationship("Draft", back_populates="cluster")

    @property
    def centroid(self) -> list[float] | None:
        if self.centroid_json:
            return json.loads(self.centroid_json)
        return None

    @centroid.setter
    def centroid(self, value: list[float] | None):
        self.centroid_json = json.dumps(value) if value is not None else None


class TopicClusterNote(Base):
    __tablename__ = "topic_cluster_notes"

    cluster_id: Mapped[str] = mapped_column(String(36), ForeignKey("topic_clusters.id", ondelete="CASCADE"), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(36), ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True)
    membership: Mapped[float] = mapped_column(Float, default=1.0)

    cluster: Mapped["TopicCluster"] = relationship("TopicCluster", back_populates="note_memberships")
    note: Mapped["Note"] = relationship("Note", back_populates="cluster_memberships")
