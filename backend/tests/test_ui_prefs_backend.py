"""
Smoke test：殼層 10 項裡「固定埠」那組搬到後端的兩樣東西——
色調（settings 的 ui_theme）與問問對話（chat conversations）。

不需 DB / 不需真 LLM：settings 用假 config dict；對話只測純邏輯（訊息清洗、id 檢查）。
執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_ui_prefs_backend.py -q`
"""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import chat as chat_api
from app.api.v1 import settings as settings_api


# ── ui_theme ────────────────────────────────────────────────

def _fake_config(monkeypatch, initial: dict):
    store = dict(initial)
    monkeypatch.setattr(settings_api, "load_config", lambda: dict(store))
    monkeypatch.setattr(settings_api, "save_config", lambda data: store.update(data))
    return store


def test_ui_theme_defaults_to_system(monkeypatch):
    _fake_config(monkeypatch, {})
    out = asyncio.run(settings_api.get_settings())
    assert out.ui_theme == "system"


def test_ui_theme_garbage_in_config_falls_back(monkeypatch):
    _fake_config(monkeypatch, {"ui_theme": "neon"})
    out = asyncio.run(settings_api.get_settings())
    assert out.ui_theme == "system"


def test_ui_theme_roundtrip_without_touching_ai_mode(monkeypatch):
    # 色調是單欄小更新：只送 ui_theme，ai_mode 必須維持使用者原本的 codex_cli
    store = _fake_config(monkeypatch, {"ai_mode": "codex_cli", "openai_api_key": "sk-x"})
    out = asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(ui_theme="dark")))
    assert out.ui_theme == "dark"
    assert store["ui_theme"] == "dark"
    assert store["ai_mode"] == "codex_cli"


def test_ui_theme_rejects_unknown(monkeypatch):
    _fake_config(monkeypatch, {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(ui_theme="sepia")))
    assert exc.value.status_code == 400


# ── coach_seen（看過的引導）────────────────────────────────

def test_coach_seen_defaults_empty_and_drops_garbage(monkeypatch):
    _fake_config(monkeypatch, {})
    assert asyncio.run(settings_api.get_settings()).coach_seen == []
    _fake_config(monkeypatch, {"coach_seen": ["tour.v1", 3, "有空格 的", "tour.v1"]})
    assert asyncio.run(settings_api.get_settings()).coach_seen == ["tour.v1"]
    _fake_config(monkeypatch, {"coach_seen": "tour.v1"})
    assert asyncio.run(settings_api.get_settings()).coach_seen == []


def test_coach_seen_roundtrip_and_reset_without_touching_others(monkeypatch):
    store = _fake_config(monkeypatch, {"ai_mode": "codex_cli", "ui_theme": "dark"})
    out = asyncio.run(settings_api.update_settings(
        settings_api.SettingsPayload(coach_seen=["tour.v1", "hint.polish", "tour.v1"])))
    assert out.coach_seen == ["tour.v1", "hint.polish"]
    assert store["ai_mode"] == "codex_cli" and store["ui_theme"] == "dark"
    # 沒送就不動
    out = asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(ui_theme="light")))
    assert out.coach_seen == ["tour.v1", "hint.polish"]
    # 送空清單＝重看教學
    out = asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(coach_seen=[])))
    assert out.coach_seen == []


def test_coach_seen_rejects_bad_ids(monkeypatch):
    _fake_config(monkeypatch, {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(coach_seen=["<script>"])))
    assert exc.value.status_code == 400


# ── chat conversations（純邏輯）────────────────────────────

def test_clean_messages_drops_streaming_and_junk():
    raw = [
        {"role": "user", "content": "嗨"},
        {"role": "assistant", "content": "你好", "streaming": True, "referencedNotes": [{"id": "n1", "title": "t"}, {"title": "no-id"}]},
        {"role": "system", "content": "不該出現"},
        {"role": "assistant", "content": 123},
        "garbage",
        {"role": "assistant", "content": "壞了", "error": True},
    ]
    out = chat_api.clean_messages(raw)
    assert out == [
        {"role": "user", "content": "嗨"},
        {"role": "assistant", "content": "你好", "referencedNotes": [{"id": "n1", "title": "t"}]},
        {"role": "assistant", "content": "壞了", "error": True},
    ]


def test_clean_messages_keeps_tail_when_too_long():
    raw = [{"role": "user", "content": str(i)} for i in range(chat_api.MESSAGES_PER_CONVERSATION_LIMIT + 5)]
    out = chat_api.clean_messages(raw)
    assert len(out) == chat_api.MESSAGES_PER_CONVERSATION_LIMIT
    assert out[-1]["content"] == str(chat_api.MESSAGES_PER_CONVERSATION_LIMIT + 4)


def test_conversation_id_must_look_like_uuid():
    assert chat_api._check_conv_id("3f2a9c1e-5b7d-4e8f-9a0b-1c2d3e4f5a6b")
    for bad in ("", "../etc", "x" * 40, "id with space"):
        with pytest.raises(HTTPException):
            chat_api._check_conv_id(bad)
