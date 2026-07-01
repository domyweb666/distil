"""
Plan B 階段 3c runner：掃描 Leiden (領域, 子題) 配對、觸發草稿生成。

預設 DRY-RUN（只列會生哪些配對，不呼叫 LLM、不寫 Draft）。
加 --apply 才真的生成（會燒 token）。article 成功後預設接力
gap / contradiction / 跨領域 insight，--no-chain 可關（測試省 token 用）。

跑法（從 backend 目錄）：
    .venv/Scripts/python -X utf8 scripts/leiden_draft_trigger.py                 # dry-run
    .venv/Scripts/python -X utf8 scripts/leiden_draft_trigger.py --min 8         # 調門檻
    .venv/Scripts/python -X utf8 scripts/leiden_draft_trigger.py --apply --min 12  # 真的生成
    .venv/Scripts/python -X utf8 scripts/leiden_draft_trigger.py --apply --limit 1 --no-chain
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.tasks.leiden_draft import scan_and_trigger  # noqa: E402


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=8, help="配對至少幾則筆記才生草稿")
    ap.add_argument("--apply", action="store_true", help="真的生成(燒 token)，否則只 dry-run")
    ap.add_argument("--limit", type=int, default=None, help="只取前 N 個配對(先小批測試品質)")
    ap.add_argument("--no-chain", action="store_true", help="不接力 gap/contradiction/insight")
    args = ap.parse_args()

    r = await scan_and_trigger(min_notes=args.min, dry_run=not args.apply,
                               limit=args.limit, chain=not args.no_chain)
    print("=" * 56)
    print(f"Leiden 草稿觸發 —— {'APPLY(已生成)' if args.apply else 'DRY-RUN(未生成)'}")
    print(f"門檻: (領域,子題) 配對 >= {args.min} 則筆記"
          + ("　接力: 關" if args.no_chain else "　接力: 開"))
    print("=" * 56)
    print(f"符合門檻配對: {r['eligible_pairs']}")
    print(f"已生過 Leiden 草稿: {r['already_done']}")
    print(f"這次{'生成' if args.apply else '會生'}: {r['to_generate']}")
    print("-" * 56)
    for x in r["results"][:40]:
        tag = "✓ " + x.get("title", "")[:30] if x.get("generated") else f"{x['notes']}則"
        print(f"  領域#{x['domain']:>3} 子題#{x['subtopic']:>3} "
              f"[{x.get('name') or '(未命名)'}] — {tag}")
    if not args.apply:
        print("-" * 56)
        print("這是 DRY-RUN。確認清單 OK 後，加 --apply 真的生成（會燒 token）。")


if __name__ == "__main__":
    asyncio.run(main())
