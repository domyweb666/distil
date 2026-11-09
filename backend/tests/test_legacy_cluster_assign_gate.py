"""
連結層重做第 4 步（2026-11-09）：舊草稿路徑關著時，Stage 2 不再替新筆記做舊質心歸群。
monkeypatch 掉 settings 與 threshold，不碰 DB。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_legacy_cluster_assign_gate.py -q`
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.ai import threshold  # noqa: E402
from app.workers.tasks import process_note  # noqa: E402


def _patch(monkeypatch, legacy_on: bool) -> list:
    calls: list = []

    async def fake_assign(db, note):
        calls.append(note)

    monkeypatch.setattr(type(settings), "legacy_draft_auto_trigger", property(lambda self: legacy_on))
    monkeypatch.setattr(threshold, "assign_cluster_and_check_threshold", fake_assign)
    return calls


def test_skips_legacy_cluster_assign_when_legacy_path_off(monkeypatch):
    calls = _patch(monkeypatch, legacy_on=False)
    asyncio.run(process_note._run_cluster_and_threshold(object(), "note"))
    assert calls == []


def test_keeps_legacy_cluster_assign_when_legacy_path_on(monkeypatch):
    calls = _patch(monkeypatch, legacy_on=True)
    asyncio.run(process_note._run_cluster_and_threshold(object(), "note"))
    assert calls == ["note"]
