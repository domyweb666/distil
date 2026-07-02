"""
Plan B 平行層（Option C）：Leiden 聚類結果獨立存放，與舊 TopicCluster /
SuperCluster / Draft 完全並存、互不干擾。rebuild 時整表 wipe + rewrite。

舊質心路徑與 draft 歷史原封不動；由 config 的 use_leiden_clustering flag
決定 graph view 讀哪一層。
"""
import uuid
from datetime import datetime
from sqlalchemy import String, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


class LeidenAssignment(Base):
    __tablename__ = "leiden_assignments"

    note_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True
    )
    domain_idx: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    subtopic_idx: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # leiden = 圖內直接分群；fallback = 孤兒/小領域用最近錨點補歸
    source: Mapped[str] = mapped_column(String(16), default="leiden")


class LeidenCommunity(Base):
    """領域 / 子題的中繼資料。命名（name）留到階段 3 才補，預設 NULL。

    subtopic 層一列一個 (domain_idx, idx) 配對：領域與子題是兩次獨立分割，
    同一 subtopic_idx 會橫跨多個領域，名稱必須跟著配對走（與草稿定址一致）。
    domain 層的 domain_idx 恆為 NULL。
    """
    __tablename__ = "leiden_communities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    level: Mapped[str] = mapped_column(String(16), nullable=False)  # domain | subtopic
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    domain_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
