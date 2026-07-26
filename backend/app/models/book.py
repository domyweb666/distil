import uuid
from datetime import datetime
from sqlalchemy import String, Text, Integer, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


class Book(Base):
    """書＝疊在草稿上的策展層（比照 Leiden 平行層的做法，不動 Note/Cluster/Draft）。

    由「架構師 pass」從一個 Leiden 領域的子題文章編出目錄；章節配的是 draft id，
    領域重建（domain_idx 漂移）不影響已編好的書。
    """
    __tablename__ = "books"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # 架構師給的一句話主線與目標讀者（目錄頁顯示；使用者可改）
    thesis: Mapped[str | None] = mapped_column(Text, nullable=True)
    reader: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 來源領域（僅供顯示與溯源；書建立後不再依賴 Leiden 編號）
    domain_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    domain_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # outline_generating → ready；架構師失敗記 error（last_error 給人話）
    status: Mapped[str] = mapped_column(String(24), default="outline_generating")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # {"titles": [候選書名], "unused": [{"draft_id","title","why"}]}
    meta: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    chapters: Mapped[list["BookChapter"]] = relationship(
        "BookChapter", back_populates="book", cascade="all, delete-orphan",
        order_by="BookChapter.position",
    )


class BookChapter(Base):
    __tablename__ = "book_chapters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    book_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # normal = 一般章（吃配的文章）；synthesis = 全書統整章（吃其他章的骨架，
    # 類似 SEO 主題群的 pillar：把各章串成一張主題地圖，放書尾）
    kind: Mapped[str] = mapped_column(String(16), default="normal")
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # 這章要讓讀者搞懂什麼（架構師產出；使用者可改；生成時餵給寫手）
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 配給這章的來源文章（draft id 列表；允許跨章重用同一篇）
    article_ids: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # 架構師標記的素材缺口說明（有值代表這章素材不足，先佔位）
    gap: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pending → generating → ready / error
    status: Mapped[str] = mapped_column(String(20), default="pending")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())

    book: Mapped["Book"] = relationship("Book", back_populates="chapters")
