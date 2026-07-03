"""
Word .docx 文字抽取（python-docx，已在 requirements）。
抽段落 + 表格文字；.doc（舊二進位格式）不支援，由呼叫端當 unsupported_ext 處理。
"""
import io
import logging

logger = logging.getLogger(__name__)


def extract_docx_text(content: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(content))
    parts: list[str] = []

    for para in doc.paragraphs:
        t = (para.text or "").strip()
        if t:
            parts.append(t)

    # 表格：逐列以 " | " 串接儲存格
    for table in doc.tables:
        for row in table.rows:
            cells = [(_cell_text(c)).strip() for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                parts.append(line)

    return "\n".join(parts).strip()


def _cell_text(cell) -> str:
    return "\n".join(p.text for p in cell.paragraphs)
