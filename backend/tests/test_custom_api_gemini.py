"""Gemini 走自訂 API 模式的純邏輯測試：base URL 自動補路徑 + 檔位建議。

不打真端點、不需 DB。對應 2026-08-02 修正：使用者填 Google Gemini 金鑰
只填主機名時 404、偵測模型撈到 embedding/tts 等非對話模型。
"""
from app.services.ai.custom_api_client import _normalize_base_url, suggest_tiers

GEMINI_HOST = "https://generativelanguage.googleapis.com"


# ── _normalize_base_url ──────────────────────────────────────

def test_gemini_host_only_gets_full_path():
    assert _normalize_base_url("openai", GEMINI_HOST) == GEMINI_HOST + "/v1beta/openai"


def test_gemini_trailing_slash_stripped():
    assert _normalize_base_url("openai", GEMINI_HOST + "/") == GEMINI_HOST + "/v1beta/openai"


def test_gemini_v1beta_gets_openai_suffix():
    assert _normalize_base_url("openai", GEMINI_HOST + "/v1beta") == GEMINI_HOST + "/v1beta/openai"


def test_gemini_full_path_untouched():
    full = GEMINI_HOST + "/v1beta/openai"
    assert _normalize_base_url("openai", full) == full
    # 使用者照官方文件多帶尾斜線也一樣
    assert _normalize_base_url("openai", full + "/") == full


def test_non_gemini_endpoints_pass_through():
    assert _normalize_base_url("openai", "https://api.deepseek.com") == "https://api.deepseek.com"
    assert _normalize_base_url("openai", "") == ""
    # anthropic 協定不碰（Gemini 沒有 anthropic 相容層）
    assert _normalize_base_url("anthropic", GEMINI_HOST) == GEMINI_HOST


# ── suggest_tiers ────────────────────────────────────────────

def test_claude_family_wins_when_present():
    out = suggest_tiers(["claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5"])
    assert out == {"low": "claude-haiku-4-5", "mid": "claude-sonnet-5", "high": "claude-opus-5"}


def test_gemini_family_suggested():
    models = [
        "models/gemini-2.5-pro",
        "models/gemini-2.5-flash",
        "models/gemini-2.5-flash-lite",
        "models/gemini-embedding-001",
        "models/gemini-2.5-flash-preview-tts",
        "models/gemini-2.5-flash-image",
    ]
    out = suggest_tiers(models)
    assert out["low"] == "models/gemini-2.5-flash-lite"
    assert out["mid"] == "models/gemini-2.5-flash"  # 不吃 lite / tts / image
    assert out["high"] == "models/gemini-2.5-pro"


def test_unknown_endpoint_returns_empty():
    assert suggest_tiers(["deepseek-chat", "deepseek-reasoner"]) == {}
