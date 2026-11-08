"""
近重複合併的純函式 smoke test（不需 DB、不需 LLM）。

涵蓋：dedup_key v2 正規化、content_hash 跟著 v2、classify_pair 四種結局、
pick_canonical 的取捨順序、build_merge_plan 的 union-find 成群與決定性。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_dedup.py -q`
"""
from app.services.ingestion.text_cleaner import dedup_key, content_hash, normalize_for_hash
from app.services.dedup import (
    LEN_RATIO_FLOOR,
    build_merge_plan,
    classify_pair,
    pick_canonical,
)


# ─── dedup_key / content_hash ─────────────────────────────────────────

def test_dedup_key_ignores_script_punct_space_case():
    a = "營銷不是科學，是試錯的藝術。  Gary Halbert 說"
    b = "营销不是科学 是试错的艺术 gary halbert說"
    assert dedup_key(a) == dedup_key(b)
    assert content_hash(a) == content_hash(b)


def test_dedup_key_keeps_content_differences():
    assert dedup_key("標題的唯一目的是引導讀者") != dedup_key("標題的唯一目的是吸引讀者")
    assert content_hash("abc") != content_hash("abd")
    assert dedup_key("") == "" and content_hash("") == ""


def test_dedup_key_nfkc_fullwidth():
    assert dedup_key("ＡＢＣ１２３") == "abc123"
    # normalize_for_hash（清洗比例用）維持舊行為：不去標點、不改大小寫
    assert normalize_for_hash("ＡＢＣ123") == "ABC123"


# ─── classify_pair ────────────────────────────────────────────────────

BASE = "制定企業戰略最有遠見的思維方式，就是從思考我為社會解決什麼問題開始。很多企業都把這件事想反了。"


def test_classify_same_after_normalization():
    assert classify_pair(BASE, BASE.replace("，", " ").replace("。", "")) == "same"


def test_classify_subset_when_one_is_truncated():
    truncated = BASE[: len(BASE) - 12]
    assert classify_pair(BASE, truncated) == "subset"
    assert classify_pair(truncated, BASE) == "subset"


def test_classify_none_when_content_differs():
    other = "想要對抗進化，就兩種方法。一個是抑制對手的進化，另一個就是和對手一起進化。"
    assert classify_pair(BASE, other) is None


def test_classify_none_when_short_is_tiny_fragment():
    # 一句話被包含在長文裡不算重複：長度比要過 LEN_RATIO_FLOOR
    fragment = BASE[:8]
    assert len(dedup_key(fragment)) / len(dedup_key(BASE)) < LEN_RATIO_FLOOR
    assert classify_pair(BASE, fragment) is None


def test_classify_empty_is_none():
    assert classify_pair("", BASE) is None
    assert classify_pair("，。！", BASE) is None


# ─── pick_canonical ───────────────────────────────────────────────────

def test_pick_canonical_prefers_longest_then_earliest_then_id():
    long_, short = BASE, BASE[:-10]
    assert pick_canonical([("a", short, "2026-01-02"), ("b", long_, "2026-01-03")]) == "b"
    # 同長 → 最早建立
    assert pick_canonical([("a", long_, "2026-01-02"), ("b", long_, "2026-01-01")]) == "b"
    # 同長同時間 → id 最小（決定性）
    assert pick_canonical([("b", long_, None), ("a", long_, None)]) == "a"


# ─── build_merge_plan ─────────────────────────────────────────────────

def test_build_merge_plan_groups_transitively_and_picks_longest():
    texts = {"x": BASE[:-20], "y": BASE[:-10], "z": BASE, "w": "完全不相干的另一篇筆記內容"}
    created = {k: "2026-03-01" for k in texts}
    plan = build_merge_plan([("x", "y"), ("y", "z")], texts, created)
    assert plan == {"z": ["x", "y"]}


def test_build_merge_plan_is_deterministic_and_skips_singletons():
    texts = {"a": BASE, "b": BASE[:-5], "c": BASE, "d": BASE[:-3]}
    created = {"a": "2026-03-02", "b": "2026-03-01", "c": "2026-03-01", "d": "2026-03-01"}
    p1 = build_merge_plan([("a", "b"), ("c", "d")], texts, created)
    p2 = build_merge_plan([("c", "d"), ("a", "b")], texts, created)
    assert p1 == p2 == {"a": ["b"], "c": ["d"]}
    assert build_merge_plan([], texts, created) == {}
