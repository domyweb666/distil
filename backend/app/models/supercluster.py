"""SuperCluster (領域層) — aggregates TopicClusters by centroid similarity.

建立在 TopicCluster 之上的一層：把語意接近的叢集收斂成 ~50–200 個「領域」，
讓用戶可以用 chip filter 快速瀏覽。只儲存 centroid（領域中心）、快取的子叢集數、
以及子叢集 concept_score 的總和；筆記關係透過 TopicCluster 間接取得。
"""
import uuid
from datetime import datetime
from sqlalchemy import String, Float, Integer, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.db.vector_sqlite import Vector
from app.db.session import Base


class SuperCluster(Base):
    __tablename__ = "superclusters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    centroid: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    cluster_count: Mapped[int] = mapped_column(Integer, default=0)
    concept_score: Mapped[float] = mapped_column(Float, default=0.0)
    last_rebuilt_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    # 領域覆蓋盤點（on-demand）：Claude 對整個領域做「還缺哪些面向」的結果。
    # 注意：rebuild 會重建 supercluster（id 變動），此欄位隨之失效，屬預期行為。
    coverage_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    coverage_generated_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
