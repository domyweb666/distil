"""
Smoke test：embedding 服務的暫停旗標（不需 DB / 不需真 API）。

這支旗標是 linking worker 的煞車。拿不到向量的筆記在 Stage 2 仍會被放行成
ready 且 embedding 留 NULL，而 _pick_one_unlinked 又把「ready 且無 embedding」
當舊版待連結重撿——旗標沒亮就是零間隔熱迴圈（2026-08-16）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import embedder


def test_missing_key_pauses_but_is_not_an_error_pause(monkeypatch):
    monkeypatch.setattr("app.config.load_config", lambda: {"embedding_provider": "openai"})
    embedder.reset()

    assert embedder.embedding_service_paused()
    assert "OpenAI API key" in embedder.embedding_pause_reason()
    # reset() 清不掉缺金鑰（要去設定頁填），所以 /system/resume 不該回報清除成功
    assert not embedder.embedding_paused_by_error()


def test_key_present_means_not_paused(monkeypatch):
    monkeypatch.setattr("app.config.load_config", lambda: {"openai_api_key": "sk-test"})
    embedder.reset()

    assert not embedder.embedding_service_paused()
    assert embedder.embedding_pause_reason() == ""


def test_consecutive_failures_enter_cooldown(monkeypatch):
    monkeypatch.setattr("app.config.load_config", lambda: {"openai_api_key": "sk-test"})
    embedder.reset()

    for _ in range(embedder._FAILURE_THRESHOLD - 1):
        embedder._note_failure("connection reset")
    assert not embedder.embedding_service_paused()   # 偶發失敗不煞車

    embedder._note_failure("connection reset")
    assert embedder.embedding_service_paused()
    assert "冷卻" in embedder.embedding_pause_reason()
    assert not embedder.embedding_paused_by_error()  # 冷卻會自己過期，非永久停用

    embedder.reset()
    assert not embedder.embedding_service_paused()
