"""Bypass API/前端，直接在當前 Python process 觸發 supercluster 重建。

用途：當「重建領域」按鈕看似沒效果（log 沒出現 rebuild_endpoint called，或
任務 ENTER 後遲遲不 DONE）時，用此腳本確認新演算法本身能跑通。

Usage:
    cd backend && .venv/Scripts/python -m scripts.run_rebuild_now
"""
from __future__ import annotations

import asyncio
import io
import logging
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from app.services.ai.supercluster import (  # noqa: E402
    rebuild_all_superclusters,
    get_rebuild_status,
)


async def main() -> None:
    print("before:", get_rebuild_status())
    await rebuild_all_superclusters()
    print("after:", get_rebuild_status())


if __name__ == "__main__":
    asyncio.run(main())
