"""
連結回補 (backfill re-link) —— 預設 DRY-RUN，加 --apply 才寫入。

承接 connection_sparsity_diag.py 的根因：connector 只在 note 進來時跑一次、
單向、只取 top-3，導致大量真實的 ≥門檻 配對從未建成邊（50% note 是孤兒，
其中 81% 其實有 ≥0.65 的鄰居）。

這支對「全部 ready note」重跑相似度，補上缺失的邊。邊格式與 connector.py
的 Phase 2a 完全一致（connection_type='semantic', strength=sim）。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/backfill_relink.py              # DRY-RUN，只統計
    .venv/Scripts/python -X utf8 scripts/backfill_relink.py --threshold 0.60 --max 6
    .venv/Scripts/python -X utf8 scripts/backfill_relink.py --apply --max 6   # 真的寫入

參數：
    --threshold  相似度門檻，預設 0.65（與正式 connection_similarity_threshold 一致）
    --max        每則 note 取幾個最近鄰補邊，預設 6（正式預設是 3，提高讓圖更稠密）
    --apply      實際寫入；不加則只 DRY-RUN 列統計

DRY-RUN 不寫入任何資料。--apply 前請先備份 connections 表。
"""
import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

BACKFILL_EXPLANATION = "（backfill 回補：依向量相似度補連，未經 LLM 驗證）"


def pair_key(a, b):
    return (a, b) if a < b else (b, a)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.65)
    ap.add_argument("--max", type=int, default=6)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    max_distance = 1.0 - args.threshold
    mode = "APPLY (寫入)" if args.apply else "DRY-RUN (只統計)"

    print("=" * 64)
    print(f"連結回補 backfill —— {mode}")
    print(f"門檻={args.threshold}  每則取 top-{args.max} 鄰居")
    print("=" * 64)

    async with AsyncSessionLocal() as db:
        notes = (await db.execute(text(
            "SELECT id FROM notes "
            "WHERE status IN ('ready','linking_pending') AND embedding IS NOT NULL"
        ))).scalars().all()
        print(f"待掃描 note: {len(notes)}")

        # 既有邊 → set of frozen pairs
        existing = set()
        for s, t in (await db.execute(text(
            "SELECT source_note_id, target_note_id FROM connections"
        ))).all():
            existing.add(pair_key(s, t))
        print(f"既有邊: {len(existing)}")
        print("-" * 64)

        deg_before = Counter()
        for a, b in existing:
            deg_before[a] += 1
            deg_before[b] += 1
        isolated_before = sum(1 for n in notes if deg_before.get(n, 0) == 0)

        new_pairs = {}  # pair_key -> (source, target, sim) 本次要新增的
        scanned = 0
        for nid in notes:
            rows = (await db.execute(text("""
                SELECT n2.id AS tid, 1.0 - vec_distance_cosine(n2.embedding, n1.embedding) AS sim
                FROM notes n1, notes n2
                WHERE n1.id = :nid
                  AND n2.id != :nid
                  AND n2.embedding IS NOT NULL
                  AND n2.status IN ('ready','linking_pending')
                  AND vec_distance_cosine(n2.embedding, n1.embedding) <= :maxd
                ORDER BY vec_distance_cosine(n1.embedding, n2.embedding)
                LIMIT :k
            """), {"nid": nid, "maxd": max_distance, "k": args.max})).all()
            for tid, sim in rows:
                pk = pair_key(nid, tid)
                if pk in existing or pk in new_pairs:
                    continue
                new_pairs[pk] = (nid, tid, float(sim))
            scanned += 1
            if scanned % 1000 == 0:
                print(f"  ...已掃描 {scanned}/{len(notes)}，累積新邊 {len(new_pairs)}")

        # 統計衝擊
        deg_after = Counter(deg_before)
        for (a, b, _sim) in new_pairs.values():
            deg_after[a] += 1
            deg_after[b] += 1
        isolated_after = sum(1 for n in notes if deg_after.get(n, 0) == 0)

        print("-" * 64)
        print(f"新增邊數:        {len(new_pairs)}")
        print(f"邊總數:          {len(existing)} → {len(existing) + len(new_pairs)}")
        print(f"孤兒 note:       {isolated_before} → {isolated_after}  "
              f"(救回 {isolated_before - isolated_after})")
        if new_pairs:
            sims = [s for *_x, s in new_pairs.values()]
            print(f"新邊相似度:      min {min(sims):.3f} / "
                  f"中位 {sorted(sims)[len(sims)//2]:.3f} / max {max(sims):.3f}")

        if not args.apply:
            print("-" * 64)
            print("這是 DRY-RUN，未寫入。確認衝擊 OK 後，加 --apply 實際補邊。")
            print("=" * 64)
            return

        # 實際寫入
        print("-" * 64)
        print("寫入中...")
        import uuid
        from datetime import datetime
        now = datetime.utcnow().isoformat()
        batch = []
        for (src, tgt, sim) in new_pairs.values():
            batch.append({
                "id": str(uuid.uuid4()),
                "s": src, "t": tgt,
                "st": min(1.0, max(0.0, sim)),
                "ex": BACKFILL_EXPLANATION,
                "ct": now,
            })
        # 分批 insert
        for i in range(0, len(batch), 500):
            chunk = batch[i:i + 500]
            await db.execute(text("""
                INSERT INTO connections
                    (id, source_note_id, target_note_id, connection_type, strength, explanation, created_at)
                VALUES (:id, :s, :t, 'semantic', :st, :ex, :ct)
                ON CONFLICT (source_note_id, target_note_id) DO NOTHING
            """), chunk)
        await db.commit()
        print(f"已寫入 {len(batch)} 條新邊。")
        print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
