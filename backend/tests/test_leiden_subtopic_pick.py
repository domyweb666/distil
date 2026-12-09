"""子題抽屜定址：領域內同名子題合併、名稱對不到退回編號（純函式）。"""
from app.api.v1.leiden import pick_subtopic_indices

ROWS = [(0, "寫作習慣"), (1, "閱讀方法"), (2, "寫作習慣"), (3, "")]


def test_name_merges_same_name():
    assert pick_subtopic_indices(ROWS, "寫作習慣", None) == [0, 2]


def test_name_wins_over_stale_index():
    # 重建後編號洗牌：名稱還對得到就以名稱為準
    assert pick_subtopic_indices(ROWS, "閱讀方法", 0) == [1]


def test_fallback_to_index_when_name_missing():
    assert pick_subtopic_indices(ROWS, "已經不存在的子題", 3) == [3]


def test_nothing_matches():
    assert pick_subtopic_indices(ROWS, "不存在", 99) == []
    assert pick_subtopic_indices(ROWS, None, None) == []


def test_unnamed_subtopic_resolves_by_label():
    # 地圖把沒名字的子題顯示成「子題 N」；抽屜拿這個標籤回來也要對得到
    assert pick_subtopic_indices(ROWS, "子題 3", None) == [3]
