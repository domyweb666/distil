"""
Draft export to Word (.docx) and HTML.
"""
import io
import re
import logging
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.draft import Draft

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/{draft_id}/export/docx")
async def export_docx(draft_id: str, db: AsyncSession = Depends(get_db)):
    """匯出草稿為 Word 文件"""
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    try:
        doc_bytes = _build_docx(draft.title or "草稿", draft.content or "")
    except Exception as exc:
        logger.error(f"DOCX export failed: {exc}")
        raise HTTPException(status_code=500, detail=f"匯出失敗：{exc}")

    safe_title = re.sub(r'[\\/:*?"<>|]', "_", draft.title or "draft")
    filename = f"{safe_title}.docx"

    return StreamingResponse(
        io.BytesIO(doc_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{draft_id}/export/md")
async def export_md(draft_id: str, db: AsyncSession = Depends(get_db)):
    """匯出草稿為 Markdown 文件"""
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    content = draft.content or ""
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", draft.title or "draft")
    filename = f"{safe_title}.md"

    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _build_docx(title: str, content: str) -> bytes:
    """把 Markdown/HTML 內容轉成 Word 文件"""
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    # 設定預設字型
    style = doc.styles["Normal"]
    font = style.font
    font.name = "Microsoft JhengHei"  # 微軟正黑體
    font.size = Pt(11)

    # 標題
    heading = doc.add_heading(title, level=0)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # 解析內容（支援 Markdown 和 HTML 混合）
    # 先清理 HTML 標籤，轉為純文字 + Markdown
    clean = _strip_html_keep_structure(content)

    # 跳過第一行如果是標題（避免重複）
    lines = clean.split("\n")
    start = 0
    if lines and lines[0].startswith("# "):
        start = 1

    in_blockquote = False
    source_section = False

    for line in lines[start:]:
        stripped = line.strip()

        # 空行
        if not stripped:
            in_blockquote = False
            continue

        # 分隔線
        if stripped in ("---", "***", "___"):
            doc.add_paragraph("").paragraph_format.space_after = Pt(6)
            source_section = True  # 分隔線後面通常是來源區塊
            continue

        # 標題
        if stripped.startswith("## 來源筆記"):
            h = doc.add_heading("來源筆記", level=2)
            run = h.runs[0] if h.runs else h.add_run()
            run.font.color.rgb = RGBColor(100, 100, 100)
            continue

        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
            continue
        if stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
            continue

        # 來源區塊中的粗體標題
        if source_section and stripped.startswith("**") and "**" in stripped[2:]:
            # **來源 1**｜標題
            text = stripped.replace("**", "")
            p = doc.add_paragraph()
            run = p.add_run(text)
            run.bold = True
            run.font.size = Pt(10)
            run.font.color.rgb = RGBColor(80, 80, 80)
            continue

        # 引用
        if stripped.startswith("> "):
            text = stripped[2:]
            p = doc.add_paragraph(style="Quote") if "Quote" in [s.name for s in doc.styles] else doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.5)
            run = p.add_run(text)
            run.font.size = Pt(10)
            run.font.color.rgb = RGBColor(100, 100, 100)
            run.italic = True
            in_blockquote = True
            continue

        # 注腳標記 [1] [2] → 上標
        p = doc.add_paragraph()
        _add_text_with_footnotes(p, stripped)

    # 儲存到 bytes
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _strip_html_keep_structure(html: str) -> str:
    """移除 HTML 標籤但保留結構（標題、段落、引用）"""
    import re
    # 移除 <span> 等 inline 標籤但保留內容
    text = re.sub(r'<span[^>]*>', '', html)
    text = text.replace('</span>', '')
    text = re.sub(r'<div[^>]*>', '\n', text)
    text = text.replace('</div>', '')
    # 移除其他 HTML 標籤
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = re.sub(r'</?p>', '\n', text)
    text = re.sub(r'<h([1-3])[^>]*>(.*?)</h\1>', lambda m: '#' * int(m.group(1)) + ' ' + m.group(2), text)
    text = re.sub(r'<strong>(.*?)</strong>', r'**\1**', text)
    text = re.sub(r'<em>(.*?)</em>', r'*\1*', text)
    text = re.sub(r'<blockquote[^>]*>(.*?)</blockquote>', lambda m: '> ' + m.group(1).strip(), text, flags=re.DOTALL)
    # 清除剩餘標籤
    text = re.sub(r'<[^>]+>', '', text)
    # 清理多餘空行
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _add_text_with_footnotes(paragraph, text: str):
    """把文字中的 [1] [2] 標記轉為上標格式"""
    from docx.shared import Pt, RGBColor
    import re

    parts = re.split(r'(\[\d+\])', text)
    for part in parts:
        if not part:
            continue
        run = paragraph.add_run(part)
        if re.match(r'\[\d+\]', part):
            run.font.superscript = True
            run.font.size = Pt(8)
            run.font.color.rgb = RGBColor(37, 99, 235)  # 藍色
        else:
            # 處理 **粗體** 和 *斜體*
            if part.startswith("**") and part.endswith("**"):
                run.text = part[2:-2]
                run.bold = True
            elif part.startswith("*") and part.endswith("*"):
                run.text = part[1:-1]
                run.italic = True
