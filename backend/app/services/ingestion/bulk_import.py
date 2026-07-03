"""
Bulk import from:
- Notion export (ZIP containing .md or .html files)
- Google Keep export (Google Takeout ZIP with .json files)
- Apple Notes export (HTML files with Cocoa HTML Writer meta tag)
- Obsidian / Logseq vault (ZIP of .md files with YAML frontmatter)
- Generic ZIP of .txt / .md / .pdf / .html / .docx / .rtf / .csv / 圖片 files
- 巢狀 ZIP（Google Takeout 等）會遞迴解開（有深度上限）

回傳統一的 ParseResult：notes（存活）+ dropped（每個被丟棄的檔案都有具名理由），
讓上層能把「提交了幾個、丟了哪些、為什麼」完整回報，而不是靜默消失。
"""
import io
import json
import logging
import zipfile
import re
from pathlib import Path

from app.services.ingestion.ingest import ParseResult, DropRecord, DropReason
from app.services.ingestion.text_cleaner import decode_bytes

logger = logging.getLogger(__name__)

MAX_ZIP_DEPTH = 3  # 巢狀壓縮檔遞迴上限
MAX_TOTAL_UNCOMPRESSED = 500 * 1024 * 1024   # 解壓後累計上限，擋 zip bomb（壓縮檔可膨脹數千倍）
MAX_ENTRY_UNCOMPRESSED = 100 * 1024 * 1024   # 單一 entry 解壓上限

_TEXT_EXTS = {".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx", ".rtf", ".csv"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}


def parse_zip(content: bytes, _depth: int = 0, _budget: list | None = None) -> ParseResult:
    """解析 ZIP，回傳 ParseResult（notes + dropped）。遞迴處理巢狀 ZIP。
    _budget 是可變單元素 list，讓巢狀各層共用同一份解壓總量預算（擋 zip bomb）。"""
    result = ParseResult()
    if _budget is None:
        _budget = [MAX_TOTAL_UNCOMPRESSED]
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise ValueError("不是有效的 ZIP 檔案")

    def _too_big(nm: str) -> bool:
        """讀取前檢查宣告解壓大小；超過單檔或剩餘預算就丟棄並回 True。"""
        try:
            declared = zf.getinfo(nm).file_size
        except Exception:
            return False
        if declared > MAX_ENTRY_UNCOMPRESSED or declared > _budget[0]:
            result.dropped.append(DropRecord(nm, DropReason.NESTED_TRUNCATED,
                                             f"解壓後過大（約 {declared} bytes），疑似 zip bomb"))
            return True
        _budget[0] -= declared
        return False

    with zf:
        names = zf.namelist()
        source = _detect_source(names)
        logger.info(f"Detected import source: {source}, files: {len(names)}, depth={_depth}")

        for name in names:
            if name.endswith("/"):
                continue
            base = Path(name).name
            # 略過 macOS / OS 產生的雜訊檔
            if base.startswith("._") or base in (".DS_Store", "Thumbs.db", "desktop.ini"):
                continue

            ext = Path(name).suffix.lower()

            # 巢狀 ZIP：遞迴（有深度上限）
            if ext == ".zip":
                if _depth >= MAX_ZIP_DEPTH:
                    result.dropped.append(DropRecord(name, DropReason.NESTED_TRUNCATED, f"深度 > {MAX_ZIP_DEPTH}"))
                    continue
                if _too_big(name):
                    continue
                try:
                    inner = zf.read(name)
                    result.extend(parse_zip(inner, _depth=_depth + 1, _budget=_budget))
                except Exception as e:
                    result.dropped.append(DropRecord(name, DropReason.PARSE_ERROR, str(e)))
                continue

            # 不支援的副檔名 → 記為 unsupported（可見，不再靜默）
            if ext not in _TEXT_EXTS and ext not in _IMAGE_EXTS:
                # Keep 的 .json 在 _TEXT_EXTS 外但需支援
                if not (source == "keep" and ext == ".json"):
                    result.dropped.append(DropRecord(name, DropReason.UNSUPPORTED_EXT, ext or "(無副檔名)"))
                    continue

            if _too_big(name):
                continue

            try:
                file_bytes = zf.read(name)
                parsed = _parse_file(name, file_bytes, source, ext)
            except Exception as e:
                logger.warning(f"Skipped {name}: {e}")
                result.dropped.append(DropRecord(name, DropReason.PARSE_ERROR, str(e)))
                continue

            if not parsed or not (parsed.get("content") or "").strip():
                # 圖片/掃描頁 OCR 取不到字，理由標成 OCR_FAILED 較精確
                reason = DropReason.OCR_FAILED if ext in _IMAGE_EXTS else DropReason.EMPTY_CONTENT
                result.dropped.append(DropRecord(name, reason))
                continue

            result.notes.append(parsed)

    return result


