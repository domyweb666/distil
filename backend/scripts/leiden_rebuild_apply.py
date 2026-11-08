"""
Plan B 階段 2 runner：把 Leiden 結果寫進平行層（Option C）。

預設 DRY-RUN（只算不寫）；加 --apply 才寫入 leiden_assignments /
leiden_communities 兩張新表。完全不碰 TopicCluster / SuperCluster / Draft。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_rebuild_apply.py            # dry-run
    .venv/Scripts/python -X utf8 scripts/leiden_rebuild_apply.py --apply    # 寫入平行層
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.models  # noqa: F401  確保所有 model 註冊到 Base.metadata
from app.db.session import AsyncSessionLocal, Base, _engine  # noqa: E402
from app.models.leiden import LeidenAssignment, LeidenCommunity  # noqa: E402
from app.services.ai.leiden_rebuild import (  # noqa: E402
    persist_rebuild,
    format_report,
)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coarse", type=float, default=None, help="不給就讀 config leiden_coarse_resolution")
    ap.add_argument("--fine", type=float, default=None, help="不給就讀 config leiden_fine_resolution")
    ap.add_argument("--tag-weight", type=float, default=None, help="標籤 Jaccard 係數，不給就讀 config leiden_tag_weight")
    ap.add_argument("--cold", action="store_true", help="冷啟動：不拿上一版 leiden_assignments 當起點")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    # 確保平行層兩張表存在（只建缺的，不碰既有表）
    async with _engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all,
            tables=[LeidenAssignment.__table__, LeidenCommunity.__table__],
        )

    async with AsyncSessionLocal() as db:
        rep = await persist_rebuild(
            db, coarse_res=args.coarse, fine_res=args.fine, dry_run=not args.apply,
            tag_weight=args.tag_weight, warm_start=not args.cold,
        )

    print(format_report(rep))
    print(">>> APPLY：已寫入平行層 leiden_assignments / leiden_communities"
          if args.apply else ">>> DRY-RUN：未寫入任何資料")


if __name__ == "__main__":
    asyncio.run(main())
