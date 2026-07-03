"""draft_generator._extract_title_and_body 的無 LLM smoke test。

守住草稿標題／正文清理的容錯：模型在 agent 模式下偶發的 meta 前言
（「沒有寫檔權限，直接貼在對話裡。」）、殘留水平分隔線、H1 非置頂，
都不能洩進正文。對準 Leiden 大配對草稿實測踩到的三個真實 case。

跑法（backend 目錄）：.venv/Scripts/python -X utf8 scripts/draft_extract_smoke.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.draft_generator import _extract_title_and_body  # noqa: E402

CASES = [
    ("# 廣告的真實：從銷售本質到打動人心的所有法則\n\n## 廣告的本質就是銷售\n\n內文...",
     "廣告的真實：從銷售本質到打動人心的所有法則", "## 廣告的本質就是銷售", "H1在頂(理想)乾淨"),
    ("# 學會學習：關於認知、記憶與技能的整合觀\n\n---\n\n## 一、不是所有領域\n\n內文...",
     "學會學習：關於認知、記憶與技能的整合觀", "## 一、不是所有領域", "H1後殘留---"),
    ("沒有寫檔權限，直接貼在對話裡。\n\n---\n\n# 你寫的不是作文\n\n## 寫作，是把思維固化的過程\n\n內文...",
     "你寫的不是作文", "## 寫作，是把思維固化的過程", "agent前言+---+H1"),
    ("## 沒有頂層H1\n\n直接開始的內文", None, "## 沒有頂層H1", "無近頂H1→保留全文"),
    ("   \n\n# 只有標題\n", "只有標題", "", "只有標題無正文"),
    ("", "未命名草稿", "", "空字串"),
]


def main() -> int:
    fail = 0
    print("=" * 44)
    print("draft _extract_title_and_body smoke（無 LLM）")
    print("=" * 44)
    for raw, exp_title, exp_body_head, note in CASES:
        t, b = _extract_title_and_body(raw)
        ok_t = True if exp_title is None else (t == exp_title)
        ok_b = b.startswith(exp_body_head)
        status = "PASS" if (ok_t and ok_b) else "FAIL"
        if status == "FAIL":
            fail += 1
        print(f"  {status}  {note} — title={t!r} body_head={b[:30]!r}")
    print("-" * 44)
    print("結果：全部通過 ✓" if fail == 0 else f"結果：{fail} 項失敗 ✗")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
