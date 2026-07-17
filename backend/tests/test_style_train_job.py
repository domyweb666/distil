"""
Smoke test：風格訓練背景 job 的純邏輯防線。

回歸情境（2026-07-17）：訓練原本是同步 API、後端 100s 就放棄，但 2 萬字樣本的
萃取實測要跑約 150s → 額度滿了也永遠 502「風格萃取失敗」。改成背景 job 後：
  - train endpoint 入列即回，job 註冊表擋同一風格的並發訓練
  - extract_style_profile 讓 ClaudeUsageLimitError 往外拋（job 翻成含重置時間的人話），
    其他例外仍收斂成 None
  - queue_manager 的「讓路」訊息在警戒解除時立刻清掉，不等整輪生成跑完

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_style_train_job.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import writing_styles as ws
from app.services.ai.claude_code_client import ClaudeUsageLimitError


def test_train_job_registry_blocks_concurrent_same_style():
    ws._TRAIN_JOBS.clear()
    job_id = ws._create_train_job("style-a")
    assert ws._train_job_running_for("style-a")
    assert not ws._train_job_running_for("style-b")
    # 跑完（不論成敗）就放行
    ws._TRAIN_JOBS[job_id]["status"] = "done"
    assert not ws._train_job_running_for("style-a")
    ws._TRAIN_JOBS.clear()


def test_train_job_registry_evicts_oldest():
    ws._TRAIN_JOBS.clear()
    ids = [ws._create_train_job(f"style-{i}") for i in range(ws._MAX_TRAIN_JOBS + 5)]
    assert len(ws._TRAIN_JOBS) == ws._MAX_TRAIN_JOBS
    assert ids[0] not in ws._TRAIN_JOBS      # 最舊的被擠掉
    assert ids[-1] in ws._TRAIN_JOBS
    ws._TRAIN_JOBS.clear()


def test_usage_limit_message_keeps_reset_time():
    # run_once 拋出的訊息已含重置時間，必須原樣透傳給使用者
    exc = ClaudeUsageLimitError("Claude 用量已達上限（five_hour），07/17 14:00 重置")
    assert "14:00" in ws._usage_limit_message(exc)
    # 空訊息要有可讀的兜底
    assert "訓練" in ws._usage_limit_message(ClaudeUsageLimitError(""))


@pytest.mark.asyncio
async def test_extract_style_profile_propagates_usage_limit(monkeypatch):
    """額度例外不可吞成 None：job 層要靠它顯示「幾點恢復」。"""
    from app.services.ai import writing_style_service as svc

    async def raise_usage(*args, **kwargs):
        raise ClaudeUsageLimitError("Claude 用量已達上限（five_hour）")

    monkeypatch.setattr(svc, "run_once", raise_usage)
    with pytest.raises(ClaudeUsageLimitError):
        await svc.extract_style_profile("樣" * 200)


@pytest.mark.asyncio
async def test_extract_style_profile_swallows_other_errors(monkeypatch):
    """非額度例外維持舊契約：回 None，由呼叫端決定怎麼報。"""
    from app.services.ai import writing_style_service as svc

    async def raise_timeout(*args, **kwargs):
        raise TimeoutError("[run_once] Claude 呼叫超過 240s 未完成，放棄本次")

    monkeypatch.setattr(svc, "run_once", raise_timeout)
    assert await svc.extract_style_profile("樣" * 200) is None


def test_clear_stale_yield_notice_only_clears_yield_message():
    from app.workers import queue_manager as qm

    # 讓路訊息 → 清掉
    status = {"last_error": qm._USAGE_YIELD_MESSAGE}
    qm._clear_stale_yield_notice(status)
    assert status["last_error"] is None
    # 真正的錯誤 → 保留（使用者要看得到上輪為什麼失敗）
    status = {"last_error": "生成逾時"}
    qm._clear_stale_yield_notice(status)
    assert status["last_error"] == "生成逾時"
