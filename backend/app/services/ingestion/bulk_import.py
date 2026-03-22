"""
Bulk import from:
- Notion export (ZIP containing .md or .html files)
- Google Keep export (Google Takeout ZIP with .json files)
- Generic ZIP of .txt / .md / .pdf files
"""
import io
import json
import logging
import zipfile
import re
from pathlib import Path

logger = logging.getLogger(__name__)


def parse_zip(content: bytes) -> list[dict]:
    """
    Parse a ZIP file and return a list of note dicts:
    [{"title": ..., "content": ..., "source": "notion|keep|generic"}]
    """
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = zf.namelist()
            source = _detect_source(names)
            logger.info(f"Detected import source: {source}, files: {len(names)}")

            for name in names:
                if name.endswith("/"):
                    continue  # skip directories
                try:
                    file_bytes = zf.read(name)
                    parsed = _parse_file(name, file_bytes, source)
                    if parsed and parsed.get("content", "").strip():
                        notes.append(parsed)
                except Exception as e:
                    logger.warning(f"Skipped {name}: {e}")
    except zipfile.BadZipFile:
        raise ValueError("不是有效的 ZIP 檔案")

    return notes


def _detect_source(names: list[str]) -> str:
    """Detect whether this is a Notion, Google Keep, or generic export."""
    name_str = " ".join(names).lower()

    # Google Keep: contains .json files with keep-specific fields
    json_files = [n for n in names if n.endswith(".json") and "Keep" in n]
    if json_files or any("keep" in n.lower() for n in names):
        return "keep"

    # Notion: contains .md files often with UUIDs in filenames
    md_files = [n for n in names if n.endswith(".md")]
    if md_files:
        return "notion"

    return "generic"


def _parse_file(name: str, content: bytes, source: str) -> dict | None:
    ext = Path(name).suffix.lower()
    stem = Path(name).stem

    if source == "keep" and ext == ".json":
        return _parse_keep_json(content)

    if source == "keep" and ext == ".html":
        return _parse_keep_html(content, stem)

    if ext == ".md":
        return _parse_markdown(content, stem)

    if ext in (".txt",):
        text = _try_decode(content)
        return {"title": stem, "content": text, "source": source}

    if ext == ".html":
        return _parse_html(content, stem)

    if ext == ".pdf":
        from app.services.ingestion.pdf_parser import extract_pdf_text
        text = extract_pdf_text(content)
        return {"title": stem, "content": text, "source": "generic"}

    return None


def _parse_keep_json(content: bytes) -> dict | None:
    """Parse Google Keep JSON format (from Google Takeout)."""
    try:
        data = json.loads(content.decode("utf-8"))
        title = data.get("title", "").strip()
        text_content = data.get("textContent", "").strip()

        # Handle list notes
        if not text_content and "listContent" in data:
            items = data["listContent"]
            text_content = "\n".join(
                f"{'✓' if item.get('isChecked') else '•'} {item.get('text', '')}"
                for item in items
            )

        if not text_content:
            return None

        full = f"# {title}\n\n{text_content}" if title else text_content
        return {"title": title or "Keep 筆記", "content": full, "source": "keep"}
    except Exception:
        return None


def _parse_keep_html(content: bytes, stem: str) -> dict | None:
    """Parse Google Keep HTML format."""
    try:
        text = _try_decode(content)
        # Extract title from <title> tag
        title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        title = title_match.group(1).strip() if title_match else stem
        # Strip all HTML tags
        body = re.sub(r"<[^>]+>", " ", text)
        body = re.sub(r"\s+", " ", body).strip()
        return {"title": title, "content": body, "source": "keep"}
    except Exception:
        return None


def _parse_markdown(content: bytes, stem: str) -> dict | None:
    """Parse Markdown file (Notion export format)."""
    text = _try_decode(content)
    if not text.strip():
        return None

    # Extract first H1 as title
    lines = text.split("\n")
    title = stem
    for line in lines:
        if line.startswith("# "):
            title = line[2:].strip()
            break

    # Remove Notion metadata block (lines starting with ::)
    cleaned = "\n".join(l for l in lines if not l.strip().startswith("::"))

    return {"title": title, "content": cleaned.strip(), "source": "notion"}


def _parse_html(content: bytes, stem: str) -> dict | None:
    """Generic HTML parser."""
    text = _try_decode(content)
    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    title = title_match.group(1).strip() if title_match else stem
    body = re.sub(r"<[^>]+>", " ", text)
    body = re.sub(r"\s+", " ", body).strip()
    return {"title": title, "content": body, "source": "generic"}


def _try_decode(content: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "big5", "gbk", "latin-1"):
        try:
            return content.decode(enc)
        except Exception:
            continue
    return content.decode("utf-8", errors="replace")
