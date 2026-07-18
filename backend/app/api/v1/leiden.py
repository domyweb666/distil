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
    SELECT DISTINCT je.value AS nid
    FROM drafts, json_each(drafts.meta, '$.note_ids') AS je
    WHERE cluster_id IS NULL AND draft_type = 'article' AND meta IS NOT NULL
      AND json_type(drafts.meta, '$.note_ids') = 'array'
)
SELECT la.domain_idx, la.subtopic_idx,
       COALESCE(sc.name, ''), COALESCE(dc.name, ''),
       COUNT(*) AS total, COUNT(c.nid) AS cov
FROM leiden_assignments la
LEFT JOIN covered c ON c.nid = la.note_id
LEFT JOIN leiden_communities sc
       ON sc.level = 'subtopic' AND sc.domain_idx = la.domain_idx AND sc.idx = la.subtopic_idx
LEFT JOIN leiden_communities dc
       ON dc.level = 'domain' AND dc.idx = la.domain_idx
GROUP BY la.domain_idx, la.subtopic_idx, sc.name, dc.name
"""


# ── 草稿 → 領域歸戶 ──────────────────────────────────────
# 不能用草稿 meta 裡存的領域編號：每次 Leiden 重建編號會漂移。改拿草稿的
# meta.note_ids 對回「目前的」leiden_assignments 投票，永遠跟當下地圖一致
#（與 covered 去重同一套哲學：認筆記集合，不認編號）。
_DRAFT_DOMAIN_VOTES_SQL = """
SELECT drafts.id, la.domain_idx, COUNT(*) AS cnt
FROM drafts, json_each(drafts.meta, '$.note_ids') AS je
JOIN leiden_assignments la ON la.note_id = je.value
WHERE drafts.meta IS NOT NULL
  AND json_type(drafts.meta, '$.note_ids') = 'array'
GROUP BY drafts.id, la.domain_idx
"""

# 佔比達此值就算「屬於」該領域（跨領域 insight 會同時掛在多個領域下）；
# 多數決冠軍無論佔比一定入列，避免票數分散時歸不了戶。
_DOMAIN_SHARE_THRESHOLD = 0.3


def classify_draft_domains(votes: dict[int, int], threshold: float = _DOMAIN_SHARE_THRESHOLD) -> list[int]:
    """筆記票數 → 所屬領域清單（純函式，供測試）。

    冠軍領域必入列；其餘領域佔比 >= threshold 也入列（跨領域草稿掛多個領域）。"""
    total = sum(votes.values())
    if total <= 0:
        return []
    top = max(votes, key=lambda k: votes[k])
    out = {top}
    for idx, cnt in votes.items():
        if cnt / total >= threshold:
            out.add(idx)
    return sorted(out)


@router.get("/draft-domains")
async def get_draft_domains(db: AsyncSession = Depends(get_db)):
    """每篇草稿屬於哪些領域（唯讀，不呼叫 LLM）。

    - 一般草稿（article/gap/contradiction/insight/主題寫作）：meta.note_ids 對
      當前 leiden_assignments 投票，多數決＋佔比門檻。
    - 領域綜述（compilation）：本身沒有 note_ids，改繼承來源文章的票。
    - 沒有 meta.note_ids 的老草稿歸不了戶，不出現在 assignments 裡。
    回傳：{"domains":[{idx,name,drafts}], "assignments":{draft_id:[idx,...]}}"""
    vote_rows = (await db.execute(text(_DRAFT_DOMAIN_VOTES_SQL))).all()
    votes: dict[str, dict[int, int]] = {}
    for did, domain_idx, cnt in vote_rows:
        votes.setdefault(str(did), {})[int(domain_idx)] = int(cnt)

    # 現役草稿（清單頁會顯示的那些）＋ compilation 的來源文章清單
    draft_rows = (await db.execute(text(
        "SELECT id, draft_type, status, "
        "       CASE WHEN draft_type = 'compilation' THEN json_extract(meta, '$.source_draft_ids') END "
        "FROM drafts WHERE status NOT IN ('pending', 'archived')"
    ))).all()

    import json as _json
    assignments: dict[str, list[int]] = {}
    for did, dtype, _status, src_ids_raw in draft_rows:
        did = str(did)
        v = votes.get(did)
        if dtype == "compilation" and src_ids_raw:
            # 綜述繼承來源文章的票（來源就算之後被歸檔，票仍在 votes 裡）
            merged: dict[int, int] = {}
            try:
                for sid in _json.loads(src_ids_raw) or []:
                    for idx, cnt in votes.get(str(sid), {}).items():
                        merged[idx] = merged.get(idx, 0) + cnt
            except (ValueError, TypeError):
                merged = {}
            v = merged or v
        if v:
            assignments[did] = classify_draft_domains(v)

    # 領域名稱與每領域草稿數
    name_rows = (await db.execute(text(
        "SELECT idx, name FROM leiden_communities WHERE level = 'domain'"
    ))).all()
    names = {int(i): (n or f"領域 {i}") for i, n in name_rows}
    counts: dict[int, int] = {}
    for idxs in assignments.values():
        for idx in idxs:
            counts[idx] = counts.get(idx, 0) + 1
    domains = sorted(
        ({"idx": i, "name": names.get(i, f"領域 {i}"), "drafts": c} for i, c in counts.items()),
        key=lambda d: -d["drafts"],
    )
    return {"domains": domains, "assignments": assignments}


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
