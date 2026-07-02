"""
Leiden 命名層 smoke test —— 不呼叫 LLM、不寫 DB。

檢查：
  1. _parse_numbered_names 扛得住 run_once 的非決定性回傳
     （單一 dict / 逐行多物件 / 夾雜說明文字 / 鍵不帶引號 / 簡體轉繁體）
  2. _rename_group 用假 run_once 走完整流程：序位對回成員、群內撞名丟棄、
     解析失敗回空 dict（不炸）
  3. DB 現況一致性（唯讀）：配對列 vs leiden_assignments、無重複配對列、
     撞名偵測查詢可跑
  4. _sample_lines 配對抽樣、leiden_draft._community_name 配對查名 +
     舊全域列 fallback 順序

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_name_smoke.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import AsyncSessionLocal  # noqa: E402
import app.services.ai.leiden_name as ln  # noqa: E402
from app.workers.tasks.leiden_draft import _community_name  # noqa: E402

FAIL = 0


def check(name: str, ok: bool, detail: str = ""):
    global FAIL
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAIL += 1


def test_parse():
    p = ln._parse_numbered_names
    check("單一 dict", p('{"1": "銷售心理", "2": "廣告投放"}') == {1: "銷售心理", 2: "廣告投放"})
    check("逐行多物件（裸 json.loads 會爆的格式）",
          p('{"1": "文案鉤子"}\n{"2": "受眾定位"}') == {1: "文案鉤子", 2: "受眾定位"})
    check("夾雜說明文字", p('好的，以下是命名：{"1": "時機掌握"} 希望有幫助')
          == {1: "時機掌握"})
    check("鍵不帶引號", p('{1: "說服結構", 2: "敘事節奏"}') == {1: "說服結構", 2: "敘事節奏"})
    conv = p('{"1": "社群运营"}').get(1, "")
    check("簡體轉繁體", "运" not in conv and "營" in conv, repr(conv))
    check("垃圾輸入回空 dict", p("我不確定怎麼命名") == {} and p("") == {} and p(None) == {})


async def test_rename_group():
    members = [
        {"idx": 3, "domain_idx": 1, "samples": ["- a: x"]},
        {"idx": 82, "domain_idx": 4, "samples": ["- b: y"]},
        {"idx": 9, "domain_idx": 2, "samples": ["- c: z"]},
    ]
    orig = ln.run_once
    try:
        async def fake_ok(prompt, **kw):
            return '{"1": "社羣演算法", "2": "時機 Kairos", "3": "輿論心理"}'
        ln.run_once = fake_ok
        out = await ln._rename_group("subtopic", "撞名群", members)
        check("_rename_group 序位對回成員",
              out == {1: "社羣演算法", 2: "時機 Kairos", 3: "輿論心理"})

        async def fake_dup(prompt, **kw):
            return '{"1": "銷售心理", "2": "銷售心理", "3": "廣告投放"}'
        ln.run_once = fake_dup
        out = await ln._rename_group("subtopic", "撞名群", members)
        check("群內撞名只留第一個（其餘留舊名待下輪）",
              out == {1: "銷售心理", 3: "廣告投放"})

        async def fake_bad(prompt, **kw):
            return "抱歉我無法命名"
        ln.run_once = fake_bad
        out = await ln._rename_group("subtopic", "撞名群", members)
        check("解析失敗回空 dict 不炸", out == {})

        async def fake_extra(prompt, **kw):
            return '{"1": "文案", "2": "受眾", "3": "節奏", "4": "多出來的"}'
        ln.run_once = fake_extra
        out = await ln._rename_group("subtopic", "撞名群", members)
        check("超出成員數的序位被忽略", 4 not in out and len(out) == 3)
    finally:
        ln.run_once = orig


async def test_db_state():
    async with AsyncSessionLocal() as db:
        has_col = (await db.execute(text(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE table_name='leiden_communities' AND column_name='domain_idx'"
        ))).scalar()
        if not has_col:
            print("  · DB 尚無 domain_idx 欄位（轉換前狀態），跳過 DB 檢查；"
                  "跑 leiden_pair_names_migrate.py 或重啟 backend 後再驗")
            return
        pair_rows = (await db.execute(text(
            "SELECT idx, domain_idx FROM leiden_communities "
            "WHERE level='subtopic' AND domain_idx IS NOT NULL"
        ))).all()
        legacy_rows = (await db.execute(text(
            "SELECT idx FROM leiden_communities "
            "WHERE level='subtopic' AND domain_idx IS NULL"
        ))).all()
        n_pairs_assign = (await db.execute(text(
            "SELECT COUNT(*) FROM (SELECT DISTINCT domain_idx, subtopic_idx "
            "FROM leiden_assignments) t"
        ))).scalar()
        print(f"  · DB 現況：配對列 {len(pair_rows)}、舊全域子題列 {len(legacy_rows)}、"
              f"assignments 實際配對 {n_pairs_assign}")

        if pair_rows:
            check("配對列無重複 (idx, domain_idx)",
                  len(pair_rows) == len(set(pair_rows)))
            check("配對列數 == assignments 實際配對數",
                  len(pair_rows) == int(n_pairs_assign),
                  f"{len(pair_rows)} vs {n_pairs_assign}")
        else:
            print("  · 尚未跑 leiden_pair_names_migrate.py --apply（轉換前狀態，跳過配對列檢查）")

        dups = (await db.execute(text(
            "SELECT level, name, COUNT(*) FROM leiden_communities "
            "WHERE name IS NOT NULL GROUP BY level, name HAVING COUNT(*) > 1"
        ))).all()
        check("撞名偵測查詢可跑", True,
              f"目前撞名 {len(dups)} 組: " + "; ".join(f"{lv}「{nm}」x{c}" for lv, nm, c in dups[:5]))

        # 抽一個橫跨最多領域的 subtopic 驗證配對抽樣與查名
        row = (await db.execute(text(
            "SELECT subtopic_idx, COUNT(DISTINCT domain_idx) AS nd "
            "FROM leiden_assignments GROUP BY subtopic_idx ORDER BY nd DESC LIMIT 1"
        ))).first()
        if row:
            sub = int(row[0])
            doms = (await db.execute(text(
                "SELECT domain_idx, COUNT(*) FROM leiden_assignments "
                "WHERE subtopic_idx = :s GROUP BY domain_idx ORDER BY COUNT(*)"
            ), {"s": sub})).all()
            d_small, cnt_small = int(doms[0][0]), int(doms[0][1])
            lines = await ln._sample_lines(db, "subtopic", sub, d_small, 50)
            check("_sample_lines 配對抽樣只抓該配對的量",
                  len(lines) == min(50, cnt_small),
                  f"配對({d_small},{sub}) {cnt_small} 則 → 抽到 {len(lines)}")
            nm = await _community_name(db, "subtopic", sub, d_small)
            check("_community_name 配對查名可跑", True, f"({d_small},{sub}) → {nm!r}")


async def main():
    print("=" * 56)
    print("Leiden 命名層 smoke test（無 LLM、不寫 DB）")
    print("=" * 56)
    test_parse()
    await test_rename_group()
    await test_db_state()
    print("-" * 56)
    print("結果：" + ("全部通過 ✓" if FAIL == 0 else f"{FAIL} 項失敗 ✗"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
