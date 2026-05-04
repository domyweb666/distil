"""
Evernote .enex parser.

ENEX is XML. Each <note> contains:
  <title>, <created>, <updated>, <tag>*, <content> (ENML = HTML subset), <resource>*

Resources (attachments) are base64-encoded binary embedded in <data>.
"""
import base64
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

# ENML tags to strip (keep text content)
_BLOCK_TAGS = {"en-note", "div", "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "span", "a"}
_VOID_TAGS = {"br", "hr", "img", "en-media"}


def parse_enex(content: bytes) -> list[dict]:
    """
    Parse an Evernote .enex export and return note dicts.

    Each dict: {"title", "content", "source", "tags", "created", "attachments"}
    attachments: list[{"filename", "mime_type", "data": bytes}]
    """
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise ValueError(f"ENEX 解析失敗：{e}")

    notes = []
    for note_el in root.findall("note"):
        try:
            parsed = _parse_note(note_el)
            if parsed:
                notes.append(parsed)
        except Exception as exc:
            title = (note_el.findtext("title") or "?")
            logger.warning(f"Skipped Evernote note '{title}': {exc}")

    return notes


def _parse_note(note_el: ET.Element) -> dict | None:
    title = (note_el.findtext("title") or "").strip()
    created_raw = note_el.findtext("created") or ""
    tags = [t.text.strip() for t in note_el.findall("tag") if t.text]

    content_el = note_el.find("content")
    if content_el is None or not content_el.text:
        return None

    text = _enml_to_text(content_el.text)
    if not text.strip():
        return None

    # Parse resources (attachments)
    attachments = []
    for res in note_el.findall("resource"):
        att = _parse_resource(res)
        if att:
            attachments.append(att)

    created_str = _parse_created(created_raw)

    return {
        "title": title or "Evernote 筆記",
        "content": text,
        "source": "evernote",
        "tags": tags,
        "created": created_str,
        "attachments": attachments,
    }


def _enml_to_text(enml: str) -> str:
    """Convert ENML (HTML subset) to plain text."""
    try:
        # ENML may have an XML declaration and DOCTYPE; strip it
        enml_clean = re.sub(r"<\?xml[^>]+\?>", "", enml)
        enml_clean = re.sub(r"<!DOCTYPE[^>]+>", "", enml_clean)
        root = ET.fromstring(enml_clean.strip())
    except ET.ParseError:
        # Fallback: strip all tags with regex
        text = re.sub(r"<br\s*/?>", "\n", enml, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    parts: list[str] = []
    _walk_element(root, parts)
    return "\n".join(parts).strip()


def _walk_element(el: ET.Element, parts: list[str]) -> None:
    tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag  # strip namespace

    if tag in ("br", "hr"):
        parts.append("")
        return

    if el.text:
        parts.append(el.text.strip())

    for child in el:
        _walk_element(child, parts)
        if child.tail:
            parts.append(child.tail.strip())


def _parse_resource(res_el: ET.Element) -> dict | None:
    data_el = res_el.find("data")
    if data_el is None or not data_el.text:
        return None

    try:
        raw = base64.b64decode(data_el.text.replace("\n", "").replace(" ", ""))
    except Exception:
        return None

    mime_type = (res_el.findtext("mime") or "application/octet-stream").strip()

    # Try to get filename from resource attributes
    filename = ""
    attrs_el = res_el.find("resource-attributes")
    if attrs_el is not None:
        filename = (attrs_el.findtext("file-name") or "").strip()
    if not filename:
        ext = _mime_to_ext(mime_type)
        filename = f"attachment_{uuid.uuid4().hex[:8]}{ext}"

    return {"filename": filename, "mime_type": mime_type, "data": raw}


def _mime_to_ext(mime: str) -> str:
    mapping = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "application/pdf": ".pdf",
        "audio/mp4": ".m4a",
        "audio/mpeg": ".mp3",
    }
    return mapping.get(mime.lower(), ".bin")


def _parse_created(raw: str) -> str | None:
    """Parse Evernote timestamp 20240101T120000Z → ISO string."""
    if not raw:
        return None
    try:
        dt = datetime.strptime(raw, "%Y%m%dT%H%M%SZ")
        return dt.isoformat()
    except ValueError:
        return raw


def save_attachments(note_id: str, attachments: list[dict], uploads_dir: Path) -> list[dict]:
    """
    Write attachment bytes to disk and return metadata dicts for DB insertion.
    Called from import_notes.py after note is flushed to DB.
    """
    saved = []
    for att in attachments:
        try:
            filename = att["filename"]
            dest = uploads_dir / f"{uuid.uuid4().hex}_{filename}"
            dest.write_bytes(att["data"])
            saved.append({
                "note_id": note_id,
                "filename": filename,
                "file_path": str(dest),
                "mime_type": att.get("mime_type"),
                "size": len(att["data"]),
            })
        except Exception as exc:
            logger.warning(f"Failed to save attachment {att.get('filename')}: {exc}")
    return saved
