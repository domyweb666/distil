"""一次性腳本：移除現有 Draft.content 開頭多餘的 H1（# 標題）行，避免前端重複顯示標題。

已改 draft_generator.py 讓新生成的 draft 不再包含開頭 H1；
此腳本補修存量資料。

Usage:
    cd backend && .venv/Scripts/python -m scripts.patch_strip_draft_h1
    # 加 --dry-run 只列出，不寫入
"""
from __future__ import annotations

import argparse
import asyncio
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.draft import Draft  # noqa: E402

_H1_RE = re.compile(r"^#\s+[^\n]*\n+", re.MULTILINE)


def strip_leading_h1(content: str) -> str:
    """移除 content 開頭的 # 標題行（及後續空行），只處理第一個 H1。"""
    return _H1_RE.sub("", content, count=1)


async def main(dry_run: bool) -> None:
    async with AsyncSessionLocal() as db:
        drafts = (await db.execute(select(Draft))).scalars().all()
        print(f"共 {len(drafts)} 篇 draft")

        changed = 0
        skipped = 0
        for d in drafts:
            if not d.content:
                continue
            new_content = strip_leading_h1(d.content)
            if new_content == d.content:
                skipped += 1
                continue
            print(f"  [{d.id[:8]}] {d.draft_type:15s} {(d.title or '')[:40]!r}")
            if not dry_run:
                d.content = new_content
            changed += 1

        if dry_run:
            print(f"\nDRY-RUN：將更新 {changed} 篇，跳過 {skipped} 篇（已無 H1）")
            return

        if changed:
            await db.commit()
            print(f"\n完成：更新 {changed} 篇")
        else:
            print("沒有需要更新的 draft")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))
