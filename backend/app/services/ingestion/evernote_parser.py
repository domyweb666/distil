"""
Evernote .enex parser.

ENEX is XML. Each <note> contains:
  <title>, <created>, <updated>, <tag>*, <content> (ENML = HTML subset), <resource>*

Resources (attachments) are base64-encoded binary embedded in <data>.

回傳統一的 ParseResult（notes + dropped），且「只有附件、沒有正文」的筆記不再整個
連同附件一起消失 —— 會用占位正文保留，附件才不會被丟掉。
"""
import base64
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from app.services.ingestion.ingest import ParseResult, DropRecord, DropReason

logger = logging.getLogger(__name__)


def parse_enex(content: bytes) -> ParseResult:
    """
    Parse an Evernote .enex export and return a ParseResult.

    Each surviving note dict: {"title","content","source","tags","created","attachments"}
    attachments: list[{"filename", "mime_type", "data": bytes}]
    """
    result = ParseResult()
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise ValueError(f"ENEX 解析失敗：{e}")

    for note_el in root.findall("note"):
        title = (note_el.findtext("title") or "?")
        try:
            parsed = _parse_note(note_el)
            if parsed:
                result.notes.append(parsed)
            else:
                result.dropped.append(DropRecord(title, DropReason.EMPTY_CONTENT))
        except Exception as exc:
            logger.warning(f"Skipped Evernote note '{title}': {exc}")
            result.dropped.append(DropRecord(title, DropReason.PARSE_ERROR, str(exc)))

    return result


def _parse_note(note_el: ET.Element) -> dict | None:
    title = (note_el.findtext("title") or "").strip()
    created_raw = note_el.findtext("created") or ""
    tags = [t.text.strip() for t in note_el.findall("tag") if t.text]

    # 先解析附件（resources），這樣「只有附件、沒有正文」的筆記也能保留下來
    attachments = []
    for res in note_el.findall("resource"):
        att = _parse_resource(res)
        if att:
            attachments.append(att)

    content_el = note_el.find("content")
    text = ""
    if content_el is not None and content_el.text:
        text = _enml_to_text(content_el.text).strip()

    # 無正文但有附件 → 用占位正文保留（附件不再隨筆記一起消失）
    if not text:
        if attachments:
            names = "、".join(a["filename"] for a in attachments[:5])
            text = f"[附件筆記] {title or '未命名'}：{names}"
        else:
            return None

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
    """Convert ENML (HTML subset) to plain text（保留 <a href> 連結網址）。"""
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

    if el.text and el.text.strip():
        parts.append(el.text.strip())

    # 保留連結目標網址：<a href="..."> 的 href 併入文字
    if tag == "a":
        href = (el.get("href") or "").strip()
        if href and not href.startswith("javascript:"):
            parts.append(f"({href})")

    for child in el:
        _walk_element(child, parts)
        if child.tail and child.tail.strip():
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
