"""
Smoke test：模型預設值「自動跟最新版」機制 + 設定頁偵測端點。

不需 DB / 不需真 LLM：monkeypatch 掉 config.get_setting 與 custom_api_client，
只驗證三件事：
  1. claude_code 模式預設給別名（CLI 自行解析成最新版）、api 模式給完整 ID（別名會 404）
  2. codex 三檔預設留空＝argv 不帶 -m，讓 codex CLI 自選
  3. detect-models 端點各模式的分支與建議值挑選
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.config as config
from app.api.v1 import settings as settings_api
from app.services.ai import codex_cli_client as codex
from app.services.ai import custom_api_client


def _stub_settings(monkeypatch, **stored):
    """讓 get_setting 只認得 stored 裡的 key，其餘一律回呼叫端給的 default。"""
    monkeypatch.setattr(config, "get_setting", lambda key, default="": stored.get(key, default))


class _FakeSettings:
    def __init__(self, ai_mode):
        self.ai_mode = ai_mode


# ── 預設模型依 ai_mode 分流 ─────────────────────────────────

def test_claude_code_mode_defaults_to_aliases(monkeypatch):
    """CLI 模式全部給別名：出 Opus 5 / Sonnet 6 由 CLI 自動對應，不用改 config。"""
    _stub_settings(monkeypatch, ai_mode="claude_code")
    s = config.settings
    assert s.analyzer_model == "haiku"
    assert s.connector_model == "haiku"
    assert s.chat_model == "haiku"
    assert s.draft_small_cluster_model == "haiku"
    assert s.draft_model == "sonnet"
    assert s.writing_style_model == "sonnet"
    assert s.transform_model == "sonnet"
    assert s.coverage_audit_model == "sonnet"


def test_api_mode_defaults_to_full_ids(monkeypatch):
    """Messages API 不吃別名（送 "sonnet" 會 404），api 模式必須拿到完整 ID。"""
    _stub_settings(monkeypatch, ai_mode="api")
    s = config.settings
    assert s.analyzer_model == "claude-haiku-4-5-20251001"
    assert s.connector_model == "claude-haiku-4-5-20251001"
    assert s.draft_model == "claude-sonnet-4-6"
    assert s.transform_model == "claude-sonnet-5"


def test_user_setting_wins_over_default(monkeypatch):
    """設定頁填過的值一律優先，別名只是「沒填時」的預設。"""
    _stub_settings(monkeypatch, ai_mode="claude_code", draft_model="claude-opus-4-6")
    assert config.settings.draft_model == "claude-opus-4-6"


def test_legacy_model_marker_still_rewritten(monkeypatch):
    """危險區 #3：舊 config.json 的下架 ID 仍要被改寫（CLI 模式改寫成別名）。"""
    _stub_settings(monkeypatch, ai_mode="claude_code", analyzer_model="claude-3-5-haiku-20241022")
    assert config.settings.analyzer_model == "haiku"

    _stub_settings(monkeypatch, ai_mode="api", analyzer_model="claude-3-5-haiku-20241022")
    assert config.settings.analyzer_model == "claude-haiku-4-5-20251001"


# ── codex：預設留空＝交給 CLI 自選 ──────────────────────────

def test_codex_defaults_empty(monkeypatch):
    _stub_settings(monkeypatch, ai_mode="codex_cli")
    assert config.settings.codex_model_for_tier("low") == ""
    assert config.settings.codex_model_for_tier("mid") == ""
    assert config.settings.codex_model_for_tier("high") == ""


@pytest.mark.asyncio
async def test_argv_omits_model_flag_when_unset(monkeypatch):
    """沒指定模型時不能硬塞 -m，否則等於釘死在某個舊型號。"""
    _stub_settings(monkeypatch, ai_mode="codex_cli")
    monkeypatch.setattr(codex, "resolve_command", lambda: ["codex"])
    args, _workdir = await codex._argv("low", None)
    assert "-m" not in args


@pytest.mark.asyncio
async def test_argv_keeps_model_flag_when_user_pins_one(monkeypatch):
    _stub_settings(monkeypatch, ai_mode="codex_cli", codex_model_low="gpt-test")
    monkeypatch.setattr(codex, "resolve_command", lambda: ["codex"])
    args, _workdir = await codex._argv("low", None)
    assert args[args.index("-m") + 1] == "gpt-test"


# ── 建議值挑選 ─────────────────────────────────────────────

def test_suggest_tiers_picks_newest_per_family():
    """清單是新→舊，第一個命中的就是該系列最新版。"""
    models = [
        "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5",
        "claude-sonnet-4-6", "claude-haiku-4-5", "gpt-4o",
    ]
    assert custom_api_client.suggest_tiers(models) == {
        "low": "claude-haiku-4-5",
        "mid": "claude-sonnet-5",
        "high": "claude-opus-5",
    }


def test_suggest_tiers_empty_for_non_claude_endpoint():
    """DeepSeek 之類的端點沒有對應家族，寧可空著讓使用者自己選，不亂猜。"""
    assert custom_api_client.suggest_tiers(["deepseek-chat", "deepseek-reasoner"]) == {}


# ── detect-models 端點 ─────────────────────────────────────

def test_detect_models_claude_code_returns_aliases(monkeypatch):
    monkeypatch.setattr("app.config.settings", _FakeSettings("claude_code"))
    out = asyncio.run(settings_api.detect_models())
    assert out.ok is True and out.mode == "claude_code"
    assert out.suggestion == {"low": "haiku", "mid": "sonnet", "high": "opus"}


def test_detect_models_codex_has_no_listing(monkeypatch):
    monkeypatch.setattr("app.config.settings", _FakeSettings("codex_cli"))
    out = asyncio.run(settings_api.detect_models())
    assert out.ok is True and out.models == []
    assert "codex" in out.hint


def test_detect_models_api_queries_endpoint(monkeypatch):
    monkeypatch.setattr("app.config.settings", _FakeSettings("api"))

    async def fake_list():
        return ["claude-opus-5", "claude-haiku-4-5"]

    monkeypatch.setattr(custom_api_client, "list_models", fake_list)
    out = asyncio.run(settings_api.detect_models())
    assert out.ok is True
    assert out.models == ["claude-opus-5", "claude-haiku-4-5"]
    assert out.suggestion == {"low": "claude-haiku-4-5", "high": "claude-opus-5"}


def test_detect_models_api_surfaces_error(monkeypatch):
    monkeypatch.setattr("app.config.settings", _FakeSettings("api"))

    async def boom():
        raise RuntimeError("API Key 無效")

    monkeypatch.setattr(custom_api_client, "list_models", boom)
    out = asyncio.run(settings_api.detect_models())
    assert out.ok is False and "API Key 無效" in out.error


def test_detect_models_api_empty_list_is_not_ok(monkeypatch):
    monkeypatch.setattr("app.config.settings", _FakeSettings("api"))

    async def empty():
        return []

    monkeypatch.setattr(custom_api_client, "list_models", empty)
    out = asyncio.run(settings_api.detect_models())
    assert out.ok is False and "空清單" in out.error
