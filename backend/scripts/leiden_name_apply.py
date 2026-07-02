"""
Plan B 階段 3a runner：替 Leiden 領域 / 子題自動命名。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_name_apply.py            # 只命名未命名的
    .venv/Scripts/python -X utf8 scripts/leiden_name_apply.py --all      # 全部重新命名

會呼叫 LLM：命名走 Haiku（約 領域數 + 子題配對數 次），命名完自動做
同名偵測，撞名群再各花一次 Sonnet 對比重命名。只寫 leiden_communities.name。
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.services.ai.leiden_name import name_all_communities  # noqa: E402


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="連已命名的也重命名")
    args = ap.parse_args()

    r = await name_all_communities(only_unnamed=not args.all)
    print(f"已命名 {r['named']} 個社群，撞名重命名 {r['renamed_dupes']} 個。")

    # 列出命名結果（領域優先，依大小）
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT level, idx, name, size FROM leiden_communities "
            "WHERE level='domain' ORDER BY size DESC LIMIT 20"
        ))).all()
    print("\n最大的 20 個領域命名結果：")
    for level, idx, name, size in rows:
        print(f"  領域 {idx:>3} ({size:>4}則): {name or '(未命名)'}")


if __name__ == "__main__":
    asyncio.run(main())
