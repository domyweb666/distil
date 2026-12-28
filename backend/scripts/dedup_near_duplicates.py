"""
近重複筆記一次性合併 —— 預設 DRY-RUN，加 --apply 才寫入。

背景：content_hash 只擋「正規化後完全相同」，同一段文字差兩三個字、簡繁或標點不同、
截掉一句的版本都進了庫，全庫 35% 筆記有相似度 ≥0.95 的雙胞胎
（docs/linking_audit_2026-11-07.md）。Stage 2 之後會在入口擋，這支處理既有的。

做法（規則都在 app/services/dedup.py，跟 Stage 2 同一套）：
  1. 讀全部 ready 筆記的 embedding，numpy 算 k=15 近鄰
  2. 相似度 ≥ --sim 的配對丟 classify_pair：正規化後相同或一篇包含另一篇才算重複
  3. union-find 成群，每群留 dedup_key 最長的那篇，其餘標 status='duplicate' + duplicate_of
  4. --apply 時先用 sqlite backup API 複製一份 DB 到 data_dir，再逐群合併（標籤併入、
     連結改指或刪、leiden_assignments 刪）。不砍 row、不動 embedding、不碰草稿。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/dedup_near_duplicates.py              # DRY-RUN
    .venv/Scripts/python -X utf8 scripts/dedup_near_duplicates.py --apply      # 真的寫入（先備份）
    .venv/Scripts/python -X utf8 scripts/dedup_near_duplicates.py --apply --limit 50   # 先合 50 群試水
參數：
    --sim        cosine 門檻，沒帶就依筆記庫的語意引擎取設定（OpenAI 0.95、本機 0.93）
    --limit N    只處理前 N 群（dry-run 也適用，方便抽看）
    --no-backup  --apply 時不先備份（不建議）
後端開著也能跑（短交易），但合併期間別同時匯入新筆記。
"""
from __future__ import annotations

import argparse
import asyncio
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.dedup import build_merge_plan, classify_pair  # noqa: E402
from app.services.ingestion.text_cleaner import dedup_key  # noqa: E402

K = 15


def _db_path() -> Path:
    from app.config import get_paths
    return Path(get_paths()["data_dir"]) / "ainote.db"


def _load(db_path: Path):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT id, title, processed_text, raw_content, created_at, embedding "
        "FROM notes WHERE status = 'ready' AND embedding IS NOT NULL"
    ).fetchall()
    con.close()
    ids = [r[0] for r in rows]
    titles = {r[0]: (r[1] or "") for r in rows}
    texts = {r[0]: (r[2] or r[3] or "") for r in rows}
    created = {r[0]: r[4] for r in rows}
    dim = len(rows[0][5]) // 4 if rows else 0      # 維度跟著筆記庫的語意引擎走
    emb = np.empty((len(rows), dim), dtype=np.float32)
    for i, r in enumerate(rows):
        emb[i] = np.frombuffer(r[5], dtype=np.float32, count=dim)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9
    return ids, titles, texts, created, emb


def _default_sim(dim: int) -> float:
    """引擎以筆記庫的向量維度為準，不看 config 寫的是哪個。"""
    from app.config import set_active_embedding_provider, settings
    from app.services.ai.embedder import DIMS
    provider = next((name for name, d in DIMS.items() if d == dim), None)
    if provider is None:
        sys.exit(f"不認得的向量維度 {dim}，請用 --sim 指定門檻")
    set_active_embedding_provider(provider)
    return settings.dedup_similarity_floor


def _knn_pairs(ids: list[str], emb: np.ndarray, sim_floor: float) -> set[tuple[str, str]]:
    n = len(ids)
    pairs: set[tuple[str, str]] = set()
    for st in range(0, n, 1024):
        block = emb[st:st + 1024] @ emb.T
        for r in range(block.shape[0]):
            block[r, st + r] = -1.0
        k = min(K, n - 1)
        part = np.argpartition(-block, k, axis=1)[:, :k]
        sims = np.take_along_axis(block, part, axis=1)
        for r in range(block.shape[0]):
            i = st + r
            for j, s in zip(part[r].tolist(), sims[r].tolist()):
                if s >= sim_floor:
                    a, b = ids[i], ids[j]
                    pairs.add((a, b) if a < b else (b, a))
    return pairs


