"""
一次性回填：幫既有 Leiden 草稿補 meta 溯源（note_ids 等），讓覆蓋率去重接手。

note_ids 來源 = 內文來源筆記區塊的 data-note-id（該篇「實際用過」的筆記，
不是配對全集）——巨無霸配對的舊文章只用了任取的 72 則，如實記錄後這些配對
會被判定「覆蓋率不足」而由切塊機制補齊剩餘素材，正是我們要的行為。

分析類（gap/contradiction/insight）補 covers_note_ids = marker 對應配對的全集
（分析代表整個配對）。目前 DB 只有 6 篇 article，此段是防禦性的。

用法（預設 dry-run）：
    .venv/Scripts/python -X utf8 scripts/backfill_draft_meta.py [--apply]
"""
import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_NOTE_ID_RE = re.compile(r'data-note-id="([^"]+)"')
_SUB_MARKER_RE = re.compile(r"^leiden-(\d+)-sub-(\d+)$")


async def main(apply: bool) -> None:
    from sqlalchemy import select, text
    from app.db.session import AsyncSessionLocal
    from app.models.draft import Draft

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Draft)
            .where(Draft.cluster_id.is_(None))
            .where(Draft.cluster_ids.isnot(None))
            .where(Draft.meta.is_(None))
        )).scalars().all()

        updated = 0
        for d in rows:
            markers = [str(c) for c in (d.cluster_ids or [])]
            pairs = [(int(m.group(1)), int(m.group(2)))
                     for m in (_SUB_MARKER_RE.match(x) for x in markers) if m]
            if not pairs:
                print(f"  skip {d.id} ({d.draft_type}): 無可解析的 leiden marker {markers}")
                continue
            fed_ids = _NOTE_ID_RE.findall(d.content or "")
            meta: dict = {"note_ids": fed_ids, "backfilled": True}
            if d.draft_type == "article":
                meta["pair"] = list(pairs[0])
            else:
                covers: set[str] = set()
                for (dd, ss) in pairs:
                    ids = (await db.execute(text(
                        "SELECT note_id FROM leiden_assignments "
                        "WHERE domain_idx = :d AND subtopic_idx = :s"
                    ), {"d": dd, "s": ss})).scalars().all()
                    covers.update(str(x) for x in ids)
                meta["pairs" if len(pairs) > 1 else "pair"] = (
                    [list(p) for p in pairs] if len(pairs) > 1 else list(pairs[0]))
                meta["covers_note_ids"] = sorted(covers)
            print(f"  {d.draft_type:13s} {d.id}  fed={len(fed_ids):3d}"
                  f"  covers={len(meta.get('covers_note_ids', []))}  {d.title!r:.60}")
            if apply:
                d.meta = meta
                updated += 1
        if apply:
            await db.commit()
            print(f"\n已回填 {updated} 篇（apply）")
        else:
            print(f"\ndry-run：將回填 {len(rows)} 篇（加 --apply 寫入）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    asyncio.run(main(args.apply))
