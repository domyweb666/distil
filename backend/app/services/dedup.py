"""
近重複筆記：判定、挑留下的那篇、合併。

背景（docs/linking_audit_2026-11-07.md）：content_hash 只擋「正規化後完全相同」，
同一段文字差兩三個字、簡繁或標點不同、截掉一句的版本都溜進來，全庫 35% 筆記有
相似度 ≥0.95 的雙胞胎。雙胞胎佔掉連結名額、灌水連結數、同一段會進同一篇草稿兩次。

兩個入口共用這裡的邏輯：
  - Stage 2（workers/tasks/process_note.py）：新筆記算完 embedding 後，查最近鄰是不是近重複
  - scripts/dedup_near_duplicates.py：對既有筆記一次性全量合併

規則：相似度 ≥ SIM_FLOOR，且 dedup_key 後一篇等於或包含另一篇、短的至少有長的
LEN_RATIO_FLOOR 長。留 dedup_key 最長的那篇（同長取最早建立），其餘標 status='duplicate'
並以 duplicate_of 指向留下那篇。不砍 row、不動 embedding，還原只要把 status 改回去。
「內容不同但高度相似」（同一段的兩種改寫）不算重複，不碰。
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ingestion.text_cleaner import dedup_key

logger = logging.getLogger(__name__)

SIM_FLOOR = 0.95          # OpenAI 刻度的相似度下限（實測 0.95 以上八成是機械性重複）；線上用 settings.dedup_similarity_floor
LEN_RATIO_FLOOR = 0.5     # 短的至少要有長的一半長，防「一句話被包含在長文裡」誤判
NEAREST_K = 5             # Stage 2 檢查最近的幾個鄰居（最近那個可能是改寫版，再看下一個）
DUPLICATE_STATUS = "duplicate"


# ── 純函式（好測）────────────────────────────────────────────

def classify_pair(text_a: str, text_b: str) -> str | None:
    """兩段文字是不是機械性重複。回 'same'（正規化後相同）、'subset'（一篇包含另一篇）
    或 None（不是重複，包含長度比不過安全閥的情況）。"""
    ka, kb = dedup_key(text_a or ""), dedup_key(text_b or "")
    if not ka or not kb:
        return None
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short) / len(long_) < LEN_RATIO_FLOOR:
        return None
    if ka == kb:
        return "same"
    if short in long_:
        return "subset"
    return None


def pick_canonical(candidates: Iterable[tuple[str, str, str | None]]) -> str:
    """candidates: (note_id, text, created_at)。留 dedup_key 最長者；同長取最早建立，再取 id 最小。"""
    ranked = sorted(candidates, key=lambda c: (-len(dedup_key(c[1] or "")), c[2] or "", c[0]))
    if not ranked:
        raise ValueError("pick_canonical: 沒有候選")
    return ranked[0][0]


def build_merge_plan(
    pairs: Iterable[tuple[str, str]],
    texts: Mapping[str, str],
    created: Mapping[str, str | None],
) -> dict[str, list[str]]:
    """把已判定為機械性重複的配對 union-find 成群，每群挑一篇留下。

    回傳 {canonical_id: [duplicate_ids...]}（dup 清單排序過，結果決定性）。純函式。"""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    groups: dict[str, list[str]] = {}
    for nid in list(parent):
        groups.setdefault(find(nid), []).append(nid)

    plan: dict[str, list[str]] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        canon = pick_canonical((m, texts.get(m, ""), created.get(m)) for m in members)
        plan[canon] = sorted(m for m in members if m != canon)
    return plan


# ── DB 操作 ─────────────────────────────────────────────────

async def merge_duplicate(db: AsyncSession, dup_id: str, canon_id: str) -> dict:
    """把 dup 併進 canon。不 commit，由呼叫端決定交易邊界。

    做的事：標籤併入 canon（已有的不重複）、連結改指 canon（變成自連或撞到既有邊就刪）、
    leiden_assignments 刪掉 dup 那列（下次重建重算）、原本指著 dup 的其他重複改指 canon、
    dup 標 status='duplicate' + duplicate_of。不砍 row、不動 embedding、不碰草稿 meta
    （草稿去重看筆記集合覆蓋率，少一個 id 只會讓配對「未覆蓋數」變動）。"""
    if dup_id == canon_id:
        raise ValueError("merge_duplicate: dup 與 canon 是同一篇")
    from app.models.tag import NoteTag

    stats = {"tags_merged": 0, "conns_repointed": 0, "conns_dropped": 0}

    # 標籤：dup 有、canon 沒有的，掛到 canon
    dup_tags = set((await db.execute(
        select(NoteTag.tag_id).where(NoteTag.note_id == dup_id)
    )).scalars().all())
    canon_tags = set((await db.execute(
        select(NoteTag.tag_id).where(NoteTag.note_id == canon_id)
    )).scalars().all())
    for tid in sorted(dup_tags - canon_tags):
        db.add(NoteTag(note_id=canon_id, tag_id=tid))
        stats["tags_merged"] += 1
    await db.flush()

    # 連結：改指 canon；自連或撞到既有邊就刪
    conns = (await db.execute(text(
        "SELECT id, source_note_id, target_note_id FROM connections "
        "WHERE source_note_id = :d OR target_note_id = :d"
    ), {"d": dup_id})).all()
    for cid, s, t in conns:
        ns = canon_id if s == dup_id else s
        nt = canon_id if t == dup_id else t
        if ns == nt:
            await db.execute(text("DELETE FROM connections WHERE id = :cid"), {"cid": cid})
            stats["conns_dropped"] += 1
            continue
        clash = (await db.execute(text(
            "SELECT 1 FROM connections WHERE id != :cid AND ("
            "(source_note_id = :s AND target_note_id = :t) OR (source_note_id = :t AND target_note_id = :s)"
            ") LIMIT 1"
        ), {"cid": cid, "s": ns, "t": nt})).first()
        if clash:
            await db.execute(text("DELETE FROM connections WHERE id = :cid"), {"cid": cid})
            stats["conns_dropped"] += 1
        else:
            await db.execute(text(
                "UPDATE connections SET source_note_id = :s, target_note_id = :t WHERE id = :cid"
            ), {"s": ns, "t": nt, "cid": cid})
            stats["conns_repointed"] += 1

    # Leiden 平行層：dup 那列拿掉（canon 若還沒入圖，下次維護重建會補）
    await db.execute(text("DELETE FROM leiden_assignments WHERE note_id = :d"), {"d": dup_id})

    # 不動 updated_at：那是「內容何時改過」，不是帳務時間。第一版有更新，結果 2,113 則重複
    # 全浮到筆記清單最上面（清單按 updated_at 排）；已從備份把時間還原（2026-11-08）。
    # 原本指著 dup 的重複筆記改指 canon（避免鏈）
    await db.execute(text(
        "UPDATE notes SET duplicate_of = :c WHERE duplicate_of = :d"
    ), {"c": canon_id, "d": dup_id})
    await db.execute(text(
        "UPDATE notes SET status = :st, duplicate_of = :c, error_message = NULL WHERE id = :d"
    ), {"st": DUPLICATE_STATUS, "c": canon_id, "d": dup_id})
    return stats


async def find_near_duplicate(db: AsyncSession, note) -> tuple[str, str, str | None, float, str] | None:
    """查 note 最近的幾個 ready 鄰居，回第一個判定為機械性重複的：
    (other_id, other_text, other_created_at, similarity, kind)。沒有就 None。

    只看 status='ready'：linking_pending 的是正在處理中的筆記，避免兩個 worker 互改。"""
    if note.embedding is None:
        return None
    from app.config import settings
    max_distance = 1.0 - settings.dedup_similarity_floor
    rows = (await db.execute(text("""
        SELECT n2.id, n2.processed_text, n2.raw_content, n2.created_at,
               1.0 - vec_distance_cosine(n2.embedding, n1.embedding) AS sim
        FROM notes n1, notes n2
        WHERE n1.id = :nid AND n2.id != :nid
          AND n2.status = 'ready' AND n2.embedding IS NOT NULL
          AND vec_distance_cosine(n2.embedding, n1.embedding) <= :maxd
        ORDER BY vec_distance_cosine(n2.embedding, n1.embedding)
        LIMIT :k
    """), {"nid": note.id, "maxd": max_distance, "k": NEAREST_K})).all()
    note_text = note.processed_text or note.raw_content or ""
    for oid, otext, oraw, ocreated, sim in rows:
        other_text = otext or oraw or ""
        kind = classify_pair(note_text, other_text)
        if kind:
            return str(oid), other_text, ocreated, float(sim), kind
    return None


async def resolve_near_duplicate(db: AsyncSession, note) -> dict | None:
    """Stage 2 入口：note 若與既有筆記近重複，就地合併。

    回 None（不是重複）或 dict：role='duplicate' 代表 note 本身被併進 other（呼叫端應停止後續
    連結／分群）；role='canonical' 代表 other 比較短、被降為重複併進 note（note 照常往下走）。
    不 commit。"""
    match = await find_near_duplicate(db, note)
    if not match:
        return None
    other_id, other_text, other_created, sim, kind = match
    note_text = note.processed_text or note.raw_content or ""
    canon = pick_canonical([
        (str(note.id), note_text, note.created_at),
        (other_id, other_text, other_created),
    ])
    if canon == str(note.id):
        stats = await merge_duplicate(db, other_id, str(note.id))
        role = "canonical"
    else:
        stats = await merge_duplicate(db, str(note.id), other_id)
        role = "duplicate"
    logger.info("near-duplicate: note=%s %s other=%s sim=%.3f kind=%s %s",
                str(note.id)[:8], role, other_id[:8], sim, kind, stats)
    return {"role": role, "other_id": other_id, "similarity": sim, "kind": kind, **stats}
