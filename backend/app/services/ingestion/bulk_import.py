"""
Bulk import from:
- Notion export (ZIP containing .md or .html files)
- Google Keep export (Google Takeout ZIP with .json files)
- Apple Notes export (HTML files with Cocoa HTML Writer meta tag)
- Obsidian / Logseq vault (ZIP of .md files with YAML frontmatter)
- Generic ZIP of .txt / .md / .pdf / .html files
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
    [{"title": ..., "content": ..., "source": ..., "tags": [...], "created": ...}]
    """
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = zf.namelist()
            source = _detect_source(names)
            logger.info(f"Detected import source: {source}, files: {len(names)}")

            for name in names:
                if name.endswith("/"):
                    continue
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
    """Detect whether this is a Notion, Google Keep, Apple Notes, Obsidian, or generic export."""
    # Google Keep: JSON files with 'Keep' in path or name
    json_files = [n for n in names if n.endswith(".json") and "Keep" in n]
    if json_files or any("keep" in n.lower() for n in names):
        return "keep"

    # Notion: .md files, often with UUID suffixes in filenames
    md_files = [n for n in names if n.endswith(".md")]
    if md_files:
        # Sample first md file to check for Notion-style UUID suffix
        sample = Path(md_files[0]).stem
        if re.search(r" [0-9a-f]{32}$", sample):
            return "notion"
        return "obsidian"  # Obsidian / Logseq / generic markdown vault

    return "generic"


def _parse_file(name: str, content: bytes, source: str) -> dict | None:
    ext = Path(name).suffix.lower()
    stem = Path(name).stem

    if source == "keep" and ext == ".json":
        return _parse_keep_json(content)

    if source == "keep" and ext == ".html":
        return _parse_keep_html(content, stem)

    if ext == ".md":
        return _parse_markdown(content, stem, source)

    if ext in (".txt",):
        text = _try_decode(content)
        return {"title": stem, "content": text, "source": source, "tags": [], "created": None}

    if ext == ".html":
        return _parse_html(content, stem)

    if ext == ".pdf":
        from app.services.ingestion.pdf_parser import extract_pdf_text
        text = extract_pdf_text(content)
        return {"title": stem, "content": text, "source": "generic", "tags": [], "created": None}

    return None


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
        text = _try_decode(content)
        title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        title = title_match.group(1).strip() if title_match else stem
        body = re.sub(r"<[^>]+>", " ", text)
        body = re.sub(r"\s+", " ", body).strip()
        return {"title": title, "content": body, "source": "keep", "tags": [], "created": None}
    except Exception:
        return None


def _parse_markdown(content: bytes, stem: str, source: str) -> dict | None:
    """Parse Markdown file with optional YAML frontmatter (Notion / Obsidian / Logseq)."""
    text = _try_decode(content)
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
        except Exception:
            pass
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

    return {
        "title": title,
        "content": cleaned,
        "source": source,
        "tags": tags,
        "created": created_str,
    }


def _parse_html(content: bytes, stem: str) -> dict | None:
    """Generic HTML parser; also handles Apple Notes export."""
    text = _try_decode(content)

    # Detect Apple Notes (Cocoa HTML Writer)
    is_apple_notes = bool(re.search(
        r'<meta[^>]+content=["\']Cocoa HTML Writer["\']', text, re.IGNORECASE
    ))
    source = "apple_notes" if is_apple_notes else "generic"

    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    title = title_match.group(1).strip() if title_match else stem

    # For Apple Notes, try to get the first <p> or <h1> as title
    if is_apple_notes and not title_match:
        h_match = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", text, re.IGNORECASE | re.DOTALL)
        if h_match:
            title = re.sub(r"<[^>]+>", "", h_match.group(1)).strip()

    body = re.sub(r"<[^>]+>", " ", text)
    body = re.sub(r"\s+", " ", body).strip()
    return {"title": title, "content": body, "source": source, "tags": [], "created": None}


def _try_decode(content: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "big5", "gbk", "latin-1"):
        try:
            return content.decode(enc)
        except Exception:
            continue
    return content.decode("utf-8", errors="replace")
