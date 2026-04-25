"""一次性腳本：移除既有抽象連結 draft 來源筆記區塊裡的「領域：xxx｜」前綴。

對應變更：generate_draft.py 的 _build_cross_domain_source_section 已改格式。
此腳本把 DB 裡既存的 draft.content 補成新格式。

Usage:
    cd backend && .venv/Scripts/python -m scripts.patch_cross_domain_source_format
    # 加 --dry-run 只看不改
"""
from __future__ import annotations

import argparse
import asyncio
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 讓腳本可以從 backend/ 直接執行
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.draft import Draft  # noqa: E402


# 比對 source-note-head 裡的 "</strong>｜領域：XXX｜" 並去掉中段
PATTERN = re.compile(r"(</strong>)｜領域：[^｜<]+｜")


async def main(dry_run: bool) -> None:
    async with AsyncSessionLocal() as db:
        # 只挑跨領域 insight（cluster_ids 非 NULL）以縮小範圍；保險起見仍只改有命中的
        result = await db.execute(select(Draft).where(Draft.cluster_ids.isnot(None)))
        drafts = result.scalars().all()
        print(f"候選 draft 數：{len(drafts)}")

        changed = 0
        for d in drafts:
            if not d.content:
                continue
            new_content, n = PATTERN.subn(r"\1｜", d.content)
            if n == 0:
                continue
            print(f"  [{d.id[:8]}] 替換 {n} 筆來源 head")
            if not dry_run:
                d.content = new_content
            changed += 1

        if dry_run:
            print(f"DRY-RUN：將更新 {changed} 篇 draft（未寫入）")
            return

        if changed:
            await db.commit()
            print(f"完成：更新 {changed} 篇 draft")
        else:
            print("沒有需要更新的 draft")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="只列出要改的 draft，不寫入 DB")
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))
