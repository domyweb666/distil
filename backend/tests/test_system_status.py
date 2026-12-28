"""
Smoke test：系統狀態燈（/api/v1/system）。

不需 DB / 不需真 LLM：_queue_counts 用假資料替換，
只驗證 熔斷開關、reasons 組裝、resume 一鍵解除 的邏輯。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import analysis_circuit


FATAL = Exception("401 authentication failed: invalid x-api-key")


async def _fake_counts():
    return {"pending": 1, "processing": 0, "linking_pending": 0, "ready": 5, "error": 0}


# ── analysis_circuit ────────────────────────────────────────

def test_circuit_opens_after_streak_and_resets():
    analysis_circuit.reset()
    analysis_circuit.record_failure(FATAL)
    assert not analysis_circuit.is_open()   # 第一次還不開
    analysis_circuit.record_failure(FATAL)
    assert analysis_circuit.is_open()       # 連續兩次致命 → 開
    assert analysis_circuit.seconds_remaining() > 0
    analysis_circuit.reset()
    assert not analysis_circuit.is_open()   # 手動解除


def test_non_fatal_errors_never_open_circuit():
    analysis_circuit.reset()
    for _ in range(5):
        analysis_circuit.record_failure(Exception("單筆內容解析失敗"))
    assert not analysis_circuit.is_open()


# ── GET /system/status ──────────────────────────────────────

def test_status_warns_on_processing_paused(monkeypatch):
    from app.api.v1 import system as system_api
    from app.services.ai import embedder

    monkeypatch.setattr(system_api, "_queue_counts", _fake_counts)
    monkeypatch.setattr(
        "app.config.load_config",
        lambda: {"processing_paused": True, "openai_api_key": "sk-test"},
    )
    monkeypatch.setattr("app.config.ai_backend_available", lambda: True)
    analysis_circuit.reset()
    embedder.reset()

    out = asyncio.run(system_api.system_status())
    assert out["level"] == "warn"
    codes = [r["code"] for r in out["reasons"]]
    assert codes == ["processing_paused"]
    assert out["queue"]["pending"] == 1


def test_status_ok_when_nothing_paused(monkeypatch):
    from app.api.v1 import system as system_api
    from app.services.ai import embedder

    monkeypatch.setattr(system_api, "_queue_counts", _fake_counts)
    monkeypatch.setattr("app.config.load_config", lambda: {"openai_api_key": "sk-test"})
    monkeypatch.setattr("app.config.ai_backend_available", lambda: True)
    analysis_circuit.reset()
    embedder.reset()

    out = asyncio.run(system_api.system_status())
    assert out["level"] == "ok"
    assert out["reasons"] == []


def test_status_warns_when_openai_key_missing(monkeypatch):
    """沒有 OpenAI 金鑰＝連結做不了：必須亮警示，否則 linking worker 會對著
    「ready 但沒有 embedding」的筆記無限重撿（連結中卡住 + 通知洗版的真因）。"""
    from app.api.v1 import system as system_api
    from app.services.ai import embedder

    monkeypatch.setattr(system_api, "_queue_counts", _fake_counts)
    monkeypatch.setattr("app.config.load_config", lambda: {"embedding_provider": "openai"})
    monkeypatch.setattr("app.config.ai_backend_available", lambda: True)
    analysis_circuit.reset()
    embedder.reset()

    assert embedder.embedding_service_paused()
    assert not embedder.embedding_paused_by_error()   # 缺金鑰不是「失敗停用」
    out = asyncio.run(system_api.system_status())
    codes = [r["code"] for r in out["reasons"]]
    # 缺金鑰要報 no_embedding_key（引導卡認這個碼），不是可按「恢復」的 embedding_paused
    assert "no_embedding_key" in codes
    assert "embedding_paused" not in codes
    assert next(r for r in out["reasons"] if r["code"] == "no_embedding_key")["recoverable"] is False


# ── POST /system/resume ─────────────────────────────────────

def test_resume_clears_paused_flag_and_circuit(monkeypatch):
    from app.api.v1 import system as system_api
    from app.services.ai import embedder

    saved: dict = {}
    monkeypatch.setattr(system_api, "_queue_counts", _fake_counts)
    monkeypatch.setattr("app.config.load_config", lambda: {"processing_paused": True})
    monkeypatch.setattr("app.config.save_config", saved.update)
    monkeypatch.setattr("app.config.ai_backend_available", lambda: True)
    embedder.reset()

    analysis_circuit.record_failure(FATAL)
    analysis_circuit.record_failure(FATAL)
    assert analysis_circuit.is_open()

    out = asyncio.run(system_api.system_resume())
    assert set(out["cleared"]) == {"processing_paused", "circuit_open"}
    assert saved.get("processing_paused") is False
    assert not analysis_circuit.is_open()
