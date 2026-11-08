"""
連結層重做第 2 步的開工腳本 —— 預設 DRY-RUN，加 --apply 才寫入。

做兩件事：
  1. 清掉 connections 裡「同一對筆記兩個方向各一列」的反向重複（舊 backfill 留下的）：
     留驗證過的那列；都驗證過或都沒驗證就留強度高的；再同就留 id 小的。
  2. 印出待重驗分布：linking_version 落後的 ready 筆記，依「驗證邊數」0 / 1 / 2+ 分桶，
     讓你知道 relink worker 接下來會先吃哪些。

不需要「版本歸零」：linking_version 是新欄位，舊筆記本來就是 NULL，relink worker
啟動後自己會從驗證邊最少的開始跑。想全庫重跑一次（例如之後再改規則）才用 --reset。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/relink_kickoff.py            # DRY-RUN
    .venv/Scripts/python -X utf8 scripts/relink_kickoff.py --apply    # 清反向重複邊
    .venv/Scripts/python -X utf8 scripts/relink_kickoff.py --apply --reset   # 另把全部 linking_version 歸零
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.connector import LINKING_VERSION, is_unverified_explanation  # noqa: E402


def _db_path() -> Path:
    from app.config import get_paths
    return Path(get_paths()["data_dir"]) / "ainote.db"


def _reverse_duplicates(con: sqlite3.Connection) -> list[str]:
    """回傳該刪的 connection id 清單。"""
    rows = con.execute(
        "SELECT id, source_note_id, target_note_id, strength, explanation FROM connections"
    ).fetchall()
    by_pair: dict[tuple[str, str], list[tuple]] = {}
    for cid, s, t, w, ex in rows:
        key = (s, t) if s < t else (t, s)
        by_pair.setdefault(key, []).append((cid, float(w or 0.0), ex or ""))
    to_delete: list[str] = []
    for members in by_pair.values():
        if len(members) < 2:
            continue
        # 排序：驗證過的優先、強度高優先、id 小優先；第一個留下，其餘刪
        members.sort(key=lambda m: (is_unverified_explanation(m[2]), -m[1], m[0]))
        to_delete.extend(m[0] for m in members[1:])
    return to_delete


def _due_distribution(con: sqlite3.Connection) -> tuple[int, Counter]:
    rows = con.execute(f"""
        SELECT n.id,
               (SELECT COUNT(*) FROM connections c
                 WHERE c.source_note_id = n.id AND substr(c.explanation, 1, 1) != '（')
             + (SELECT COUNT(*) FROM connections c
                 WHERE c.target_note_id = n.id AND substr(c.explanation, 1, 1) != '（') AS verified_deg
        FROM notes n
        WHERE n.status = 'ready' AND n.embedding IS NOT NULL
          AND COALESCE(n.linking_version, 0) < {int(LINKING_VERSION)}
    """).fetchall()
    buckets = Counter()
    for _nid, deg in rows:
        buckets["0 條驗證邊" if deg == 0 else "1 條" if deg == 1 else "2 條以上"] += 1
    return len(rows), buckets


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--reset", action="store_true", help="把全部 linking_version 歸零（全庫重跑）")
    args = ap.parse_args()

    db_path = _db_path()
    if not db_path.exists():
        sys.exit(f"找不到 DB：{db_path}")

    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA busy_timeout = 15000")
    cols = {r[1] for r in con.execute("PRAGMA table_info(notes)").fetchall()}
    if "linking_version" not in cols:
        sys.exit("notes.linking_version 還不存在：先啟動一次後端讓 init_db 補欄位，再跑這支。")

    dupes = _reverse_duplicates(con)
    total_edges = con.execute("SELECT COUNT(*) FROM connections").fetchone()[0]
    print(f"connections {total_edges:,} 列，反向重複該刪 {len(dupes):,} 列")

    due, buckets = _due_distribution(con)
    print(f"待重驗（linking_version < {LINKING_VERSION}）：{due:,} 則 → {dict(buckets)}")

    if not args.apply:
        print("\nDRY-RUN，沒有寫入。加 --apply 才會清反向重複邊。")
        return

    if dupes:
        with con:
            con.executemany("DELETE FROM connections WHERE id = ?", [(d,) for d in dupes])
        print(f"已刪 {len(dupes):,} 列反向重複邊")
    if args.reset:
        with con:
            n = con.execute("UPDATE notes SET linking_version = NULL WHERE linking_version IS NOT NULL").rowcount
        print(f"已把 {n:,} 則的 linking_version 歸零")
    con.close()
    print("完成。relink worker 會在後端啟動 90 秒後開始，從驗證邊最少的筆記吃起。")


if __name__ == "__main__":
    main()
