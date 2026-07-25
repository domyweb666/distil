"""
Smoke test：草稿生成的「對話式回覆防線」。

回歸情境：LLM 不寫文章，而是對使用者說話（要求補資料、道歉、能力聲明），
例：「我注意到您提供的筆記中有多個 Google Docs 連結。為了寫出…我需要看到…」。
過去這種輸出照樣落庫，以正常草稿的樣子混進草稿列表（2026-07 實錄）。

修正後：開頭是對話語氣且沒有 H1 標題 → generator 回 None，不落庫。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_draft_refusal_guard.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import draft_generator as dg


REFUSAL_SAMPLE = (
    "我注意到您提供的筆記中有多個 Google Docs 連結。"
    "為了寫出內容充實的文章（3000-3600 字），我需要看到實際的問卷內容。"
)


def test_refusal_openers_detected():
    assert dg._looks_like_refusal(REFUSAL_SAMPLE)
    assert dg._looks_like_refusal("很抱歉，我無法在沒有筆記內容的情況下寫作。")
    assert dg._looks_like_refusal("  請提供完整的筆記內容，我才能開始。")


def test_normal_article_not_flagged():
    # 有 H1 的正常文章不會被誤判——即使正文提到「我需要」等字眼
    assert not dg._looks_like_refusal("# 稀缺性\n\n我需要先說一個前提：稀缺分真假。")
    # 一般敘述開頭也不會誤判
    assert not dg._looks_like_refusal("稀缺性是銷售心理的槓桿之一。")


@pytest.mark.asyncio
async def test_generate_draft_refusal_returns_none(monkeypatch):
    async def fake_refusal(prompt, **kw):
        return REFUSAL_SAMPLE

    monkeypatch.setattr(dg, "run_once", fake_refusal)
    out = await dg.generate_draft([{"title": "n1", "raw_content": "一些內容"}])
    assert out is None  # 對話式回覆不落庫
