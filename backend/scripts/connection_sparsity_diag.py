"""
連結稀疏度診斷 —— 唯讀，不動正式 pipeline。

承接 leiden_resolution_scan.py 的發現（連結圖有一條孤兒/配對尾巴）。
這支回答 Plan A 的核心問題：降 connection_similarity_threshold / 提高
max_connections_per_note，到底能不能把孤兒 note 撈進有意義的領域，
還是只會製造假連結？

做三件事：
  1. note 的連結度數分布（0 / 1 / 2 / 3+ 條連結各幾則）
  2. 抽樣孤兒 note（0 連結），查它們「最近鄰居相似度」的分布
     → 看降門檻到 0.60 / 0.55 / 0.50 各能救回多少孤兒
  3. 估算：把 threshold 降到 X、max 提到 Y，大約多生出多少候選邊

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/connection_sparsity_diag.py

本 script 純查詢，不寫入。
"""
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

SAMPLE_ISOLATED = 300          # 抽樣孤兒數
CANDIDATE_THRESHOLDS = [0.50, 0.55, 0.60, 0.65]  # 模擬的門檻


async def main():
    async with AsyncSessionLocal() as db:
        # ── 1. 度數分布 ─────────────────────────────────────────
        ready = (await db.execute(text(
            "SELECT id FROM notes "
            "WHERE status IN ('ready','linking_pending') AND embedding IS NOT NULL"
        ))).scalars().all()
        ready_set = set(ready)

        deg = Counter()
        edges = (await db.execute(text(
            "SELECT source_note_id, target_note_id FROM connections"
        ))).all()
        for s, t in edges:
            deg[s] += 1
            deg[t] += 1

        bucket = Counter()
        for nid in ready_set:
            d = deg.get(nid, 0)
            bucket["0" if d == 0 else "1" if d == 1 else "2" if d == 2 else "3+"] += 1

        total = len(ready_set)
        print("=" * 64)
        print("連結稀疏度診斷 —— 唯讀")
        print("=" * 64)
        print(f"可連結 note 總數 (ready/linking_pending 且有 embedding): {total}")
        print("-" * 64)
        print("連結度數分布：")
        for k in ["0", "1", "2", "3+"]:
            c = bucket.get(k, 0)
            pct = 100 * c / total if total else 0
            print(f"  {k:>3} 條連結: {c:>5} 則  ({pct:4.1f}%)")
        isolated = [n for n in ready_set if deg.get(n, 0) == 0]
        print(f"\n孤兒 note (0 連結): {len(isolated)} 則 ← Plan A 要救的對象")

        # ── 2. 抽樣孤兒，查最近鄰居相似度 ──────────────────────────
        sample = isolated[:SAMPLE_ISOLATED]
        print("-" * 64)
        print(f"抽樣 {len(sample)} 則孤兒，查各自『最佳鄰居相似度』分布：")

        best_sims = []
        for nid in sample:
            row = (await db.execute(text("""
                SELECT 1.0 - vec_distance_cosine(n2.embedding, n1.embedding) AS sim
                FROM notes n1, notes n2
                WHERE n1.id = :nid
                  AND n2.id != :nid
                  AND n2.embedding IS NOT NULL
                  AND n2.status IN ('ready','linking_pending')
                ORDER BY vec_distance_cosine(n1.embedding, n2.embedding)
                LIMIT 1
            """), {"nid": nid})).first()
            if row and row.sim is not None:
                best_sims.append(float(row.sim))

        # 分桶
        sim_buckets = Counter()
        for s in best_sims:
            if s >= 0.65:
                sim_buckets["≥0.65 (現門檻就該連到，可能是 max 限制)"] += 1
            elif s >= 0.60:
                sim_buckets["0.60–0.65"] += 1
            elif s >= 0.55:
                sim_buckets["0.55–0.60"] += 1
            elif s >= 0.50:
                sim_buckets["0.50–0.55"] += 1
            else:
                sim_buckets["<0.50 (真孤兒，降門檻也救不回)"] += 1

        print(f"  (有效查得 {len(best_sims)} 則)")
        for label in ["≥0.65 (現門檻就該連到，可能是 max 限制)", "0.60–0.65",
                      "0.55–0.60", "0.50–0.55", "<0.50 (真孤兒，降門檻也救不回)"]:
            c = sim_buckets.get(label, 0)
            pct = 100 * c / len(best_sims) if best_sims else 0
            print(f"    {label}: {c} 則 ({pct:.1f}%)")

        # ── 3. 降門檻可救回的累積比例 ──────────────────────────────
        print("-" * 64)
        print("降門檻可救回的孤兒比例（抽樣推估）：")
        for th in CANDIDATE_THRESHOLDS:
            rescued = sum(1 for s in best_sims if s >= th)
            pct = 100 * rescued / len(best_sims) if best_sims else 0
            tag = " ← 現值" if abs(th - 0.65) < 1e-9 else ""
            print(f"  門檻降到 {th:.2f}: 可救回約 {pct:4.1f}% 的孤兒{tag}")

        print("\n" + "=" * 64)
        print("判讀：")
        print(" - 若大量孤兒最佳鄰居落在 0.55–0.65 → 降門檻到 0.55/0.60 能有效撈回，做 A 划算。")
        print(" - 若大量孤兒 <0.50 → 它們是真‧主題孤立，降門檻只會加雜訊；")
        print("   這類應改用『質心 fallback』在 Leiden 後補歸最近領域，而非硬連邊。")
        print(" - 若很多孤兒 ≥0.65 → 問題不在門檻而在 max_connections_per_note 太低(3)，提高即可。")
        print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
