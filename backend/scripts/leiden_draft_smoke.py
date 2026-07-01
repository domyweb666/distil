"""
Leiden 3c smoke test —— 不呼叫 LLM、不寫 DB，驗證定址與接線的資料層。

檢查：
  1. dry-run 掃描可跑，候選都是 (domain, subtopic) 配對
  2. 定址不碰撞：每個配對抓到的筆記數 == leiden_assignments 該配對的筆數
     （特別驗證跨領域的 subtopic：舊 bug 會把多個領域混在一起）
  3. 去重邏輯：新舊兩種 marker 格式都認得（舊 leiden-sub-{s} 視為整個子題已生）
  4. 跨領域 peer 查詢 SQL 可跑，回傳的 peer 都在不同領域、距離遞增

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_draft_smoke.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
from app.workers.tasks.leiden_draft import (  # noqa: E402
    _fetch_pair_notes, _find_peer_pairs, _is_done, _marker,
    scan_and_trigger,
)

FAIL = 0


def check(name: str, ok: bool, detail: str = ""):
    global FAIL
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAIL += 1


async def main():
    print("=" * 56)
    print("Leiden 3c smoke test（無 LLM、不寫 DB）")
    print("=" * 56)

    # 1. dry-run 掃描
    r = await scan_and_trigger(min_notes=8, dry_run=True, limit=5)
    check("dry-run 掃描可跑", isinstance(r.get("results"), list),
          f"eligible={r['eligible_pairs']} done={r['already_done']} to_generate={r['to_generate']}")
    check("候選帶 (domain, subtopic)",
          all("domain" in x and "subtopic" in x for x in r["results"]))

    async with AsyncSessionLocal() as db:
        # 2. 挑「橫跨最多領域的 subtopic」驗證定址不混
        rows = (await db.execute(text(
            "SELECT subtopic_idx, COUNT(DISTINCT domain_idx) AS nd, COUNT(*) AS total "
            "FROM leiden_assignments GROUP BY subtopic_idx "
            "ORDER BY nd DESC, total DESC LIMIT 1"
        ))).one()
        sub, nd, total = int(rows[0]), int(rows[1]), int(rows[2])
        pair_counts = (await db.execute(text(
            "SELECT domain_idx, COUNT(*) FROM leiden_assignments "
            "WHERE subtopic_idx = :s GROUP BY domain_idx"
        ), {"s": sub})).all()
        print(f"  · 最跨領域的 subtopic #{sub}: 橫跨 {nd} 領域, 共 {total} 則")
        ok_all = True
        fetched_sum = 0
        for d, cnt in pair_counts:
            notes = await _fetch_pair_notes(db, int(d), sub)
            fetched_sum += len(notes)
            if len(notes) != int(cnt):
                ok_all = False
                print(f"    ✗ 配對({d},{sub}) 應 {cnt} 則，抓到 {len(notes)}")
        check("每個配對只抓自己領域的筆記", ok_all)
        check("配對加總 == subtopic 全量（沒漏抓）", fetched_sum == total,
              f"{fetched_sum} == {total}")
        if nd > 1:
            check("跨領域 subtopic 不再混成一包", all(int(c) < total for _d, c in pair_counts))

        # 3. 去重：新舊 marker 格式
        done = {f"leiden-sub-{sub}", _marker(99, 123)}
        check("舊格式 marker 擋下該子題所有領域",
              all(_is_done(int(d), sub, done) for d, _c in pair_counts))
        check("新格式 marker 只擋自己的配對",
              _is_done(99, 123, done) and not _is_done(98, 123, done))

        # 4. 跨領域 peer 查詢
        d0, s0 = int(pair_counts[0][0]), sub
        peers = await _find_peer_pairs(db, d0, s0, 0.0, 0.99, 5)
        check("peer 查詢 SQL 可跑", isinstance(peers, list), f"找到 {len(peers)} 個 peer")
        if peers:
            check("peer 都在不同領域", all(p["domain"] != d0 for p in peers))
            dists = [p["distance"] for p in peers]
            check("peer 依距離遞增", dists == sorted(dists),
                  " ".join(f"{x:.2f}" for x in dists))

    print("-" * 56)
    print("結果：" + ("全部通過 ✓" if FAIL == 0 else f"{FAIL} 項失敗 ✗"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
