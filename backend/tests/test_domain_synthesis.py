"""
Smoke test：領域綜述（domain_synthesis）的純邏輯——骨架抽取、來源指紋、篇幅插值。

不需 DB / 不需 LLM。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.llm_prompts import _compilation_length_hints
from app.workers.tasks.domain_synthesis import (
    extract_skeleton,
    source_fingerprint,
    compilation_marker,
)

_ARTICLE = """開頭第一段：這篇在講寫作這件事，多數人卡在不動筆。

第二段還是 lead 的一部分。

## 為什麼寫不出來

血肉血肉血肉。

## 快寫慢改

更多血肉。

---

## 來源筆記

<div id="source-ref-1" data-note-id="abc" class="source-note-item"></div>
"""


def test_extract_skeleton_lead_and_headings():
    sk = extract_skeleton("寫作是一門真功夫", _ARTICLE)
    assert sk["title"] == "寫作是一門真功夫"
    assert sk["headings"] == ["為什麼寫不出來", "快寫慢改"]
    assert "不動筆" in sk["lead"]
    # 來源筆記區塊不能洩進骨架
    assert "來源筆記" not in " ".join(sk["headings"])
    assert "data-note-id" not in sk["lead"]


def test_extract_skeleton_handles_empty():
    sk = extract_skeleton(None, None)
    assert sk["title"] == "未命名"
    assert sk["headings"] == []
    assert sk["lead"] == ""


def test_source_fingerprint_order_insensitive_but_change_sensitive():
    a = source_fingerprint([("id1", "t1"), ("id2", "t2")])
    b = source_fingerprint([("id2", "t2"), ("id1", "t1")])
    assert a == b                                    # 順序無關
    assert a != source_fingerprint([("id1", "t1")])  # 少一篇 → 變
    assert a != source_fingerprint([("id1", "t9"), ("id2", "t2")])  # 重生（updated_at 變）→ 變


def test_compilation_length_hints_scale_with_articles():
    lo = _compilation_length_hints(3, word_floor=3000, word_cap=8000)
    hi = _compilation_length_hints(12, word_floor=3000, word_cap=8000)
    assert lo["word_max"] < hi["word_max"]           # 文章越多篇幅越長
    assert lo["word_min"] >= 3000
    assert hi["word_max"] <= 8000                    # 不超過使用者字數帶
    assert lo["para_min"] >= 3


def test_compilation_marker_format():
    assert compilation_marker(7) == "leiden-7-compilation"
