"""TEMP probe（可刪）：驗證調高 max_turns 是否修好 Leiden 大配對草稿生成。

跑法（backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/_probe_maxturns.py 2 0
    .venv/Scripts/python -X utf8 scripts/_probe_maxturns.py 3 5 0 1   # 一次多對

article-only（chain=False）隔離會爆 max_turns 的那一棒；成功=DB 新增一篇 article。
失敗時 draft_generator 會 logger.error(...) 印出真實錯誤字串。
"""
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from sqlalchemy import select  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.draft import Draft  # noqa: E402
from app.workers.tasks.leiden_draft import (  # noqa: E402
    generate_draft_for_leiden_subtopic, _marker,
)


async def find_articles(marker: str):
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Draft.id, Draft.cluster_ids, Draft.content)
            .where(Draft.draft_type == "article")
        )).all()
    out = []
    for did, cids, content in rows:
        if isinstance(cids, list) and marker in cids:
            out.append((str(did), len(content or ""), (content or "")))
    return out


async def main():
    a = sys.argv[1:]
    pairs = [(int(a[i]), int(a[i + 1])) for i in range(0, len(a) - 1, 2)] or [(2, 0)]
    for d, s in pairs:
        marker = _marker(d, s)
        before = await find_articles(marker)
        print(f"\n{'=' * 60}\n配對 ({d},{s}) marker={marker} | 生成前 article={len(before)}", flush=True)
        try:
            r = await generate_draft_for_leiden_subtopic(d, s, dry_run=False, chain=False)
            print("RESULT:", r, flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"RAISED: {type(exc).__name__}: {exc}", flush=True)
        after = await find_articles(marker)
        print(f"生成後 article={len(after)}", flush=True)
        for did, clen, content in after:
            head = content[:200].replace("\n", " ⏎ ")
            tail = content[-200:].replace("\n", " ⏎ ")
            print(f"  draft {did}: {clen} 字元\n    首: {head}\n    尾: {tail}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
