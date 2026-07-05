"""
Draft export to Word (.docx) and HTML.
"""
import io
import re
import logging
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.draft import Draft

logger = logging.getLogger(__name__)

router = APIRouter()


def _content_disposition(filename: str) -> str:
    """產生同時相容舊瀏覽器(ascii fallback)與 UTF-8 檔名的 Content-Disposition header。"""
    ascii_name = filename.encode("ascii", "ignore").decode().strip() or "download"
    quoted = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"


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
        headers={"Content-Disposition": _content_disposition(filename)},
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
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/{draft_id}/export/txt")
async def export_txt(draft_id: str, db: AsyncSession = Depends(get_db)):
    """匯出草稿為純文字（去掉 Markdown/HTML 標記）"""
    draft = await _get_draft(draft_id, db)
    plain = _markdown_to_plain(draft.content or "")
    filename = f"{_safe_title(draft.title)}.txt"
    return StreamingResponse(
        io.BytesIO(plain.encode("utf-8")),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/{draft_id}/export/html")
async def export_html(draft_id: str, db: AsyncSession = Depends(get_db)):
    """匯出草稿為可直接開啟／貼進網頁編輯器的 HTML 檔"""
    draft = await _get_draft(draft_id, db)
    try:
        doc = _markdown_to_html_doc(draft.title or "草稿", draft.content or "")
    except Exception as exc:
        logger.error(f"HTML export failed: {exc}")
        raise HTTPException(status_code=500, detail=f"匯出失敗：{exc}")
    filename = f"{_safe_title(draft.title)}.html"
    return StreamingResponse(
        io.BytesIO(doc.encode("utf-8")),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


async def _get_draft(draft_id: str, db: AsyncSession) -> Draft:
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return draft


def _safe_title(title: str | None) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", title or "draft")


def _markdown_to_plain(content: str) -> str:
    """把草稿內文轉成純文字：去 HTML、去 Markdown 標記，保留段落與注腳 [n]。"""
    text = _strip_html_keep_structure(content)          # HTML → markdown-ish
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)   # 標題 #
    text = text.replace("**", "")                        # 粗體標記
    text = re.sub(r'\*([^*\n]+)\*', r'\1', text)         # 斜體標記
    text = re.sub(r'^\s*>\s?', '', text, flags=re.MULTILINE)            # 引用 >
    text = re.sub(r'^\s*[-*_]{3,}\s*$', '', text, flags=re.MULTILINE)   # 分隔線
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _markdown_to_html_doc(title: str, content: str) -> str:
    """把草稿 Markdown 轉成自足的 HTML 文件（含 UTF-8 宣告與基本排版）。"""
    import html as _html
    import markdown as _md
    body = _md.markdown(content or "", extensions=["extra", "sane_lists", "nl2br"])
    safe = _html.escape(title or "草稿")
    return (
        '<!DOCTYPE html>\n<html lang="zh-Hant">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{safe}</title>\n'
        '<style>\n'
        'body{font-family:"Microsoft JhengHei","PingFang TC",-apple-system,sans-serif;'
        'max-width:720px;margin:40px auto;padding:0 20px;line-height:1.75;color:#1a1a1a;}\n'
        'h1,h2,h3{line-height:1.3;}\n'
        'blockquote{border-left:3px solid #ddd;margin:1em 0;padding-left:1em;color:#666;}\n'
        'img{max-width:100%;}\n'
        '</style>\n</head>\n<body>\n'
        f'{body}\n'
        '</body>\n</html>\n'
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
