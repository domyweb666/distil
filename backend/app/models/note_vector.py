"""非現役引擎的筆記向量：換引擎時的暫存區，也是換回去時的存底。

現役向量永遠在 notes.embedding；這張表只放「另一個引擎」算好的。
text_hash 是當時送去計算的文字指紋，內容改過就重算那一則。
"""
from sqlalchemy import ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class NoteVector(Base):
    __tablename__ = "note_vectors"

    note_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    text_hash: Mapped[str] = mapped_column(String(40), nullable=False)
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
