"""一次性腳本：把現有叢集（TopicCluster）與領域（SuperCluster）名稱批次轉為繁體中文。

使用 opencc s2t（字元層對應，純簡字→繁字，不做語意替換）。
已是繁體的名稱自動跳過（s2t 轉換後與原文相同視為已繁體）。

Usage:
    cd backend && .venv/Scripts/python -m scripts.patch_cluster_names_to_zhtw
    # 加 --dry-run 只列出差異，不寫入
"""
from __future__ import annotations

import argparse
import asyncio
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import opencc  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.cluster import TopicCluster  # noqa: E402
from app.models.supercluster import SuperCluster  # noqa: E402

_converter = opencc.OpenCC('s2t')

# s2t 會產生正體但台灣日常不用的字形，這裡統一換回常用字
_TW_COMMON = str.maketrans({
    '羣': '群',  # 社羣→社群
    '峯': '峰',  # 峯終→峰終
    '爲': '為',  # 爲→為
    '裏': '裡',  # 裏面→裡面
    '衆': '眾',  # 衆多→眾多
    '纔': '才',  # 纔是→才是
})


def to_traditional(text: str) -> str:
    """純字元層簡轉繁，再換回台灣常用字形。"""
    return _converter.convert(text).translate(_TW_COMMON)


def already_traditional(text: str) -> bool:
    """s2t 轉換後與原文相同 → 沒有簡體字，跳過。"""
    return to_traditional(text) == text


async def patch_table(db, records, id_attr, name_attr, label, dry_run) -> int:
    changed = 0
    skipped = 0
    for row in records:
        name = getattr(row, name_attr)
        if not name:
            continue
        if already_traditional(name):
            skipped += 1
            continue
        converted = to_traditional(name)
        print(f"  {label} [{getattr(row, id_attr)[:8]}] {name!r} → {converted!r}")
        if not dry_run:
            setattr(row, name_attr, converted)
        changed += 1
    print(f"  ({label}: 跳過已繁體 {skipped} 筆，將更新 {changed} 筆)")
    return changed


async def main(dry_run: bool) -> None:
    async with AsyncSessionLocal() as db:
        clusters = (await db.execute(
            select(TopicCluster).where(TopicCluster.name.isnot(None))
        )).scalars().all()

        superclusters = (await db.execute(
            select(SuperCluster).where(SuperCluster.name.isnot(None))
        )).scalars().all()

        cluster_changed = await patch_table(db, clusters, 'id', 'name', 'Cluster', dry_run)
        sc_changed = await patch_table(db, superclusters, 'id', 'name', 'SuperCluster', dry_run)

        total = cluster_changed + sc_changed
        if dry_run:
            print(f"\nDRY-RUN：共將更新 {total} 筆（未寫入）")
            return

        if total:
            await db.commit()
            print(f"\n完成：共更新 {total} 筆")
        else:
            print("沒有需要更新的名稱（全部已是繁體）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))
