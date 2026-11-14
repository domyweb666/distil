"""Trigram 側表的維護與查詢（關鍵字相似度的索引）。

為什麼有這個：similarity() 在 SQLite 是 Python UDF、沒有索引，每次查詢都全表重切 trigram。
這裡把每則筆記 title / summary 的 trigram 預先存進 note_trigrams，查詢改成純 SQL 聚合。
分數公式與 pg_trgm 相同（共同數 / 聯集數），trigram 一律用 vector_sqlite._trigrams 算，
所以算出來的分數和舊 UDF 完全一樣。

維護靠三層，後面的替前面兜底：
1. Note 的 ORM 事件（新增 / 更新 / 刪除時同一個 transaction 內跟著改）
2. 繞過 ORM 的批次刪除，由呼叫端明確呼叫 remove_note_trigrams
3. 啟動時 sync_all_note_trigrams 靠 src_hash 把漏掉的補齊

啟動同步跑完前 is_ready() 為 False，查詢端要退回舊的 UDF 路徑（結果相同，只是慢）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Iterable

from sqlalchemy import bindparam, event, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.vector_sqlite import _trigrams
from app.models.note import Note

logger = logging.getLogger(__name__)

FIELD_TITLE = 0
FIELD_SUMMARY = 1
_SYNC_BATCH = 500

# 側表是否已與 notes 對齊（本行程內）。只有啟動同步成功跑完才會設為 True。
_ready = False
_sync_task: asyncio.Task | None = None


def is_ready() -> bool:
    return _ready


def mark_ready(value: bool = True) -> None:
    global _ready
    _ready = value


def _src_hash(title: str | None, summary: str | None) -> str:
    raw = f"{title or ''}\x00{summary or ''}".encode("utf-8", "surrogatepass")
    return hashlib.blake2b(raw, digest_size=16).hexdigest()


# ── 查詢 ────────────────────────────────────────────────

# 用法：SCORED_CTE + "SELECT ... FROM scored JOIN notes n ON n.id = scored.note_id ..."
# 參數 :q_tris（JSON 陣列）、:nq（查詢 trigram 個數），由 trigram_query_params() 產生。
# 一定要 CROSS JOIN：SQLite 的 CROSS JOIN 會固定 join 順序；寫成普通 JOIN 時
# 規劃器會選全表掃 note_trigrams，慢幾百倍。
SCORED_CTE = """
WITH q(tri) AS (SELECT value FROM json_each(:q_tris)),
shared AS (
    SELECT t.key, t.field, COUNT(*) AS c
    FROM q CROSS JOIN note_trigrams t ON t.tri = q.tri
    GROUP BY t.key, t.field
),
scored AS (
    SELECT k.note_id,
           MAX(CAST(s.c AS REAL) /
               ((CASE s.field WHEN 0 THEN k.n_title ELSE k.n_summary END) + :nq - s.c)) AS score
    FROM shared s JOIN note_trigram_keys k ON k.key = s.key
    GROUP BY k.note_id
)
"""


def trigram_query_params(query_text: str) -> dict | None:
    """查詢字串 → SCORED_CTE 要的參數；切不出任何 trigram（空字串、全空白）回 None。"""
    tris = sorted(_trigrams(query_text or ""))
    if not tris:
        return None
    return {"q_tris": json.dumps(tris, ensure_ascii=False), "nq": len(tris)}


# ── 維護（同步版核心，吃 SQLAlchemy 的同步 Connection）──────────

_SELECT_KEYS = text(
    "SELECT note_id, key, src_hash FROM note_trigram_keys WHERE note_id IN :ids"
).bindparams(bindparam("ids", expanding=True))
_DELETE_TRIS = text("DELETE FROM note_trigrams WHERE key IN :keys").bindparams(
    bindparam("keys", expanding=True)
)
_DELETE_KEYS = text("DELETE FROM note_trigram_keys WHERE key IN :keys").bindparams(
    bindparam("keys", expanding=True)
)


def refresh_on_connection(conn, rows: Iterable[tuple[str, str | None, str | None]]) -> int:
    """把 (note_id, title, summary) 這批筆記的側表列更新到最新。回傳實際重寫的則數。

    src_hash 對得上的直接跳過；對不上的刪掉舊 trigram 列、重寫並更新個數與雜湊。
    """
    wanted = {str(nid): (title, summary, _src_hash(title, summary)) for nid, title, summary in rows}
    if not wanted:
        return 0

    existing = {
        r.note_id: (r.key, r.src_hash)
        for r in conn.execute(_SELECT_KEYS, {"ids": list(wanted)})
    }
    stale = [nid for nid, (_, _, h) in wanted.items() if existing.get(nid, (None, None))[1] != h]
    if not stale:
        return 0

    tris: dict[str, tuple[set[str], set[str]]] = {
        nid: (_trigrams(wanted[nid][0] or ""), _trigrams(wanted[nid][1] or "")) for nid in stale
    }

    old_keys = [existing[nid][0] for nid in stale if nid in existing]
    if old_keys:
        conn.execute(_DELETE_TRIS, {"keys": old_keys})
        conn.execute(
            text(
                "UPDATE note_trigram_keys SET src_hash = :h, n_title = :nt, n_summary = :ns "
                "WHERE note_id = :nid"
            ),
            [
                {"h": wanted[nid][2], "nt": len(tris[nid][0]), "ns": len(tris[nid][1]), "nid": nid}
                for nid in stale if nid in existing
            ],
        )

    new_ids = [nid for nid in stale if nid not in existing]
    if new_ids:
        conn.execute(
            text(
                "INSERT INTO note_trigram_keys (note_id, src_hash, n_title, n_summary) "
                "VALUES (:nid, :h, :nt, :ns)"
            ),
            [
                {"nid": nid, "h": wanted[nid][2], "nt": len(tris[nid][0]), "ns": len(tris[nid][1])}
                for nid in new_ids
            ],
        )

    keys = {r.note_id: r.key for r in conn.execute(_SELECT_KEYS, {"ids": stale})}
    tri_rows = [
        {"tri": tri, "key": keys[nid], "field": field}
        for nid in stale
        for field, tri_set in ((FIELD_TITLE, tris[nid][0]), (FIELD_SUMMARY, tris[nid][1]))
        for tri in tri_set
    ]
    if tri_rows:
        conn.execute(
            text("INSERT OR IGNORE INTO note_trigrams (tri, key, field) VALUES (:tri, :key, :field)"),
            tri_rows,
        )
    return len(stale)


def remove_on_connection(conn, note_ids: Iterable[str]) -> None:
    ids = [str(i) for i in note_ids]
    if not ids:
        return
    keys = [r.key for r in conn.execute(_SELECT_KEYS, {"ids": ids})]
    if keys:
        conn.execute(_DELETE_TRIS, {"keys": keys})
        conn.execute(_DELETE_KEYS, {"keys": keys})


# ── 維護（async 包裝，給 API / worker 用）────────────────────

async def refresh_note_trigrams(db: AsyncSession, note: Note) -> bool:
    """更新單則筆記的側表列（與呼叫端同一個 transaction）。回傳是否真的重寫。"""
    row = (str(note.id), note.title, note.summary)
    return bool(await db.run_sync(lambda s: refresh_on_connection(s.connection(), [row])))


async def remove_note_trigrams(db: AsyncSession, note_ids: str | Iterable[str]) -> None:
    """刪掉筆記的側表列。繞過 ORM 的批次刪除（sql_delete）要自己呼叫這個。"""
    ids = [note_ids] if isinstance(note_ids, str) else list(note_ids)
    for i in range(0, len(ids), _SYNC_BATCH):
        chunk = ids[i:i + _SYNC_BATCH]
        await db.run_sync(lambda s, c=chunk: remove_on_connection(s.connection(), c))


async def sync_all_note_trigrams(db: AsyncSession) -> dict:
    """把側表對齊 notes：補缺的、重算過期的、刪掉筆記已不存在的。分批 commit。"""
    stats = {"refreshed": 0, "orphans_removed": 0, "notes": 0}

    # 1) 孤兒：側表有、notes 已經沒有
    orphan_keys = (await db.execute(text(
        "SELECT key FROM note_trigram_keys WHERE note_id NOT IN (SELECT id FROM notes)"
    ))).scalars().all()
    for i in range(0, len(orphan_keys), _SYNC_BATCH):
        chunk = list(orphan_keys[i:i + _SYNC_BATCH])
        await db.execute(_DELETE_TRIS, {"keys": chunk})
        await db.execute(_DELETE_KEYS, {"keys": chunk})
        await db.commit()
    stats["orphans_removed"] = len(orphan_keys)

    # 2) 缺的與過期的：照 rowid 游標分批走，不把整庫讀進記憶體
    last_rowid = 0
    while True:
        rows = (await db.execute(
            text(
                "SELECT n.rowid AS rid, n.id, n.title, n.summary, k.src_hash "
                "FROM notes n LEFT JOIN note_trigram_keys k ON k.note_id = n.id "
                "WHERE n.rowid > :last ORDER BY n.rowid LIMIT :lim"
            ),
            {"last": last_rowid, "lim": _SYNC_BATCH},
        )).all()
        if not rows:
            break
        last_rowid = rows[-1].rid
        stats["notes"] += len(rows)

        stale_ids = [r.id for r in rows if r.src_hash != _src_hash(r.title, r.summary)]
        if stale_ids:
            # 先做一次不影響資料的寫入來拿寫鎖，再重讀 title/summary：
            # sqlite3 驅動在 SELECT 時不會開 transaction，不先拿鎖的話，
            # worker 可能在「讀到舊內容」和「寫側表」之間改了筆記，舊內容就蓋掉新的。
            await db.execute(text("DELETE FROM note_trigram_keys WHERE key = -1"))
            fresh = (await db.execute(
                text("SELECT id, title, summary FROM notes WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": stale_ids},
            )).all()
            payload = [(r.id, r.title, r.summary) for r in fresh]
            stats["refreshed"] += await db.run_sync(
                lambda s, p=payload: refresh_on_connection(s.connection(), p)
            )
        await db.commit()
        await asyncio.sleep(0)  # 讓出事件迴圈，別卡住 /health 與其他請求

    return stats


async def _run_startup_sync() -> None:
    from app.db.session import AsyncSessionLocal

    started = time.perf_counter()
    try:
        async with AsyncSessionLocal() as db:
            stats = await sync_all_note_trigrams(db)
        mark_ready(True)
        logger.info(
            "trigram 側表同步完成：%d 則筆記、重寫 %d、清掉孤兒 %d，耗時 %.1fs",
            stats["notes"], stats["refreshed"], stats["orphans_removed"],
            time.perf_counter() - started,
        )
    except Exception:
        # 沒同步成功就維持 not ready，關鍵字查詢繼續走舊的 UDF 路徑
        logger.exception("trigram 側表同步失敗，關鍵字查詢暫時退回逐列計算")


def start_background_sync() -> asyncio.Task:
    """啟動流程呼叫：背景跑同步，不擋啟動。"""
    global _sync_task
    mark_ready(False)
    _sync_task = asyncio.create_task(_run_startup_sync())
    return _sync_task


# ── ORM 事件：Note 寫入時側表同一個 transaction 跟著走 ───────────
# 掛在 mapper 上而不是散在各個寫入點，worker 狀態機的程式碼一行都不用動。
# 側表壞了不該拖垮筆記寫入：失敗只記 log，下次啟動的 sync 會補回來。

def _on_note_saved(_mapper, connection, target: Note) -> None:
    try:
        with connection.begin_nested():
            refresh_on_connection(connection, [(str(target.id), target.title, target.summary)])
    except Exception as exc:
        logger.warning("trigram 側表更新失敗（note %s）：%s", str(target.id)[:8], exc)


def _on_note_deleted(_mapper, connection, target: Note) -> None:
    try:
        with connection.begin_nested():
            remove_on_connection(connection, [str(target.id)])
    except Exception as exc:
        logger.warning("trigram 側表清除失敗（note %s）：%s", str(target.id)[:8], exc)


event.listen(Note, "after_insert", _on_note_saved)
event.listen(Note, "after_update", _on_note_saved)
event.listen(Note, "after_delete", _on_note_deleted)
