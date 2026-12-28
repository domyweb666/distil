"""簡轉繁：繁體原文不能被改字；改過字的舊筆記，去重仍要認得出來。"""
import sys

import pytest

from app.services.ingestion import text_cleaner as tc

TRADITIONAL = "里長和周先生說他了解台灣的床，我吃了麵，群峰的秘密在這裡，皇后乾杯"


@pytest.fixture(params=["opencc", "zhconv"])
def converter(request, monkeypatch):
    """兩套轉換器都要過：沒裝 opencc 時會退回 zhconv。"""
    if request.param == "opencc":
        pytest.importorskip("opencc")
    else:
        monkeypatch.setitem(sys.modules, "opencc", None)
    tc._s2tw.cache_clear()
    tc._simplified_only.cache_clear()
    yield request.param
    tc._s2tw.cache_clear()
    tc._simplified_only.cache_clear()


def test_traditional_text_is_untouched(converter):
    assert tc.to_traditional(TRADITIONAL) == TRADITIONAL
    assert tc.clean_text(TRADITIONAL) == TRADITIONAL


def test_simplified_becomes_taiwan_traditional(converter):
    assert tc.to_traditional("这只猫吃了面条，头发很长") == "這隻貓吃了麵條，頭髮很長"
    assert tc.to_traditional("这张床里面的秘密") == "這張床裡面的秘密"


def test_only_simplified_lines_are_converted(converter):
    assert tc.to_traditional("里長吃了\n这里没有\n") == "里長吃了\n這裡沒有\n"


def test_empty():
    assert tc.to_traditional("") == ""


@pytest.mark.parametrize("before, after", [
    ("我吃了牛肉麵", "我喫了牛肉麵"),
    ("睡在床上", "睡在牀上"),
    ("了解台灣", "瞭解臺灣"),
    ("秘密的欲望", "祕密的慾望"),
    ("里長", "裡長"),
])
def test_notes_stored_with_old_wording_still_match(before, after):
    assert tc.content_hash(before) == tc.content_hash(after)
