"""
run_once 的 SDK 選項組裝（不呼叫 CLI）。

回歸情境（2026-11-08）：CLI 預設開 extended thinking，連結驗證這種小任務一次燒 8,600 個
thinking token、70 秒；run_once 要能把 max_thinking_tokens 傳進 ClaudeAgentOptions，
沒傳時維持 CLI 預設（不塞 0 進去，草稿生成要品質）。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_claude_client_options.py -q`
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import claude_code_client as ccc


def test_agent_options_disable_tools_and_pass_thinking_budget():
    opts = ccc._agent_options("sys", "haiku", 0)
    assert opts.max_thinking_tokens == 0
    assert opts.allowed_tools == []
    assert opts.max_turns == ccc._MAX_TURNS
    assert opts.model == "haiku" and opts.system_prompt == "sys"


def test_agent_options_keep_cli_default_when_not_given():
    default = ccc._agent_options(None, "haiku")
    assert default.max_thinking_tokens is None  # 沒傳就不碰，草稿生成維持 CLI 預設
    budget = ccc._agent_options(None, "haiku", 2048)
    assert budget.max_thinking_tokens == 2048
