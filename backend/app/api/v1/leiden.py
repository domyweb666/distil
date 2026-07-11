"""Leiden 知識地圖（唯讀）。

給前端 /map 頁用：領域 → 子題 → 筆記量與文章覆蓋，一發 SQL 撈完。
覆蓋定義與 leiden_draft 的去重一致（drafts.meta.note_ids 聯集）。
"""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()

_MAP_SQL = """
WITH covered AS (
    SELECT DISTINCT jsonb_array_elements_text((meta::jsonb)->'note_ids') AS nid
    FROM drafts
    WHERE cluster_id IS NULL AND draft_type = 'article' AND meta IS NOT NULL
      AND jsonb_typeof((meta::jsonb)->'note_ids') = 'array'
)
SELECT la.domain_idx, la.subtopic_idx,
       COALESCE(sc.name, ''), COALESCE(dc.name, ''),
       COUNT(*) AS total, COUNT(c.nid) AS cov
FROM leiden_assignments la
LEFT JOIN covered c ON c.nid = la.note_id::text
LEFT JOIN leiden_communities sc
       ON sc.level = 'subtopic' AND sc.domain_idx = la.domain_idx AND sc.idx = la.subtopic_idx
LEFT JOIN leiden_communities dc
       ON dc.level = 'domain' AND dc.idx = la.domain_idx
GROUP BY la.domain_idx, la.subtopic_idx, sc.name, dc.name
"""


@router.get("/map")
async def get_knowledge_map(db: AsyncSession = Depends(get_db)):
    """知識地圖快照：每個領域底下的子題、筆記數、已寫進文章的筆記數。

    純唯讀計數，不呼叫 LLM。維護重建進行中也能安全查（讀到的是重建前的地圖，
    persist 是單一交易、不會讀到半套）。"""
    from app.workers.tasks.leiden_draft import DEFAULT_MIN_NOTES

    rows = (await db.execute(text(_MAP_SQL))).all()

    domains: dict[int, dict] = {}
    for d, s, sub_name, dom_name, total, cov in rows:
        g = domains.setdefault(int(d), {
            "idx": int(d), "name": dom_name or f"領域 {d}",
            "total": 0, "covered": 0, "subs": [],
        })
        g["total"] += int(total)
        g["covered"] += int(cov)
        g["subs"].append({
            "idx": int(s),
            "name": sub_name or f"子題 {s}",
            "total": int(total),
            "covered": int(cov),
            "eligible": int(total) >= DEFAULT_MIN_NOTES,
        })

    out = sorted(domains.values(), key=lambda g: -g["total"])
    for g in out:
        g["subs"].sort(key=lambda r: -r["total"])

    # 還沒進地圖的 ready 筆記數（啟動/每週維護會自動收編，這裡讓前端能顯示提示）
    unassigned = int((await db.execute(text(
        "SELECT COUNT(*) FROM notes n WHERE n.status = 'ready' "
        "AND NOT EXISTS (SELECT 1 FROM leiden_assignments la WHERE la.note_id = n.id)"
    ))).scalar() or 0)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "min_notes": DEFAULT_MIN_NOTES,
        "notes_total": sum(g["total"] for g in out),
        "covered_total": sum(g["covered"] for g in out),
        "unassigned_ready": unassigned,
        "domains": out,
    }
