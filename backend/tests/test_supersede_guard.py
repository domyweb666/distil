"""
Smoke test：舊機生稿讓位歸檔判準（純函式，不需 DB / 不需 LLM）。

_should_supersede 決定「新稿是否幾乎整篇蓋住舊稿的素材」→ 要不要把舊稿歸檔。
歸檔是破壞性動作（歸檔後不進草稿清單），2026-07-11 抽成純函式釘住邊界。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.tasks.leiden_draft import _should_supersede, SUPERSEDE_RATIO


def test_full_overlap_supersedes():
    old = {"covers_note_ids": ["a", "b", "c", "d"]}
    assert _should_supersede(old, {"a", "b", "c", "d", "e"})


def test_ratio_boundary():
    # 10 篇舊素材，剛好蓋 9 篇 = 0.9 → 命中（>=）
    old = {"covers_note_ids": [str(i) for i in range(10)]}
    assert _should_supersede(old, {str(i) for i in range(9)})
    # 只蓋 8 篇 = 0.8 → 不命中
    assert not _should_supersede(old, {str(i) for i in range(8)})
    assert SUPERSEDE_RATIO == 0.9


def test_covers_takes_priority_over_note_ids():
    # covers_note_ids 存在時優先採用（note_ids 只是抽樣子集，不能拿來判整篇覆蓋）
    old = {"covers_note_ids": ["a", "b", "c", "d"], "note_ids": ["a"]}
    assert not _should_supersede(old, {"a"})  # 只蓋 1/4，不該歸檔


def test_empty_meta_never_supersedes():
    assert not _should_supersede({}, {"a", "b"})
    assert not _should_supersede({"covers_note_ids": []}, {"a", "b"})
    assert not _should_supersede(None, {"a"})  # type: ignore[arg-type]
