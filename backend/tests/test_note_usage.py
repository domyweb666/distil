"""筆記詳情「長在哪、用在哪些文章」：SQL 結果轉回傳格式（純函式，不碰 DB）。"""
from app.api.v1.notes import build_note_usage


def test_not_in_map_and_unused():
    assert build_note_usage(None, []) == {"domain": None, "subtopic": None, "drafts": []}


def test_place_with_names():
    out = build_note_usage((3, 7, "寫作", "開頭怎麼寫"), [])
    assert out["domain"] == {"idx": 3, "name": "寫作"}
    assert out["subtopic"] == {"idx": 7, "name": "開頭怎麼寫"}


def test_blank_names_fall_back_to_numbers():
    out = build_note_usage((2, 5, None, "  "), [])
    assert out["domain"]["name"] == "領域 2"
    assert out["subtopic"]["name"] == "子題 5"


def test_drafts_keep_order_dedupe_and_fill_title():
    rows = [
        ("a", "第一篇", "article", "2026-12-01T00:00:00"),
        ("b", None, "insight", "2026-11-01T00:00:00"),
        ("a", "第一篇", "article", "2026-12-01T00:00:00"),
    ]
    out = build_note_usage(None, rows)
    assert [d["id"] for d in out["drafts"]] == ["a", "b"]
    assert out["drafts"][1]["title"] == "未命名文章"
    assert out["drafts"][0] == {
        "id": "a", "title": "第一篇", "draft_type": "article", "created_at": "2026-12-01T00:00:00",
    }
