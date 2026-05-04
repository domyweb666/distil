"""
Readwise API v3 client (Reader / Highlights).

Docs: https://readwise.io/api_deets
We use /api/v2/export/ which returns full book+highlights objects.
"""
import logging
from datetime import datetime, timezone
from typing import AsyncGenerator

import httpx

logger = logging.getLogger(__name__)

READWISE_EXPORT_URL = "https://readwise.io/api/v2/export/"


async def fetch_highlights(token: str, updated_after: str | None = None) -> list[dict]:
    """
    Fetch all book+highlights from Readwise export API.
    updated_after: ISO timestamp string (optional) to fetch only new/updated items.
    Returns list of book dicts (same shape as readwise_parser expects).
    """
    headers = {"Authorization": f"Token {token}"}
    params: dict = {"page_size": 1000}
    if updated_after:
        params["updatedAfter"] = updated_after

    results: list[dict] = []
    url: str | None = READWISE_EXPORT_URL

    async with httpx.AsyncClient(timeout=60) as client:
        while url:
            resp = await client.get(url, headers=headers, params=params if url == READWISE_EXPORT_URL else None)
            if resp.status_code == 401:
                raise ValueError("Readwise token 無效或已過期")
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("results", []))
            url = data.get("next")  # pagination

    return results


async def verify_token(token: str) -> bool:
    """Return True if the token is valid."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://readwise.io/api/v2/auth/",
                headers={"Authorization": f"Token {token}"},
            )
            return resp.status_code == 204
    except Exception:
        return False