def _detect_source(names: list[str]) -> str:
    """Detect whether this is a Notion, Google Keep, Apple Notes, Obsidian, or generic export."""
    # Google Keep: JSON files with 'Keep' in path or name
    json_files = [n for n in names if n.endswith(".json") and "Keep" in n]
    if json_files or any("keep" in n.lower() for n in names):
        return "keep"

    # Notion: .md files, often with UUID suffixes in filenames
    md_files = [n for n in names if n.endswith(".md")]
    if md_files:
        # 取樣多個 md 檔而非只看第一個，避免混合 vault 被單一檔誤判
        sample = md_files[:8]
        uuid_hits = sum(
            1 for n in sample if re.search(r" [0-9a-f]{32}$", Path(n).stem)
        )
        if uuid_hits and uuid_hits >= len(sample) / 2:
            return "notion"
        return "obsidian"  # Obsidian / Logseq / generic markdown vault

    return "generic"


def _parse_file(name: str, content: bytes, source: str, ext: str) -> dict | None:
    stem = Path(name).stem

    if source == "keep" and ext == ".json":
        return _parse_keep_json(content)

    if source == "keep" and ext == ".html":
        return _parse_keep_html(content, stem)

    if ext in (".md", ".markdown"):
        return _parse_markdown(content, stem, source)

    if ext == ".txt":
        text, _enc, lossy = decode_bytes(content)
        note = {"title": stem, "content": text, "source": source, "tags": [], "created": None}
        if lossy:
            note["_flags"] = [DropReason.ENCODING_LOSSY]
        return note

    if ext in (".html", ".htm"):
        return _parse_html(content, stem)

    if ext == ".pdf":
        from app.services.ingestion.pdf_parser import extract_pdf_text_report
        text, report = extract_pdf_text_report(content)
        note = {"title": stem, "content": text, "source": "generic", "tags": [], "created": None}
        if report.get("ocr_failed_pages"):
            note["_flags"] = [DropReason.OCR_FAILED]
            note["_flag_detail"] = f"{report['ocr_failed_pages']}/{report['total_pages']} 頁掃描頁無法辨識"
        return note

    if ext == ".docx":
        from app.services.ingestion.docx_parser import extract_docx_text
        text = extract_docx_text(content)
        return {"title": stem, "content": text, "source": "generic", "tags": [], "created": None}

    if ext == ".rtf":
        from app.services.ingestion.rtf_parser import extract_rtf_text
        text = extract_rtf_text(content)
        return {"title": stem, "content": text, "source": "generic", "tags": [], "created": None}

    if ext == ".csv":
        text = _csv_to_text(content)
        return {"title": stem, "content": text, "source": "generic", "tags": [], "created": None}

    if ext in _IMAGE_EXTS:
        from app.services.ingestion.image_ocr import extract_image_text_sync
        text = extract_image_text_sync(content)
        return {"title": stem, "content": text, "source": "image", "tags": [], "created": None}

    return None


def _csv_to_text(content: bytes) -> str:
    """把泛用 CSV（如 Notion database 匯出）轉成可讀文字：首列當表頭，每列 'col: val'。"""
    import csv
    text, _enc, _lossy = decode_bytes(content)
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return ""
    header = rows[0]
    out: list[str] = []
    for row in rows[1:]:
        cells = []
        for i, val in enumerate(row):
            val = (val or "").strip()
            if not val:
                continue
            col = header[i].strip() if i < len(header) else f"col{i}"
            cells.append(f"{col}: {val}" if col else val)
        if cells:
            out.append("\n".join(cells))
    return "\n\n---\n\n".join(out).strip()


def _parse_keep_json(content: bytes) -> dict | None:
    """Parse Google Keep JSON format (from Google Takeout)."""
    try:
        data = json.loads(content.decode("utf-8"))
        title = data.get("title", "").strip()
        text_content = data.get("textContent", "").strip()

        if not text_content and "listContent" in data:
            items = data["listContent"]
            text_content = "\n".join(
                f"{'✓' if item.get('isChecked') else '•'} {item.get('text', '')}"
                for item in items
            )

        if not text_content:
            return None

        full = f"# {title}\n\n{text_content}" if title else text_content
        tags = [label.get("name", "") for label in data.get("labels", []) if label.get("name")]
        created = data.get("createdTimestampUsec")
        return {"title": title or "Keep 筆記", "content": full, "source": "keep", "tags": tags, "created": created}
    except Exception:
        return None


def _parse_keep_html(content: bytes, stem: str) -> dict | None:
    """Parse Google Keep HTML format."""
    try:
        text, _enc, _lossy = decode_bytes(content)
        title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        title = title_match.group(1).strip() if title_match else stem
        body = _html_to_text(text)
        return {"title": title, "content": body, "source": "keep", "tags": [], "created": None}
    except Exception:
        return None


