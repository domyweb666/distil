"""TEMP（可刪）：dump 指定 marker 的 article 草稿內容 + 連貫性掃描。
跑法：.venv/Scripts/python -X utf8 scripts/_dump_draft.py leiden-2-sub-0 <out.txt>
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.draft import Draft  # noqa: E402


async def main():
    marker = sys.argv[1]
    outpath = sys.argv[2] if len(sys.argv) > 2 else None
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Draft.id, Draft.cluster_ids, Draft.title, Draft.content, Draft.draft_type)
        )).all()
    hit = None
    for did, cids, title, content, dt in rows:
        if dt == "article" and isinstance(cids, list) and marker in cids:
            hit = (str(did), title, content or "")
            break
    if not hit:
        print("NOT FOUND", marker)
        return
    did, title, content = hit
    if outpath:
        Path(outpath).write_text(content, encoding="utf-8")
    lines = content.split("\n")
    dup = sum(1 for i in range(1, len(lines)) if lines[i].strip() and lines[i] == lines[i - 1])
    h2 = sum(1 for l in lines if l.startswith("## "))
    h1 = sum(1 for l in lines if l.startswith("# "))
    print(f"id={did}")
    print(f"title={title}")
    print(f"chars={len(content)} lines={len(lines)} h1={h1} h2={h2} consecutive_dup_lines={dup}")
    artifacts = ["繼續", "接上文", "接續", "抱歉", "maximum number of turns",
                 "as an AI", "（續）", "continued", "I'll continue", "Let me continue",
                 "很抱歉", "無法完成", "字數限制"]
    found = False
    for kw in artifacts:
        for i, l in enumerate(lines):
            if kw in l:
                print(f"  [artifact '{kw}'] line {i}: {l[:140]}")
                found = True
    if not found:
        print("  no continuation/refusal artifacts found")
    # 印出所有 H2 標題，人眼看結構有無重複/斷裂
    print("--- H2 標題序列 ---")
    for l in lines:
        if l.startswith("## "):
            print("  " + l)


if __name__ == "__main__":
    asyncio.run(main())
