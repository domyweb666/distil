"""關鍵字相似度的 trigram 側表（取代 PG 時代的 GIN trigram 索引）。

每則筆記的 title / summary 預先切成 trigram 存起來，查詢改成純 SQL 聚合，
不必每次全表呼叫 Python 的 similarity()。維護與查詢都在
``app/services/note_trigram_index.py``。
"""
from sqlalchemy import Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class NoteTrigramKey(Base):
    """note_id ↔ 小整數 key 的對照，順便記每個欄位的 trigram 個數（算分母用）。"""

    __tablename__ = "note_trigram_keys"

    key: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    # title + summary 的雜湊：對得上就代表側表沒過期，不用重寫
    src_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    n_title: Mapped[int] = mapped_column(Integer, nullable=False)
    n_summary: Mapped[int] = mapped_column(Integer, nullable=False)


class NoteTrigram(Base):
    """一列 = 某則筆記的某個欄位含有某個 trigram。

    WITHOUT ROWID + 主鍵以 tri 開頭：資料本身就是照 trigram 排好的索引。
    另外的 key 索引只給「刪掉某則筆記的舊列」用（否則要全表掃）。
    """

    __tablename__ = "note_trigrams"
    __table_args__ = (
        Index("idx_note_trigrams_key", "key"),
        {"sqlite_with_rowid": False},
    )

    tri: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    field: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # 0 = title, 1 = summary
