"""
Plan B 階段 3b：Leiden 週期性維護（治本）。

把三件事串成一個常式，讓系統不再隨新筆記退化：
  1. 回補孤兒邊 —— connector 一次性、不回補是根因；這裡針對「現在沒有任何
     連結的 ready note」補上 ≥門檻 的邊（idempotent，ON CONFLICT 不重複）
  2. 重建 Leiden 平行層 —— persist_rebuild，把新筆記納入領域 / 子題
  3. 命名新社群 —— 只命名沿用不到舊名的新社群（carry-over 後通常很少）

可手動跑（scripts/leiden_maintain.py），或由 queue_manager 依
config.leiden_auto_maintain_hours 定期自動跑（預設 0 = 關閉）。

只動 connections（補邊）與 leiden_* 平行層；不碰舊 cluster / draft。
"""
import logging
import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal
from app.services.ai.leiden_rebuild import persist_rebuild
from app.services.ai.leiden_name import name_all_communities

logger = logging.getLogger(__name__)

# 與 Plan A 一致的召回導向參數（比正式 connector 門檻鬆，專為聚類召回）
MAINTAIN_BACKFILL_THRESHOLD = 0.65
MAINTAIN_BACKFILL_K = 6
_BACKFILL_EXPLANATION = "（backfill 回補：依向量相似度補連，未經 LLM 驗證）"


async def backfill_orphan_edges(db: AsyncSession) -> int:
    """針對目前沒有任何連結的 ready note 補上 ≥門檻 的邊。回傳新增邊數。"""
    max_distance = 1.0 - MAINTAIN_BACKFILL_THRESHOLD
    orphans = (await db.execute(text("""
        SELECT n.id FROM notes n
        WHERE n.status IN ('ready','linking_pending') AND n.embedding IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM connections c
            WHERE c.source_note_id = n.id OR c.target_note_id = n.id)
    """))).scalars().all()

    added = 0
    now = datetime.utcnow().isoformat()
    # 本輪已建的無向邊：A、B 互為孤兒近鄰時，處理 A 插 (A→B)、處理 B 會插 (B→A)，
    # ON CONFLICT 只擋同向、反向照過 → connections 留同一對的兩列（下游 _fetch_pair_edges
    # 不去重會讓切塊權重加倍）。用 frozenset 去重反向（2026-07-11）。
    seen_pairs: set[frozenset] = set()
    for nid in orphans:
        rows = (await db.execute(text("""
            SELECT n2.id AS tid, 1.0 - vec_distance_cosine(n2.embedding, n1.embedding) AS sim
            FROM notes n1, notes n2
            WHERE n1.id = :nid AND n2.id != :nid
              AND n2.embedding IS NOT NULL
              AND n2.status IN ('ready','linking_pending')
              AND vec_distance_cosine(n2.embedding, n1.embedding) <= :maxd
            ORDER BY vec_distance_cosine(n1.embedding, n2.embedding)
            LIMIT :k
        """), {"nid": nid, "maxd": max_distance, "k": MAINTAIN_BACKFILL_K})).all()
        for tid, sim in rows:
            pair = frozenset((str(nid), str(tid)))
            if pair in seen_pairs:
                continue
            result = await db.execute(text("""
                INSERT INTO connections
                    (id, source_note_id, target_note_id, connection_type, strength, explanation, created_at)
                VALUES (:id, :s, :t, 'semantic', :st, :ex, :ct)
                ON CONFLICT (source_note_id, target_note_id) DO NOTHING
            """), {
                "id": str(uuid.uuid4()), "s": nid, "t": tid,
                "st": min(1.0, max(0.0, float(sim))),
                "ex": _BACKFILL_EXPLANATION, "ct": now,
            })
            seen_pairs.add(pair)
            added += result.rowcount or 0  # DO NOTHING 命中時 rowcount=0，不虛報
    if orphans:
        await db.commit()
    return added


async def run_maintenance() -> dict:
    """完整維護：回補孤兒 → 重建 Leiden 平行層 → 命名新社群。回傳摘要 dict。"""
    logger.info("Leiden 維護開始")
    async with AsyncSessionLocal() as db:
        added = await backfill_orphan_edges(db)
        rep = await persist_rebuild(db, dry_run=False)
    naming = await name_all_communities(only_unnamed=True)  # 含同名偵測+對比重命名
    summary = {
        "orphan_edges_added": added,
        "domains": rep.n_domains,
        "subtopics": rep.n_subtopics,
        "newly_named": naming["named"],
        "renamed_dupes": naming["renamed_dupes"],
    }
    logger.info("Leiden 維護完成: %s", summary)
    return summary
