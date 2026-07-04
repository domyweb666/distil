"""
Smoke test：叢集維護自動化（supercluster worker 的自動命名 pass）。

不需 DB / 不需真 LLM：AsyncSessionLocal 與 name_cluster 都用假物件替換，
驗證 選取→逐個命名、熔斷/暫停中斷、空清單 三種路徑。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import analysis_circuit, queue_manager


class _FakeResult:
    def __init__(self, ids):
        self._ids = ids

    def scalars(self):
        return self

    def all(self):
        return self._ids


class _FakeSession:
    def __init__(self, ids):
        self._ids = ids

    async def execute(self, stmt):
        return _FakeResult(self._ids)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def _patch_db(monkeypatch, ids):
    monkeypatch.setattr("app.db.session.AsyncSessionLocal", lambda: _FakeSession(ids))


def _patch_name_cluster(monkeypatch, calls: list):
    async def fake_name_cluster(cluster_id: str) -> None:
        calls.append(cluster_id)

    monkeypatch.setattr("app.workers.tasks.generate_draft.name_cluster", fake_name_cluster)


def test_names_each_candidate(monkeypatch):
    analysis_circuit.reset()
    monkeypatch.setattr("app.config.load_config", lambda: {})  # processing_paused=False
    _patch_db(monkeypatch, ["c1", "c2", "c3"])
    calls: list = []
    _patch_name_cluster(monkeypatch, calls)

    done = asyncio.run(queue_manager.auto_name_unnamed_clusters(limit=20))
    assert done == 3
    assert calls == ["c1", "c2", "c3"]


def test_empty_candidates_is_noop(monkeypatch):
    analysis_circuit.reset()
    monkeypatch.setattr("app.config.load_config", lambda: {})
    _patch_db(monkeypatch, [])
    calls: list = []
    _patch_name_cluster(monkeypatch, calls)

    done = asyncio.run(queue_manager.auto_name_unnamed_clusters(limit=20))
    assert done == 0
    assert calls == []


def test_circuit_open_stops_naming(monkeypatch):
    monkeypatch.setattr("app.config.load_config", lambda: {})
    _patch_db(monkeypatch, ["c1", "c2"])
    calls: list = []
    _patch_name_cluster(monkeypatch, calls)

    fatal = Exception("401 authentication failed")
    analysis_circuit.record_failure(fatal)
    analysis_circuit.record_failure(fatal)
    assert analysis_circuit.is_open()

    done = asyncio.run(queue_manager.auto_name_unnamed_clusters(limit=20))
    assert done == 0
    assert calls == []
    analysis_circuit.reset()


def test_processing_paused_stops_naming(monkeypatch):
    analysis_circuit.reset()
    monkeypatch.setattr("app.config.load_config", lambda: {"processing_paused": True})
    _patch_db(monkeypatch, ["c1", "c2"])
    calls: list = []
    _patch_name_cluster(monkeypatch, calls)

    done = asyncio.run(queue_manager.auto_name_unnamed_clusters(limit=20))
    assert done == 0
    assert calls == []
