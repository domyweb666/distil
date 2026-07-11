"""一次性腳本：刪除 cluster_count < MIN_CLUSTERS_PER_SC 的 SuperCluster，
解綁底下的 TopicCluster (supercluster_id = NULL)。

背景：早期 supercluster 演算法允許 1-cluster 領域存在，導致大量
「未命名領域 (1 叢集)」累積。新版邏輯（supercluster.py）已改為
two-pass + 最少 2 cluster 才建立，此腳本補修存量資料。

Usage:
    cd backend && .venv/Scripts/python -m scripts.patch_remove_singleton_superclusters
    # 加 --dry-run 只列出，不寫入
"""
from __future__ import annotations

import argparse
import asyncio
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, update, delete, func, or_  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.cluster import TopicCluster  # noqa: E402
from app.models.supercluster import SuperCluster  # noqa: E402
from app.services.ai.supercluster import MIN_CLUSTERS_PER_SC, _recompute_stats  # noqa: E402


async def main(dry_run: bool, max_size: int | None) -> None:
    # Step 1: 重算 cluster_count 確保準確
    print("Step 1: 重算所有 supercluster.cluster_count …")
    if not dry_run:
        await _recompute_stats()
    else:
        print("  (dry-run 跳過 _recompute_stats，使用現存欄位)")

    # Step 2: 找出 cluster_count < MIN，或（若指定）> max_size 的 supercluster
    where_clause = SuperCluster.cluster_count < MIN_CLUSTERS_PER_SC
    if max_size is not None:
        where_clause = or_(where_clause, SuperCluster.cluster_count > max_size)
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(SuperCluster.id, SuperCluster.name, SuperCluster.cluster_count)
                .where(where_clause)
            )
        ).all()

        sc_total = (
            await db.execute(select(func.count()).select_from(SuperCluster))
        ).scalar_one()

    criteria = f"cluster_count < {MIN_CLUSTERS_PER_SC}"
    if max_size is not None:
        criteria += f" 或 > {max_size}"
    print(f"\n共 {sc_total} 個 supercluster；其中 {len(rows)} 個符合 {criteria}")
    if not rows:
        print("無需清理。")
        return

    # Step 3: 統計底下要解綁的 cluster 數
    sc_ids = [r.id for r in rows]
    async with AsyncSessionLocal() as db:
        affected_clusters = (
            await db.execute(
                select(func.count())
                .select_from(TopicCluster)
                .where(TopicCluster.supercluster_id.in_(sc_ids))
            )
        ).scalar_one()

    # 抽樣顯示前 10 筆
    print(f"\n預覽前 10 個將刪除的 supercluster：")
    for r in rows[:10]:
        name = r.name or "(未命名)"
        print(f"  [{str(r.id)[:8]}] count={r.cluster_count}  name={name!r}")
    if len(rows) > 10:
        print(f"  ...（其餘 {len(rows) - 10} 個略）")

    print(f"\n影響：{len(rows)} 個 supercluster 將被刪除，{affected_clusters} 個 cluster 將解綁（supercluster_id → NULL）")

    if dry_run:
        print("\nDRY-RUN：未做任何寫入。")
        return

    # Step 4: 解綁 + 刪除
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(TopicCluster)
            .where(TopicCluster.supercluster_id.in_(sc_ids))
            .values(supercluster_id=None)
        )
        await db.execute(
            delete(SuperCluster).where(SuperCluster.id.in_(sc_ids))
        )
        await db.commit()

    print(f"\n完成：刪除 {len(rows)} 個 supercluster，解綁 {affected_clusters} 個 cluster。")
    print("（孤兒 cluster 將在下次「重建領域」時兩兩配對嘗試合成新 supercluster；")
    print(" 仍找不到相似伴侶的 cluster 會留在 supercluster_id = NULL，等下次累積。）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--max-size", type=int, default=None,
        help="同時刪除 cluster_count > 此值的巨型 supercluster（舊 EMA 漂移殘留）",
    )
    args = parser.parse_args()
    asyncio.run(main(args.dry_run, args.max_size))
