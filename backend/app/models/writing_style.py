import uuid
from datetime import datetime
from sqlalchemy import String, Text, Float, Integer, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


class WritingStyle(Base):
    """使用者提供的文稿樣本 → Claude 萃取出的「風格畫像」。

    沒有真正的模型訓練：`style_profile` 是 Claude 讀 `sample_text` 後產出的結構化
    風格描述（語氣、句式、慣用詞、標點、開頭/收尾習慣、招牌手法）。`readiness`
    是綜合進度百分比（樣本量 × Claude 對特徵鮮明度的信心），給前端顯示「抓到幾成」。
    """
    __tablename__ = "writing_styles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    # 命名前為 None；命名後才會出現在草稿「風格潤飾」的選單
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # 累積的原始文稿樣本（多篇以分隔線串接）
    sample_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sample_char_count: Mapped[int] = mapped_column(Integer, default=0)
    # Claude 萃取的結構化風格畫像 dict（tone / sentence_style / vocabulary / ...）
    style_profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 使用者明訂的固定規則（獨立於 style_profile：重新訓練、整批換樣本都不會動到）
    user_rules: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 綜合進度 0–100
    readiness: Mapped[float] = mapped_column(Float, default=0.0)
    # Claude 對「樣本還缺什麼」的一句話提示
    readiness_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # draft = 尚在蒐集/未命名；ready = 已命名可用於潤飾
    status: Mapped[str] = mapped_column(String(20), default="draft")
    created_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
    updated_at: Mapped[str] = mapped_column(String(32), default=lambda: datetime.utcnow().isoformat())
