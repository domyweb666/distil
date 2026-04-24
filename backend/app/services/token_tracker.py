"""In-memory token / API-call tracker.

Accumulates token usage per task type since the server started.
Workers call ``token_tracker.record(task_type, stats_dict)`` after each AI job.
The settings endpoint reads the aggregated counters.
"""
import threading
from datetime import datetime
from typing import Literal

TaskType = Literal["analysis", "connector", "draft"]

_TYPES: list[TaskType] = ["analysis", "connector", "draft"]


class _Counter:
    __slots__ = ("api_in", "api_out", "proxy", "calls")

    def __init__(self) -> None:
        self.api_in: int = 0
        self.api_out: int = 0
        self.proxy: int = 0
        self.calls: int = 0

    def add(self, stats: dict) -> None:
        self.api_in += int(stats.get("api_in", 0))
        self.api_out += int(stats.get("api_out", 0))
        self.proxy += int(stats.get("proxy", 0))
        self.calls += 1

    def to_dict(self) -> dict:
        return {
            "api_in": self.api_in,
            "api_out": self.api_out,
            "api_total": self.api_in + self.api_out,
            "proxy_chars": self.proxy,
            "calls": self.calls,
        }


class TokenTracker:
    """Thread-safe, in-memory accumulator for token usage per task type."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, _Counter] = {t: _Counter() for t in _TYPES}
        self._started_at: str = datetime.utcnow().isoformat()

    def record(self, task_type: TaskType, stats: dict) -> None:
        with self._lock:
            bucket = self._counters.get(task_type)
            if bucket is None:
                # Unknown task type — create on the fly
                self._counters[task_type] = _Counter()
                bucket = self._counters[task_type]
            bucket.add(stats)

    def snapshot(self) -> dict:
        with self._lock:
            totals = _Counter()
            by_type: dict[str, dict] = {}
            for t, c in self._counters.items():
                by_type[t] = c.to_dict()
                totals.api_in += c.api_in
                totals.api_out += c.api_out
                totals.proxy += c.proxy
                totals.calls += c.calls
            return {
                "started_at": self._started_at,
                "totals": totals.to_dict(),
                "by_type": by_type,
            }


# Singleton
token_tracker = TokenTracker()
