"""問問（AI 對話）的歷史。

以前只存前端 localStorage：桌面版 WebView2 的 localStorage 跟著 origin（含埠）走，
殼層每次啟動隨機埠，對話每次重開都歸零（2026-11-01 移進 SQLite）。
messages 存 JSON 字串：對話是整段讀寫、不會對單則訊息做查詢，不值得拆表。
"""
import json
from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    # 前端產的 UUID（crypto.randomUUID），不由後端配
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="新對話")
    messages_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=lambda: datetime.utcnow().isoformat())

    @property
    def messages(self) -> list[dict]:
        try:
            data = json.loads(self.messages_json)
        except Exception:
            return []
        return data if isinstance(data, list) else []

    @messages.setter
    def messages(self, value: list[dict]) -> None:
        self.messages_json = json.dumps(value, ensure_ascii=False)
