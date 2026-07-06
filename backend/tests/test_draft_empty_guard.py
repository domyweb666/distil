"""
Smoke test：草稿生成的「空殼防線」。

回歸情境：run_once 沒拋例外但回空字串（逾時 / circuit breaker / CLI 空回應）時，
_extract_title_and_body("") 會給出「未命名草稿」+ 空正文。過去 generator 照樣回真值
dict，落庫端 `if not generated` 擋不到，就產生一堆空殼「未命名草稿」。

修正後：generator 偵測到空輸出直接回 None，落庫端不建立草稿。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_draft_empty_guard.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import draft_generator as dg


def test_extract_title_body_empty_is_shell():
    # 記錄空殼來源：空 / 純空白輸出 → 「未命名草稿」+ 空正文
    assert dg._extract_title_and_body("") == ("未命名草稿", "")
    assert dg._extract_title_and_body("   \n  ") == ("未命名草稿", "")


@pytest.mark.asyncio
async def test_generate_draft_empty_output_returns_none(monkeypatch):
    async def fake_empty(prompt, **kw):
        return "   "  # 沒拋例外但回空白

    monkeypatch.setattr(dg, "run_once", fake_empty)
    out = await dg.generate_draft([{"title": "n1", "raw_content": "一些內容"}])
    assert out is None  # 不再回空殼 dict


@pytest.mark.asyncio
async def test_generate_draft_valid_output(monkeypatch):
    async def fake_ok(prompt, **kw):
        return "# 標題\n\n這是正文內容。"

    monkeypatch.setattr(dg, "run_once", fake_ok)
    out = await dg.generate_draft([{"title": "n1", "raw_content": "一些內容"}])
    assert out is not None
    assert out["title"] == "標題"
    assert "正文內容" in out["content"]
