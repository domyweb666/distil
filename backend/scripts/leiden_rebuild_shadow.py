"""
Plan B 階段 1 runner：跑 Leiden shadow rebuild 並印報告。唯讀，不寫入。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_rebuild_shadow.py
    .venv/Scripts/python -X utf8 scripts/leiden_rebuild_shadow.py --coarse 0.5 --fine 2.0
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.services.ai.leiden_rebuild import (  # noqa: E402
    compute_shadow_rebuild,
    format_report,
)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coarse", type=float, default=1.0)
    ap.add_argument("--fine", type=float, default=2.0)
    args = ap.parse_args()

    async with AsyncSessionLocal() as db:
        rep = await compute_shadow_rebuild(db, coarse_res=args.coarse, fine_res=args.fine)
    print(format_report(rep, args.coarse, args.fine))


if __name__ == "__main__":
    asyncio.run(main())
