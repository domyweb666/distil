"""
Readwise highlights parser.

Supports two export formats:
1. JSON export from Readwise API (/api/v2/export/)
   Shape: [{"title", "author", "source_url", "highlights": [{"text", "note", "location", ...}]}]

2. CSV export from Readwise website
   Columns: Highlight,Title,Author,URL,Location,Date,Tags,Note

Merging strategy: one note per book/article.
All highlights from the same source are concatenated with separators.
"""
import csv
import io
import json
import logging

logger = logging.getLogger(__name__)


def parse_readwise(content: bytes, filename: str = "") -> list[dict]:
    """
    Auto-detect JSON or CSV and parse into note dicts.
    Returns [{"title", "content", "source", "tags", "created", "source_url"}]
    """
    fname = filename.lower()

    if fname.endswith(".json") or _looks_like_json(content):
        return _parse_json(content)

    if fname.endswith(".csv") or b"Highlight" in content[:200]:
        return _parse_csv(content)

    raise ValueError("無法辨識 Readwise 匯出格式（需為 .json 或 .csv）")


def _looks_like_json(content: bytes) -> bool:
    stripped = content.lstrip()
    return stripped.startswith(b"[") or stripped.startswith(b"{")


# ─── JSON ─────────────────────────────────────────────────────────────────────

def _parse_json(content: bytes) -> list[dict]:
    try:
        data = json.loads(content.decode("utf-8"))
    except Exception as e:
        raise ValueError(f"Readwise JSON 解析失敗：{e}")

    if isinstance(data, dict) and "results" in data:
        data = data["results"]

    if not isinstance(data, list):
        raise ValueError("Readwise JSON 格式不符（期望陣列）")

    notes = []
    for book in data:
        if not isinstance(book, dict):
            continue
        note = _book_to_note(book)
        if note:
            notes.append(note)

    return notes


def _book_to_note(book: dict) -> dict | None:
    title = (book.get("title") or "").strip() or "Readwise 書摘"
    author = (book.get("author") or "").strip()
    source_url = (book.get("source_url") or book.get("highlights_url") or "").strip()
    category = book.get("category", "")

    highlights = book.get("highlights", [])
    if not highlights:
        return None

    parts = []
    if author:
        parts.append(f"作者：{author}\n")

    for h in highlights:
        text = (h.get("text") or "").strip()
        if not text:
            continue
        note_text = (h.get("note") or "").strip()
        parts.append(text)
        if note_text:
            parts.append(f"  → 筆記：{note_text}")

    if not parts:
        return None

    content = "\n\n---\n\n".join(parts)
    tags = []
    if category:
        tags.append(category)

    return {
        "title": title,
        "content": content,
        "source": "readwise",
        "tags": tags,
        "created": None,
        "source_url": source_url or None,
        "attachments": [],
    }


# ─── CSV ──────────────────────────────────────────────────────────────────────

def _parse_csv(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))

    # Group highlights by (Title, Author)
    groups: dict[str, list[dict]] = {}
    meta: dict[str, dict] = {}

    for row in reader:
        highlight = (row.get("Highlight") or row.get("highlight") or "").strip()
        if not highlight:
            continue
        title = (row.get("Title") or row.get("title") or "Readwise 書摘").strip()
        author = (row.get("Author") or row.get("author") or "").strip()
        url = (row.get("URL") or row.get("url") or "").strip()
        note = (row.get("Note") or row.get("note") or "").strip()
        tags_raw = (row.get("Tags") or row.get("tags") or "").strip()
        date = (row.get("Date") or row.get("date") or "").strip()

        key = title
        if key not in groups:
            groups[key] = []
            meta[key] = {"title": title, "author": author, "url": url, "tags": tags_raw, "date": date}
        groups[key].append({"text": highlight, "note": note})

    notes = []
    for key, highlights in groups.items():
        m = meta[key]
        parts = []
        if m["author"]:
            parts.append(f"作者：{m['author']}\n")
        for h in highlights:
            parts.append(h["text"])
            if h["note"]:
                parts.append(f"  → 筆記：{h['note']}")

        if not parts:
            continue

        tags = [t.strip() for t in m["tags"].split(",") if t.strip()] if m["tags"] else []

        notes.append({
            "title": m["title"],
            "content": "\n\n---\n\n".join(parts),
            "source": "readwise",
            "tags": tags,
            "created": m["date"] or None,
            "source_url": m["url"] or None,
            "attachments": [],
        })

    return notes
