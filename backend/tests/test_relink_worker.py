"""
relink worker 失敗分類的 smoke test（不需 DB、不需 LLM）。

回歸情境（2026-11-08）：第一版把所有失敗都算在該篇頭上，shell 沒 token 時連續三次 401
就把筆記蓋成「已重驗」。現在只有「LLM 回覆解析不了」才算該篇；額度走冷卻；其他走熔斷。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_relink_worker.py -q`
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.claude_code_client import ClaudeUsageLimitError
from app.workers import analysis_circuit
from app.workers.queue_manager import classify_relink_failure


def test_usage_limit_is_cooldown_not_per_note():
    assert classify_relink_failure(ClaudeUsageLimitError("Claude 用量已達上限（five_hour）")) == "usage"
    assert classify_relink_failure(RuntimeError("You're out of extra usage · resets Jul 11, 2pm")) == "usage"


def test_garbage_reply_counts_against_the_note():
    assert classify_relink_failure(RuntimeError("連結驗證回傳不是 JSON 陣列（note=abc12345）：'抱歉'")) == "garbage"


def test_auth_and_transport_failures_are_global():
    auth = RuntimeError('Claude Code SDK returned error: Failed to authenticate. API Error: 401 {"type":"authentication_error"}')
    assert classify_relink_failure(auth) == "other"
    assert classify_relink_failure(RuntimeError("Failed to start Claude Code: ")) == "other"
    assert classify_relink_failure(TimeoutError("[run_once] Claude 呼叫超過 1800s 未完成")) == "other"
    # 401 餵進分析線的熔斷器會被認成致命錯誤（連續兩次就開）
    assert analysis_circuit.is_fatal_api_error(auth)