def _parse_markdown(content: bytes, stem: str, source: str) -> dict | None:
    """Parse Markdown file with optional YAML frontmatter (Notion / Obsidian / Logseq)."""
    text, _enc, lossy = decode_bytes(content)
    if not text.strip():
        return None

    frontmatter: dict = {}
    body = text

    # Extract YAML frontmatter block
    fm_match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    if fm_match:
        try:
            import yaml
            frontmatter = yaml.safe_load(fm_match.group(1)) or {}
            if not isinstance(frontmatter, dict):
                frontmatter = {}
        except Exception as exc:
            logger.warning(f"Markdown frontmatter parse failed for {stem}: {exc}")
        body = text[fm_match.end():]

    # Title: frontmatter > first H1 > filename stem
    title: str = frontmatter.get("title") or stem
    for line in body.split("\n"):
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
            break

    # Remove Notion metadata lines (starting with ::)
    cleaned_lines = [l for l in body.split("\n") if not l.strip().startswith("::")]
    cleaned = "\n".join(cleaned_lines).strip()

    # Tags from frontmatter (support list or space-separated string)
    raw_tags = frontmatter.get("tags", [])
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.replace(",", " ").split() if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t) for t in raw_tags if t]
    else:
        tags = []

    created = frontmatter.get("created") or frontmatter.get("date") or frontmatter.get("Created")
    created_str = str(created) if created else None

    note = {
        "title": title,
        "content": cleaned,
        "source": source,
        "tags": tags,
        "created": created_str,
    }
    if lossy:
        note["_flags"] = [DropReason.ENCODING_LOSSY]
    return note


def _parse_html(content: bytes, stem: str) -> dict | None:
    """Generic HTML parser; also handles Apple Notes export. 保留連結/圖片/表格。"""
    text, _enc, lossy = decode_bytes(content)

    # Detect Apple Notes (Cocoa HTML Writer)
    is_apple_notes = bool(re.search(
        r'<meta[^>]+content=["\']Cocoa HTML Writer["\']', text, re.IGNORECASE
    ))
    source = "apple_notes" if is_apple_notes else "generic"

    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    title = title_match.group(1).strip() if title_match else stem

    body = _html_to_text(text)

    # Apple Notes: 若無 <title>，用第一個標題行當標題
    if is_apple_notes and not title_match:
        first_line = next((l.strip() for l in body.split("\n") if l.strip()), "")
        if first_line:
            title = first_line[:200]

    note = {"title": title, "content": body, "source": source, "tags": [], "created": None}
    if lossy:
        note["_flags"] = [DropReason.ENCODING_LOSSY]
    return note


def _html_to_text(html_str: str) -> str:
    """用 BeautifulSoup 把 HTML 轉純文字，但保留連結網址、圖片來源與表格結構。
    連結 → 'text (url)'、圖片 → '![alt](src)'、表格列 → ' | ' 串接。"""
    try:
        from bs4 import BeautifulSoup
    except Exception:
        # 極端情況：bs4 不可用，退回粗略去標籤
        stripped = re.sub(r"<[^>]+>", " ", html_str)
        return re.sub(r"\s+", " ", stripped).strip()

    soup = BeautifulSoup(html_str, "html.parser")

    for tag in soup(["script", "style", "head"]):
        tag.decompose()

    # 圖片先於連結處理：<a> 只包一張 <img> 時，先把 img 轉成 ![]() 標記，
    # 再由 <a> 收成 "![](src) (href)"，避免整張圖被連結吞掉而遺失。
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        alt = (img.get("alt") or "").strip()
        # data: 內嵌圖太長，只留標記
        if src.startswith("data:"):
            src = "(inline-image)"
        img.replace_with(f"![{alt}]({src})" if src else "")

    # 連結：把 href 併入文字，避免只留可見字、丟掉目標網址
    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        txt = a.get_text(strip=True)
        if href and href not in ("#",) and not href.startswith("javascript:"):
            a.replace_with(f"{txt} ({href})" if txt else href)

    # 表格：由最內層先攤平，巢狀表格才不會被外層重複計入（否則內層內容會被三倍）
    for _ in range(20):
        tables = soup.find_all("table")
        if not tables:
            break
        leaf_tables = [t for t in tables if not t.find("table")] or tables
        for table in leaf_tables:
            lines = []
            for trow in table.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in trow.find_all(["td", "th"], recursive=False)]
                cells = [c for c in cells if c]
                if cells:
                    lines.append(" | ".join(cells))
            table.replace_with("\n".join(lines))

    text = soup.get_text("\n")
    # 壓縮多餘空白/空行
    lines = [ln.strip() for ln in text.split("\n")]
    text = "\n".join(ln for ln in lines if ln)
    return text.strip()