def _hash_pairs(db_path: Path) -> set[tuple[str, str]]:
    """content_hash（v2 去重鍵）相同的 ready 筆記配對。

    同一段文字兩份，AI 配的標題摘要不同會把 embedding 拉開、cosine 掉到 0.95 以下，
    光靠 kNN 門檻會漏掉；正規化後完全相同是最確定的重複，不看 cosine 直接算。"""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT id, content_hash FROM notes "
        "WHERE status = 'ready' AND content_hash IS NOT NULL AND content_hash != '' "
        "ORDER BY content_hash, id"
    ).fetchall()
    con.close()
    by_hash: dict[str, list[str]] = {}
    for nid, h in rows:
        by_hash.setdefault(h, []).append(nid)
    pairs: set[tuple[str, str]] = set()
    for members in by_hash.values():
        for other in members[1:]:
            pairs.add((members[0], other))
    return pairs


def _backup(db_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = db_path.with_name(f"{db_path.stem}.bak-dedup-{stamp}{db_path.suffix}")
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(dest))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return dest


async def _apply(plan: dict[str, list[str]]) -> dict:
    from app.db.session import AsyncSessionLocal
    from app.services.dedup import merge_duplicate

    totals = Counter()
    done = 0
    t0 = time.time()
    for canon, dups in plan.items():
        async with AsyncSessionLocal() as db:
            for d in dups:
                stats = await merge_duplicate(db, d, canon)
                totals.update(stats)
                totals["notes_marked"] += 1
            await db.commit()
        done += 1
        if done % 200 == 0:
            print(f"  已合併 {done}/{len(plan)} 群（{time.time() - t0:.0f}s）")
    return dict(totals)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sim", type=float, default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args()

    db_path = _db_path()
    if not db_path.exists():
        sys.exit(f"找不到 DB：{db_path}")

    t0 = time.time()
    ids, titles, texts, created, emb = _load(db_path)
    print(f"ready 筆記 {len(ids):,}（{time.time() - t0:.1f}s）")
    if len(ids) < 2:
        print("筆記太少，沒事可做")
        return

    sim = args.sim if args.sim is not None else _default_sim(emb.shape[1])
    pairs = _knn_pairs(ids, emb, sim)
    kinds = Counter()
    mech: list[tuple[str, str]] = []
    for a, b in sorted(pairs):
        kind = classify_pair(texts[a], texts[b])
        kinds[kind or "不同內容（不動）"] += 1
        if kind:
            mech.append((a, b))
    hash_pairs = _hash_pairs(db_path) - pairs
    kinds["same（hash 撞到、cosine 未達門檻）"] = len(hash_pairs)
    mech.extend(sorted(hash_pairs))
    plan = build_merge_plan(mech, texts, created)
    if args.limit:
        plan = dict(list(plan.items())[: args.limit])
    n_dups = sum(len(v) for v in plan.values())
    sizes = Counter(len(v) + 1 for v in plan.values())

    print(f"相似度 ≥{sim} 的配對 {len(pairs):,}：{dict(kinds)}")
    print(f"合併群 {len(plan):,}，標為重複 {n_dups:,} 則，群大小 {sorted(sizes.items())}")
    print("抽樣 5 群：")
    for canon in list(plan)[:5]:
        print(f"  留 [{len(dedup_key(texts[canon]))}] {titles[canon][:32]}")
        for d in plan[canon]:
            print(f"     ← [{len(dedup_key(texts[d]))}] {titles[d][:32]}")

    if not args.apply:
        print("\nDRY-RUN，沒有寫入。加 --apply 才會合併。")
        return
    if not plan:
        print("沒有可合併的群。")
        return

    if not args.no_backup:
        dest = _backup(db_path)
        print(f"\n已備份 DB → {dest}")
    print(f"開始合併 {len(plan):,} 群…")
    totals = asyncio.run(_apply(plan))
    print(f"完成：{totals}")
    print("下一步：跑一次 Leiden 維護（scripts/leiden_maintain.py）讓地圖重算。")


if __name__ == "__main__":
    main()
