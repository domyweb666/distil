"""
Plan B 階段 3b runner：手動跑一次 Leiden 維護。

= 重建 Leiden 平行層 → 命名新社群（沿用舊名，通常只命名少數新領域）。
孤兒補邊已改由 relink worker 走連結器（有驗證），這裡不再補純向量邊（2026-11-08）。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_maintain.py

自動化：在 ~/.ainote/config.json 設 "leiden_auto_maintain_hours": 168（每週），
backend 的 Stage 5 worker 會定期自動跑（免重啟，最多一小時內生效）。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.models  # noqa: F401  確保 model 註冊
from app.db.session import Base, _engine  # noqa: E402
from app.models.leiden import LeidenAssignment, LeidenCommunity  # noqa: E402
from app.services.ai.leiden_maintain import run_maintenance  # noqa: E402


async def main():
    # 確保平行層表存在
    async with _engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all,
            tables=[LeidenAssignment.__table__, LeidenCommunity.__table__],
        )
    summary = await run_maintenance()
    print("維護完成：")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
