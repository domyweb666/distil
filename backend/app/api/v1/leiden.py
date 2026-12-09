"""Leiden 知識地圖（唯讀）。

給前端 /map 頁用：領域 → 子題 → 筆記量與文章覆蓋，一發 SQL 撈完。
覆蓋定義與 leiden_draft 的去重一致（drafts.meta.note_ids 聯集）。
"""
import logging
from datetime import datetime, timezone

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
            "name": subtopic_label(int(s), sub_name),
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

    # 地圖上次重新分組的時間：重建時 leiden_communities 整批刪掉重寫，created_at 是
    # utcnow（沒帶時區標記的 UTC，前端 parseUTC 會補 Z）。還沒建過就退回現在（帶 +00:00）。
    rebuilt_at = (await db.execute(text(
        "SELECT MAX(created_at) FROM leiden_communities"
    ))).scalar()

    return {
        "generated_at": rebuilt_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "min_notes": DEFAULT_MIN_NOTES,
        "notes_total": sum(g["total"] for g in out),
        "covered_total": sum(g["covered"] for g in out),
        "unassigned_ready": unassigned,
        "domains": out,
    }


# ── 子題抽屜（長出頁點子題）──────────────────────────────
# 子題沒有穩定 id：Leiden 重建會讓 domain_idx/subtopic_idx 洗牌，前端又把同一領域
# 裡同名的子題合併顯示。所以用「領域編號＋子題名」定址；名稱對不到才退回子題編號。
# 還沒命名的子題在地圖上顯示成「子題 N」，定址時要用同一個標籤比對。

def subtopic_label(idx: int, name: str | None) -> str:
    """子題顯示名：沒命名的用「子題 N」（/map 與 /subtopic 共用，兩邊才對得上）。"""
    return name or f"子題 {idx}"


def pick_subtopic_indices(rows: list[tuple[int, str]], name: str | None, sub: int | None) -> list[int]:
    """(subtopic_idx, name) 清單 → 要合併顯示的子題編號（純函式，供測試）。

    有給名稱且對得到（沒命名的子題以「子題 N」比對）→ 同名的全部；
    否則有給編號且存在 → 只有那一個；都對不到 → []。"""
    if name:
        hit = [idx for idx, n in rows if subtopic_label(idx, n) == name]
        if hit:
            return sorted(hit)
    if sub is not None and any(idx == sub for idx, _ in rows):
        return [sub]
    return []


@router.get("/subtopic")
async def get_subtopic(domain: int, name: str | None = None, sub: int | None = None,
                       db: AsyncSession = Depends(get_db)):
    """一個子題的內容：筆記（標出還沒寫進文章的）、用到這些筆記的文章。唯讀。"""
    from app.workers.tasks.leiden_draft import DEFAULT_MIN_NOTES

    # 子題清單跟 /map 同源（從 assignments 出發、名稱 LEFT JOIN），缺命名列的子題也找得到
    sub_rows = (await db.execute(text(
        "SELECT DISTINCT la.subtopic_idx, COALESCE(sc.name, '') FROM leiden_assignments la "
        "LEFT JOIN leiden_communities sc ON sc.level = 'subtopic' "
        "     AND sc.domain_idx = la.domain_idx AND sc.idx = la.subtopic_idx "
        "WHERE la.domain_idx = :d"
    ), {"d": domain})).all()
    idxs = pick_subtopic_indices([(int(i), n) for i, n in sub_rows], name, sub)
    dom_name = (await db.execute(text(
        "SELECT name FROM leiden_communities WHERE level = 'domain' AND idx = :d"
    ), {"d": domain})).scalar()
    if not idxs:
        return {"found": False, "domain": {"idx": domain, "name": dom_name or f"領域 {domain}"},
                "name": name or "", "min_notes": DEFAULT_MIN_NOTES,
                "total": 0, "uncovered": 0, "notes": [], "drafts": []}

    marks = ",".join(str(i) for i in idxs)
    note_rows = (await db.execute(text(f"""
        WITH covered AS (
            SELECT DISTINCT je.value AS nid
            FROM drafts, json_each(drafts.meta, '$.note_ids') AS je
            WHERE cluster_id IS NULL AND draft_type = 'article' AND meta IS NOT NULL
              AND json_type(drafts.meta, '$.note_ids') = 'array'
        )
        SELECT n.id, n.title, substr(COALESCE(n.summary, n.processed_text, n.raw_content, ''), 1, 120),
               n.created_at, (c.nid IS NOT NULL) AS cov
        FROM leiden_assignments la
        JOIN notes n ON n.id = la.note_id
        LEFT JOIN covered c ON c.nid = la.note_id
        WHERE la.domain_idx = :d AND la.subtopic_idx IN ({marks})
        ORDER BY cov ASC, n.created_at DESC
    """), {"d": domain})).all()

    # 文章清單跟上面 covered 同一把尺：只算 Leiden 文章（缺漏／矛盾／洞見歸「AI 發現」），
    # 讓位歸檔的舊版也列（它的筆記仍算已寫進文章），前端標成舊版、不給連結。
    draft_rows = (await db.execute(text(f"""
        SELECT d.id, d.title, d.draft_type, d.status, d.created_at, COUNT(*) AS hits
        FROM drafts d, json_each(d.meta, '$.note_ids') AS je
        JOIN leiden_assignments la ON la.note_id = je.value
        WHERE d.meta IS NOT NULL AND json_type(d.meta, '$.note_ids') = 'array'
          AND d.cluster_id IS NULL AND d.draft_type = 'article'
          AND d.status != 'pending'
          AND la.domain_idx = :d AND la.subtopic_idx IN ({marks})
        GROUP BY d.id, d.title, d.draft_type, d.status, d.created_at
        HAVING hits >= 2
        ORDER BY (d.status = 'archived') ASC, hits DESC, d.created_at DESC
        LIMIT 20
    """), {"d": domain})).all()

    names = [n for i, n in sub_rows if int(i) in idxs and n]
    notes = [{"id": str(i), "title": t, "excerpt": (ex or "").strip(), "created_at": ca, "covered": bool(cv)}
             for i, t, ex, ca, cv in note_rows]
    return {
        "found": True,
        "domain": {"idx": domain, "name": dom_name or f"領域 {domain}"},
        "name": names[0] if names else (name or f"子題 {idxs[0]}"),
        "subtopic_idxs": idxs,
        "min_notes": DEFAULT_MIN_NOTES,
        "total": len(notes),
        "uncovered": sum(1 for n in notes if not n["covered"]),
        "notes": notes,
        "drafts": [{"id": str(i), "title": t, "draft_type": dt, "status": st, "created_at": ca, "notes_used": int(h)}
                   for i, t, dt, st, ca, h in draft_rows],
    }
