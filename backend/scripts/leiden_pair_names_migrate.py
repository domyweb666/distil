"""
一次性轉換：leiden_communities 子題列從「全域 subtopic」展開成「(domain, subtopic) 配對」。

背景：子題是獨立分割、會橫跨多個領域，全域一列一名會讓名字只代表最大領域
那塊（實例：(4,82) 內容是「時機 Kairos」，卻掛全域名「社羣演算法與輿論心理」）。
草稿層已改複合定址（commit d4e52da），本腳本把名稱層跟上。

做的事（idempotent，重跑無害）：
  1. 確保 domain_idx 欄位存在（backend 重啟時 init_db 也會加）
  2. 按 leiden_assignments 的實際配對展開子題列：
     - 只落在單一領域的子題 → 配對列直接沿用舊全域名（名字本來就準）
     - 橫跨多領域的子題 → 每個配對留 name=NULL，交給 LLM 按配對重新命名
  3. 刪掉舊全域子題列（domain_idx IS NULL）

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_pair_names_migrate.py           # dry-run
    .venv/Scripts/python -X utf8 scripts/leiden_pair_names_migrate.py --apply   # 寫入

寫入後接著補命名 + 同名去重（Haiku 命名、撞名群 Sonnet 對比重命名）：
    .venv/Scripts/python -X utf8 scripts/leiden_name_apply.py
"""
import argparse
import asyncio
import sys
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from app.db.session import AsyncSessionLocal, _engine  # noqa: E402


async def _ensure_column():
    try:
        async with _engine.begin() as conn:
            await conn.execute(text(
                "ALTER TABLE leiden_communities ADD COLUMN domain_idx INTEGER"))
        print("已新增欄位 leiden_communities.domain_idx")
    except Exception as exc:
        if "already exists" in str(exc).lower() or "duplicate column" in str(exc).lower():
            print("欄位 domain_idx 已存在，跳過")
        else:
            raise


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="實際寫入（預設 dry-run）")
    args = ap.parse_args()

    await _ensure_column()

    async with AsyncSessionLocal() as db:
        pair_counts = (await db.execute(text(
            "SELECT domain_idx, subtopic_idx, COUNT(*) FROM leiden_assignments "
            "GROUP BY domain_idx, subtopic_idx"
        ))).all()
        sub_rows = (await db.execute(text(
            "SELECT idx, domain_idx, name FROM leiden_communities WHERE level='subtopic'"
        ))).all()

        global_name = {int(s): nm for s, d, nm in sub_rows if d is None}
        existing_pairs = {(int(d), int(s)) for s, d, _nm in sub_rows if d is not None}

        pairs_by_sub = defaultdict(list)
        for d, s, c in pair_counts:
            pairs_by_sub[int(s)].append((int(d), int(c)))

        to_insert = []   # (domain, subtopic, size, name)
        for s, dlist in sorted(pairs_by_sub.items()):
            single = len(dlist) == 1
            for d, cnt in sorted(dlist):
                if (d, s) in existing_pairs:
                    continue
                name = global_name.get(s) if single else None
                to_insert.append((d, s, cnt, name))

        carried = sum(1 for x in to_insert if x[3])
        unnamed = len(to_insert) - carried
        straddling = sum(1 for s, dl in pairs_by_sub.items() if len(dl) > 1)
        print(f"assignments 實際配對數: {len(pair_counts)}")
        print(f"既有配對列: {len(existing_pairs)}  舊全域子題列: {len(global_name)}")
        print(f"將新增配對列: {len(to_insert)}（沿用舊名 {carried}、待命名 {unnamed}）")
        print(f"橫跨多領域的子題: {straddling} 個（其配對全部重新命名）")

        if not args.apply:
            print("\n(dry-run，加 --apply 才寫入)")
            return

        now = datetime.utcnow().isoformat()
        for d, s, cnt, name in to_insert:
            await db.execute(text(
                "INSERT INTO leiden_communities (id, level, idx, domain_idx, name, size, created_at) "
                "VALUES (:id, 'subtopic', :s, :d, :nm, :sz, :ct)"
            ), {"id": str(uuid.uuid4()), "s": s, "d": d, "nm": name, "sz": cnt, "ct": now})
        deleted = (await db.execute(text(
            "DELETE FROM leiden_communities WHERE level='subtopic' AND domain_idx IS NULL"
        ))).rowcount
        await db.commit()
        print(f"\n>>> 已寫入 {len(to_insert)} 列配對、刪除 {deleted} 列舊全域子題")
        print(">>> 下一步：.venv/Scripts/python -X utf8 scripts/leiden_name_apply.py")


if __name__ == "__main__":
    asyncio.run(main())
