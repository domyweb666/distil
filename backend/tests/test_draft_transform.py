"""
Smoke test：草稿快速改寫端點 /api/v1/drafts/transform（快速動作用）。
用假 run_once 注入，不需真 LLM、不需 DB。
"""
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import drafts
from app.services.ai import claude_code_client as ccc


@pytest.mark.asyncio
async def test_transform_rewrite(monkeypatch):
    captured = {}

    async def fake_run_once(prompt, system=None, model=None, **kw):
        captured["prompt"] = prompt
        captured["system"] = system
        return "  改寫後的文字  "

    monkeypatch.setattr(ccc, "run_once", fake_run_once)
    out = await drafts.transform_text(drafts.TransformIn(text="原文", action="rewrite"))
    assert out == {"result": "改寫後的文字"}  # 前後空白已 strip
    assert "原文" in captured["prompt"]        # 選取文字有進 prompt
    assert "編輯助手" in captured["system"]     # 帶編輯 system prompt


@pytest.mark.asyncio
async def test_transform_empty_text():
    with pytest.raises(HTTPException) as e:
        await drafts.transform_text(drafts.TransformIn(text="   ", action="rewrite"))
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_transform_unknown_action():
    with pytest.raises(HTTPException) as e:
        await drafts.transform_text(drafts.TransformIn(text="原文", action="nope"))
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_transform_empty_result(monkeypatch):
    async def fake_run_once(prompt, system=None, model=None, **kw):
        return "   "

    monkeypatch.setattr(ccc, "run_once", fake_run_once)
    with pytest.raises(HTTPException) as e:
        await drafts.transform_text(drafts.TransformIn(text="原文", action="rewrite"))
    assert e.value.status_code == 502
