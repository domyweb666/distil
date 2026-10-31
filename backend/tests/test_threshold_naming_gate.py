"""
Smoke test：新筆記分進舊叢集時，自動命名要看 auto_cluster_maintenance 開關。

以前 threshold.py 不看開關，叢集滿 3 則就 spawn name_cluster（呼叫 LLM）。
不需 DB / 不需真 LLM：session、叢集查找、name_cluster、領域指派都換成假的。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import threshold


class _Cluster:
    def __init__(self):
        self.id = "cluster-0001"
        self.name = None
        self.centroid = None
        self.concept_score = 0.0
        self.status = "growing"
        self.last_updated = ""
        self.supercluster_id = "sc-1"  # 已指派，避免觸發領域指派


class _Note:
    id = "note-0001"
    embedding = [0.1, 0.2]
    concept_count = 1
    abstract_weight = 1.0


class _Scalar:
    def scalar_one(self):
        return 5  # 叢集裡有 5 則筆記，超過命名門檻 3


class _FakeDB:
    async def flush(self):
        pass

    async def execute(self, stmt):
        return _Scalar()


def _run(monkeypatch, maintenance_on: bool) -> list:
    cluster = _Cluster()

    async def fake_find_or_create(db, note):
        return cluster

    calls: list = []

    async def fake_name_cluster(cluster_id: str) -> None:
        calls.append(cluster_id)

    monkeypatch.setattr(threshold, "_find_or_create_cluster", fake_find_or_create)
    monkeypatch.setattr("app.workers.tasks.generate_draft.name_cluster", fake_name_cluster)
    monkeypatch.setattr("app.config.load_config", lambda: {"auto_cluster_maintenance": maintenance_on})

    async def go():
        await threshold.assign_cluster_and_check_threshold(_FakeDB(), _Note())
        await asyncio.sleep(0)  # 讓 create_task 排進去的命名有機會跑

    asyncio.run(go())
    return calls


def test_naming_skipped_when_maintenance_off(monkeypatch):
    assert _run(monkeypatch, maintenance_on=False) == []


def test_naming_runs_when_maintenance_on(monkeypatch):
    assert _run(monkeypatch, maintenance_on=True) == ["cluster-0001"]
