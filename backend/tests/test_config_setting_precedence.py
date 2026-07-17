"""
Smoke test：get_setting 的優先序 — config.json（設定頁）> 環境變數 > default。

背景：舊行為是環境變數優先，系統殘留的舊 OPENAI_API_KEY 會無聲蓋掉使用者
在設定頁貼的新 key，筆記全卡 embedding 又查不出原因（2026-07 踩過）。
執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_config_setting_precedence.py -q`
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config


def test_config_value_beats_env(monkeypatch):
    monkeypatch.setattr(config, "load_config", lambda: {"openai_api_key": "cfg-key"})
    monkeypatch.setenv("OPENAI_API_KEY", "stale-env-key")

    assert config.get_setting("openai_api_key") == "cfg-key"


def test_env_used_when_config_empty(monkeypatch):
    # 新裝機 / dev：config 沒填（或填了空字串）→ 環境變數當 fallback
    monkeypatch.setattr(config, "load_config", lambda: {"openai_api_key": ""})
    monkeypatch.setenv("OPENAI_API_KEY", "env-key")

    assert config.get_setting("openai_api_key") == "env-key"


def test_default_when_neither(monkeypatch):
    monkeypatch.setattr(config, "load_config", lambda: {})
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert config.get_setting("openai_api_key", "fallback") == "fallback"


def test_non_string_config_values_pass_through(monkeypatch):
    # config.json 手改成 bool/int 時原樣回傳（呼叫端自己 str()/int()），不當成空值
    monkeypatch.setattr(config, "load_config", lambda: {"draft_auto_length": False})

    assert config.get_setting("draft_auto_length") is False
