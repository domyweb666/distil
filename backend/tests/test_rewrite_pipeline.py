"""
Smoke test：三站改稿流水線的純邏輯防線（不碰 DB、不打真 LLM）。

守的重點：
  - 前兩站（古典風格、反AI刪字）過保護驗收就回傳、沒過帶問題清單重試一次、
    再沒過回 None（呼叫端據此中止整條流水線、草稿不落變更）
  - 保護驗收沿用 validate_polished_draft：數字/網址/書名/標題層級遺失要擋
  - job 註冊表：同一篇草稿擋並發、擠掉最舊、與潤飾 job 互斥共用的 helper
  - prompt 組裝：反AI站要同時帶原稿（F 區對照）與候選稿，並嵌入反AI守則

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_rewrite_pipeline.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import drafts as drafts_api
from app.services.ai import rewrite_pipeline as rp
from app.services.ai.rewrite_pipeline_prompts import build_classic_prompt, build_deai_trim_prompt


ORIGINAL = "談判前先訂底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"


def _fake_run_once(responses: list[str]):
    """依序回放 responses；超過次數就重複最後一個。附呼叫計數。"""
    calls = {"n": 0}

    async def fake(prompt, **kwargs):
        idx = min(calls["n"], len(responses) - 1)
        calls["n"] += 1
        return responses[idx]

    return fake, calls


@pytest.mark.asyncio
async def test_classic_pass_returns_valid_output(monkeypatch):
    good = "你談判前，先幫自己訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"
    fake, calls = _fake_run_once([good])
    monkeypatch.setattr(rp, "run_once", fake)
    assert await rp.classic_pass(ORIGINAL) == (good, "")
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_classic_pass_retries_on_protection_failure(monkeypatch):
    dropped_number = "你談判前，先幫自己訂一個底價。很多人沒訂底價就上桌，詳見《談判力》。"
    good = "你談判前，先幫自己訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"
    fake, calls = _fake_run_once([dropped_number, good])
    monkeypatch.setattr(rp, "run_once", fake)
    assert await rp.classic_pass(ORIGINAL) == (good, "")
    assert calls["n"] == 2  # 第一次掉了 42%，帶問題清單重試


@pytest.mark.asyncio
async def test_classic_pass_gives_up_after_retry_with_reason(monkeypatch):
    bad = "你談判前，先幫自己訂一個底價。很多人沒訂底價就上桌，詳見《談判力》。"
    fake, calls = _fake_run_once([bad, bad])
    monkeypatch.setattr(rp, "run_once", fake)
    result, why = await rp.classic_pass(ORIGINAL)
    assert result is None
    assert "42%" in why  # 失敗原因要說出掉了哪個保護項目，不能只說「失敗」
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_classic_pass_rejects_over_length(monkeypatch):
    from app.config import settings

    called, _ = _fake_run_once(["不該被呼叫"])
    monkeypatch.setattr(rp, "run_once", called)
    too_long = "字" * (settings.writing_style_max_chars + 1)
    result, why = await rp.classic_pass(too_long)
    assert result is None
    assert "上限" in why


@pytest.mark.asyncio
async def test_deai_pass_validates_against_candidate_not_original(monkeypatch):
    # 第一站的產物（多了一句橋接）；反AI站驗收基準是它，不是最初原稿
    stage1 = "你談判前，先幫自己訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"
    trimmed = "你談判前，先訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"
    fake, _ = _fake_run_once([trimmed])
    monkeypatch.setattr(rp, "run_once", fake)
    assert await rp.deai_trim_pass(ORIGINAL, stage1) == (trimmed, "")


@pytest.mark.asyncio
async def test_deai_pass_empty_candidate_short_circuits(monkeypatch):
    called, calls = _fake_run_once(["不該被呼叫"])
    monkeypatch.setattr(rp, "run_once", called)
    result, why = await rp.deai_trim_pass(ORIGINAL, "")
    assert result is None
    assert why
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_pass_call_failure_then_retry_success(monkeypatch):
    """第一次呼叫直接炸掉（非額度例外）也走重試，不整條放棄。"""
    good = "你談判前，先幫自己訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"
    calls = {"n": 0}

    async def flaky(prompt, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("boom")
        return good

    monkeypatch.setattr(rp, "run_once", flaky)
    assert await rp.classic_pass(ORIGINAL) == (good, "")
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_usage_limit_propagates_not_swallowed(monkeypatch):
    """額度例外要往外拋給 job 層翻成「幾點恢復」，不能吞成籠統失敗。"""
    from app.services.ai.claude_code_client import ClaudeUsageLimitError

    async def raise_limit(prompt, **kwargs):
        raise ClaudeUsageLimitError("Claude 用量已達上限（five_hour），07/26 09:00 重置")

    monkeypatch.setattr(rp, "run_once", raise_limit)
    with pytest.raises(ClaudeUsageLimitError):
        await rp.classic_pass(ORIGINAL)


@pytest.mark.asyncio
async def test_stage_timeout_uses_pipeline_knob(monkeypatch):
    """流水線站要吃 rewrite_stage_timeout_seconds（600s 預設），
    不是同步潤飾的 240s——240s 是 4000 字正文實測跑不完的根因。"""
    from app.config import settings

    seen = {}

    async def capture(prompt, **kwargs):
        seen["timeout"] = kwargs.get("timeout_seconds")
        return "你談判前，先幫自己訂一個底價。研究顯示有 42% 的人沒訂底價就上桌，詳見《談判力》。"

    monkeypatch.setattr(rp, "run_once", capture)
    await rp.classic_pass(ORIGINAL)
    assert seen["timeout"] == settings.rewrite_stage_timeout_seconds
    assert seen["timeout"] >= 600


def test_rewrite_job_registry_blocks_concurrent_same_draft():
    drafts_api._REWRITE_JOBS.clear()
    job_id = drafts_api._create_rewrite_job("draft-a", "我的風格", 3)
    assert drafts_api._rewrite_job_running_for("draft-a")
    assert not drafts_api._rewrite_job_running_for("draft-b")
    drafts_api._REWRITE_JOBS[job_id]["status"] = "done"
    assert not drafts_api._rewrite_job_running_for("draft-a")
    drafts_api._REWRITE_JOBS.clear()


def test_rewrite_job_registry_evicts_oldest():
    drafts_api._REWRITE_JOBS.clear()
    ids = [
        drafts_api._create_rewrite_job(f"draft-{i}", None, 2)
        for i in range(drafts_api._MAX_REWRITE_JOBS + 5)
    ]
    assert len(drafts_api._REWRITE_JOBS) == drafts_api._MAX_REWRITE_JOBS
    assert ids[0] not in drafts_api._REWRITE_JOBS
    assert ids[-1] in drafts_api._REWRITE_JOBS
    drafts_api._REWRITE_JOBS.clear()


def test_rewrite_job_tracks_stage_and_total():
    drafts_api._REWRITE_JOBS.clear()
    job_id = drafts_api._create_rewrite_job("draft-a", None, 2)
    job = drafts_api._REWRITE_JOBS[job_id]
    assert job["stage"] == 1
    assert job["stages_total"] == 2
    assert job["style_name"] is None
    drafts_api._REWRITE_JOBS.clear()


def test_classic_prompt_embeds_draft_and_retry_feedback():
    prompt = build_classic_prompt("草稿正文", retry_issues=["數字或百分比不一致：遺失 42%"])
    assert "草稿正文" in prompt
    assert "42%" in prompt
    # 硬規則要在：不准發明例子、資訊零增減
    assert "資訊零增減" in prompt


def test_deai_prompt_embeds_both_texts_and_rules():
    prompt = build_deai_trim_prompt("最初原稿", "候選稿內容")
    assert "最初原稿" in prompt          # F 區對照基準
    assert "候選稿內容" in prompt
    assert "只減不加" in prompt
    # 反 AI 守則有嵌進去（不管讀到完整版還是內建縮減版，都含對仗陷阱這條）
    assert "對仗" in prompt
