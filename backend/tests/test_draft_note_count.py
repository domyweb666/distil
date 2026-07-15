"""
Smoke test：草稿 note_count 一律數內文引用的來源筆記（data-note-id）。
回歸 bug：舊寫法只認 draft.cluster_id 的叢集 stats，導致 cluster_id 為 NULL 的
Leiden 草稿與跨領域 insight 永遠顯示 0。不需 DB、不需 LLM。
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import drafts
from app.schemas.draft import DraftListItem


_SOURCE_BLOCK = (
    "正文……\n\n---\n\n## 來源筆記\n\n"
    '<div id="source-ref-1" data-note-id="aaaa-1111" class="source-note-item">'
    "<p>[1]｜A</p></div>\n"
    '<div id="source-ref-2" data-note-id="bbbb-2222" class="source-note-item">'
    "<p>[2]｜B</p></div>\n"
    '<div id="source-ref-3" data-note-id="cccc-3333" class="source-note-item">'
    "<p>[3]｜C</p></div>\n"
)


def _draft(**kw):
    base = dict(
        id="d1", cluster_id=None, cluster_ids=["leiden-13-sub-9"],
        title="標題", content=_SOURCE_BLOCK, draft_type="article",
        status="generated", created_at="2026-07-06", updated_at="2026-07-06",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_count_source_notes_counts_data_note_id():
    assert drafts._count_source_notes(_SOURCE_BLOCK) == 3


def test_count_source_notes_empty():
    assert drafts._count_source_notes(None) == 0
    assert drafts._count_source_notes("") == 0
    assert drafts._count_source_notes("沒有來源區塊的正文") == 0


def test_count_source_notes_ignores_empty_id():
    # 佔位空 id 不計入
    assert drafts._count_source_notes('<div data-note-id="">x</div>') == 0


def test_leiden_draft_note_count_no_longer_zero():
    # cluster_id 為 NULL 的 Leiden 草稿：舊路徑會回 0，新路徑數來源筆記 → 3
    row = drafts._draft_dict_from_row(_draft(), stats={})
    assert row["note_count"] == 3


def test_empty_shell_draft_counts_zero():
    row = drafts._draft_dict_from_row(_draft(content=""), stats={})
    assert row["note_count"] == 0


def test_old_cluster_draft_still_counts_from_content():
    # 舊質心草稿（cluster_id 有值）同樣改以來源筆記為準，語意一致
    d = _draft(cluster_id="uuid-cluster", cluster_ids=None)
    row = drafts._draft_dict_from_row(d, stats={"uuid-cluster": (99, 12.3)})
    assert row["note_count"] == 3          # 數來源，不再是叢集 stats 的 99
    assert row["concept_score"] == 12.3    # concept_score 仍走叢集 stats


def test_draft_list_item_keeps_topic_writer_meta():
    item = DraftListItem(
        id="d1",
        cluster_id=None,
        title="主題文章",
        preview="內容",
        draft_type="article",
        status="generated",
        meta={"origin": "topic_writer"},
        created_at="2026-07-15",
        updated_at="2026-07-15",
    )
    assert item.model_dump()["meta"] == {"origin": "topic_writer"}
