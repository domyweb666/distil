import uuid
from datetime import datetime
from sqlalchemy import String, Text, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    # ondelete SET NULL：刪 cluster 時把草稿的 cluster_id 清空而非留孤兒外鍵
    # （新建 DB 才生效；既有 DB 的 FK 約束不會被 create_all 追改）
    cluster_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("topic_clusters.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_type: Mapped[str] = mapped_column(String(20), default="article")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # 跨叢集 insight（draft_type="insight" 新版）用：[seed_id, peer1_id, ...]；article/gap/contradiction 留 NULL
    cluster_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # 生成溯源（JSON）。Leiden article/gap/contradiction 記 {"pair":[d,s],"note_ids":[...]}，
    # 切塊文章多記 {"part":i,"parts_total":k}；insight 記 {"pairs":[[d,s],...],"note_ids":聯集}；
    # compilation 記 {"domain_idx","domain_name","source_draft_ids","fingerprint"}。
    # 用途：跨 Leiden 重建的去重（note 集合覆蓋率，不吃編號漂移）與領域綜述過期偵測。
    # none_as_null=True：呼叫端明確傳 None 時落庫為 SQL NULL 而非 JSON 'null'，
    # 否則該草稿會同時躲過 meta 覆蓋率與 marker fallback 兩套去重（隱形草稿）。
    meta: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    cluster: Mapped["TopicCluster"] = relationship("TopicCluster", back_populates="drafts")
