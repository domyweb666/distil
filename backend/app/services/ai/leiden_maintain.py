"""
Plan B 階段 3b：Leiden 週期性維護（治本）。

兩件事串成一個常式，讓系統不再隨新筆記退化：
  1. 重建 Leiden 平行層 —— persist_rebuild，把新筆記納入領域 / 子題
  2. 命名新社群 —— 只命名沿用不到舊名的新社群（carry-over 後通常很少）

孤兒補邊已從這裡拿掉（2026-11-08，連結層重做第 2 步）：以前用純向量補邊、不驗證，
Leiden 看到的圖六成三是這種邊。現在孤兒跟其他筆記一樣由 queue_manager 的 relink worker
按 linking_version 重跑連結器（有驗證）；重驗還沒跑完時 queue_manager 會讓維護先等。

可手動跑（scripts/leiden_maintain.py），或由 queue_manager 依
config.leiden_auto_maintain_hours 定期自動跑（預設 0 = 關閉）。
只動 leiden_* 平行層；不碰舊 cluster / draft / connections。
"""
import logging

from app.db.session import AsyncSessionLocal
from app.services.ai.leiden_name import name_all_communities
from app.services.ai.leiden_rebuild import persist_rebuild

logger = logging.getLogger(__name__)


async def run_maintenance() -> dict:
    """完整維護：重建 Leiden 平行層 → 命名新社群。回傳摘要 dict。"""
    logger.info("Leiden 維護開始")
    async with AsyncSessionLocal() as db:
        rep = await persist_rebuild(db, dry_run=False)
    naming = await name_all_communities(only_unnamed=True)  # 含同名偵測+對比重命名
    summary = {
        "domains": rep.n_domains,
        "subtopics": rep.n_subtopics,
        "newly_named": naming["named"],
        "renamed_dupes": naming["renamed_dupes"],
    }
    logger.info("Leiden 維護完成: %s", summary)
    return summary
