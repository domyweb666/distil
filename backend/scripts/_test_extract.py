"""TEMP（可刪）：_extract_title_and_body 無 LLM 單元測試，對準 Leiden 三個真實 case。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.draft_generator import _extract_title_and_body  # noqa: E402

cases = [
    ("# 廣告的真實：從銷售本質到打動人心的所有法則\n\n## 廣告的本質就是銷售\n\n內文...",
     "廣告的真實：從銷售本質到打動人心的所有法則", "## 廣告的本質就是銷售", "H1在頂(2,0)乾淨"),
    ("# 學會學習：關於認知、記憶與技能的整合觀\n\n---\n\n## 一、不是所有領域\n\n內文...",
     "學會學習：關於認知、記憶與技能的整合觀", "## 一、不是所有領域", "H1後殘留---(0,1)"),
    ("沒有寫檔權限，直接貼在對話裡。\n\n---\n\n# 你寫的不是作文\n\n## 寫作，是把思維固化的過程\n\n內文...",
     "你寫的不是作文", "## 寫作，是把思維固化的過程", "agent前言+---+H1(3,5)"),
    ("## 沒有頂層H1\n\n直接開始的內文", None, "## 沒有頂層H1", "無近頂H1→保留全文"),
    ("   \n\n# 只有標題\n", "只有標題", "", "只有標題無正文"),
    ("", "未命名草稿", "", "空字串"),
]

fail = 0
for raw, et, ebs, note in cases:
    t, b = _extract_title_and_body(raw)
    ok_t = True if et is None else (t == et)
    ok_b = b.startswith(ebs)
    status = "PASS" if (ok_t and ok_b) else "FAIL"
    if status == "FAIL":
        fail += 1
    print(f"[{status}] {note}\n   title={t!r}\n   body_head={b[:44]!r}")
print("=" * 44)
print("ALL PASS ✓" if fail == 0 else f"{fail} FAILED ✗")
sys.exit(1 if fail else 0)
