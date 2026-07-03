"""
Notion API client (Integration token flow).

Uses the official Notion REST API v1.
Requires an Internal Integration token from https://notion.so/my-integrations
with read access to the pages you want to sync.
"""
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


async def verify_token(token: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{NOTION_API}/users/me", headers=_headers(token))
            return resp.status_code == 200
    except Exception:
        return False


async def search_pages(token: str, start_cursor: str | None = None) -> dict:
    """Search all pages the integration can access. Returns raw API response."""
    body: dict[str, Any] = {
        "filter": {"value": "page", "property": "object"},
        "page_size": 100,
        "sort": {"direction": "descending", "timestamp": "last_edited_time"},
    }
    if start_cursor:
        body["start_cursor"] = start_cursor

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(f"{NOTION_API}/search", headers=_headers(token), json=body)
        resp.raise_for_status()
        return resp.json()


_MAX_BLOCK_DEPTH = 4
_MAX_BLOCKS = 2000


async def get_page_blocks(token: str, page_id: str) -> list[dict]:
    """Retrieve all block children for a page, recursing into nested children
    (toggles / columns / nested lists) so their text isn't lost. Depth/총량有上限。"""
    blocks: list[dict] = []
    async with httpx.AsyncClient(timeout=30) as client:
        await _collect_blocks(client, token, page_id, blocks, depth=0)
    return blocks


async def _collect_blocks(client, token: str, block_id: str, out: list[dict], depth: int) -> None:
    if depth > _MAX_BLOCK_DEPTH or len(out) >= _MAX_BLOCKS:
        return
    url = f"{NOTION_API}/blocks/{block_id}/children"
    while url:
        resp = await client.get(url, headers=_headers(token), params={"page_size": 100})
        if resp.status_code == 404:
            break
        resp.raise_for_status()
        data = resp.json()
        for blk in data.get("results", []):
            out.append(blk)
            if len(out) >= _MAX_BLOCKS:
                return
            # 遞迴子區塊，但不鑽進 child_page/child_database（那是各自獨立的頁）
            if blk.get("has_children") and blk.get("type") not in ("child_page", "child_database"):
                await _collect_blocks(client, token, blk["id"], out, depth + 1)
        cursor = data.get("next_cursor")
        url = f"{NOTION_API}/blocks/{block_id}/children?start_cursor={cursor}" if cursor else None


def blocks_to_text(blocks: list[dict]) -> str:
    """Convert Notion block list to plain text."""
    parts: list[str] = []
    for block in blocks:
        text = _block_to_text(block)
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def _block_to_text(block: dict) -> str:
    btype = block.get("type", "")
    content = block.get(btype, {})

    rich_text = content.get("rich_text", [])
    text = "".join(rt.get("plain_text", "") for rt in rich_text)

    if btype in ("heading_1", "heading_2", "heading_3"):
        level = "#" * int(btype[-1])
        return f"{level} {text}"
    if btype == "bulleted_list_item":
        return f"• {text}"
    if btype == "numbered_list_item":
        return f"1. {text}"
    if btype == "to_do":
        checked = content.get("checked", False)
        return f"{'✓' if checked else '•'} {text}"
    if btype == "code":
        lang = content.get("language", "")
        return f"```{lang}\n{text}\n```"
    if btype == "quote":
        return f"> {text}"
    if btype == "divider":
        return "---"
    if btype == "toggle":
        return text  # 子內容由 get_page_blocks 遞迴帶出
    if btype == "table_row":
        cells = content.get("cells", [])
        row_txt = " | ".join(
            "".join(rt.get("plain_text", "") for rt in cell) for cell in cells
        )
        return row_txt
    if btype == "image":
        img = content.get("external") or content.get("file") or {}
        cap = "".join(rt.get("plain_text", "") for rt in content.get("caption", []))
        src = img.get("url", "")
        return f"![{cap}]({src})" if src else cap
    if btype == "bookmark" or btype == "embed":
        return content.get("url", "")
    if btype == "equation":
        return content.get("expression", "")
    if btype == "child_page":
        return f"[子頁面] {content.get('title', '')}"
    if btype == "child_database":
        return f"[資料庫] {content.get('title', '')}"
    if btype in ("paragraph", "callout"):
        return text

    return text


def page_title(page: dict) -> str:
    """Extract page title from Notion page object."""
    props = page.get("properties", {})
    for key in ("title", "Name", "Title"):
        prop = props.get(key, {})
        rich = prop.get("title", []) or prop.get("rich_text", [])
        if rich:
            return "".join(r.get("plain_text", "") for r in rich).strip()
    return ""


def page_url(page: dict) -> str | None:
    return page.get("url")


def page_last_edited(page: dict) -> str | None:
    return page.get("last_edited_time")
