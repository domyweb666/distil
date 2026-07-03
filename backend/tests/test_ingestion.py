"""
匯入層 smoke test（純函式，不需 DB）。

涵蓋：編碼偵測、content_hash 去重鍵、字數、RTF/DOCX/HTML 解析、
parse_zip 的格式覆蓋與丟棄回報、ENEX 純附件筆記保留、Readwise CSV 複合鍵去併。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_ingestion.py -q`
"""
import io
import zipfile

from app.services.ingestion.text_cleaner import (
    decode_bytes, content_hash, normalize_for_hash, count_words, clean_text,
)
from app.services.ingestion.rtf_parser import extract_rtf_text
from app.services.ingestion.bulk_import import parse_zip, _html_to_text
from app.services.ingestion.evernote_parser import parse_enex
from app.services.ingestion.readwise_parser import parse_readwise
from app.services.ingestion.ingest import ParseResult, DropReason


# ─── 編碼 / hash / 字數 ─────────────────────────────────────────────────

def test_decode_bom_utf16_utf32():
    s = "中文測試 mixed 123"
    for enc in ("utf-16", "utf-16-be", "utf-32"):
        text, used, lossy = decode_bytes(s.encode(enc))
        assert text == s, (enc, used, repr(text))
        assert not lossy


def test_decode_big5_and_lossy_flag():
    text, _e, lossy = decode_bytes("繁體中文".encode("big5"))
    assert "中文" in text and not lossy
    # 純亂位元組 → 仍能解（latin-1 或 replace），不應 crash
    _t, _e2, _l = decode_bytes(b"\xff\xfe\x00rubbish")


def test_content_hash_whitespace_insensitive():
    assert content_hash("hello   world") == content_hash("hello world")
    assert content_hash("  a b  ") == content_hash("a b")
    assert content_hash("") == ""
    assert content_hash("abc") != content_hash("abd")
    # NFKC：全形英數應與半形視為同內容
    assert normalize_for_hash("ＡＢＣ123") == "ABC123"


def test_count_words():
    assert count_words("今天天氣很好") == 6          # 6 個 CJK
    assert count_words("hello world foo") == 3       # 3 個拉丁 token
    assert count_words("") == 0


# ─── clean_text：mojibake 修復 + 零寬/控制字元清理 ────────────────────────

def test_clean_text_fixes_mojibake():
    # UTF-8 中文被當 latin-1 讀進來（Google Keep 等匯出常見）→ 應被 ftfy 修回
    broken = "你好，這是一段中文測試內容。".encode("utf-8").decode("latin-1")
    assert "你好" not in broken           # 前提：這串進來時確實是壞的
    out = clean_text(broken)
    assert "你好" in out and "中文測試" in out
    assert "Ã" not in out and "å" not in out   # 亂碼字元不殘留


def test_clean_text_leaves_normal_text_intact():
    # 正常中英文不該被 mojibake 修復誤改
    assert clean_text("正常的一段中文 with English 123") == "正常的一段中文 with English 123"


def test_clean_text_strips_zero_width_and_control():
    dirty = "測試​內容﻿結尾\x07\x00"   # ZWSP + BOM + 控制字元
    out = clean_text(dirty)
    for ch in ("​", "﻿", "\x07", "\x00"):
        assert ch not in out
    assert "測試內容結尾" in out


def test_zero_width_dedup_synergy():
    # 兩則只差一個零寬字元，清理後去重指紋應相同（否則會漏去重）
    assert content_hash(clean_text("重複內容測試")) == content_hash(clean_text("重複​內容測試"))


def test_clean_text_normalizes_crlf():
    out = clean_text("第一行\r\n第二行\r第三行")
    assert "\r" not in out
    assert out.split("\n") == ["第一行", "第二行", "第三行"]


# ─── RTF ────────────────────────────────────────────────────────────────

def test_rtf_basic_and_skip_groups():
    rtf = (r"{\rtf1\ansi\ansicpg1252{\fonttbl{\f0 Arial;}}"
           r"\f0 Hello \b world\b0\par Second line\par}")
    out = extract_rtf_text(rtf.encode("latin-1"))
    assert "Hello" in out and "world" in out and "Second line" in out
    assert "Arial" not in out  # 字型表被忽略
    assert "fonttbl" not in out


# ─── HTML：保留連結 / 圖片 / 表格 ─────────────────────────────────────────

def test_html_preserves_link_and_table():
    html = ('<p>see <a href="https://example.com/x">this</a></p>'
            '<img src="https://img/y.png" alt="pic">'
            '<table><tr><td>a</td><td>b</td></tr></table>')
    out = _html_to_text(html)
    assert "https://example.com/x" in out   # 連結網址保留
    assert "y.png" in out                   # 圖片來源保留
    assert "a | b" in out                   # 表格結構保留


def test_html_img_inside_anchor_preserved():
    # <a> 只包 <img>：圖片與連結網址都要保留（回歸：圖片曾被連結整段吞掉）
    out = _html_to_text('<a href="http://x.com"><img src="http://y.com/z.png" alt="pic"></a>')
    assert "z.png" in out and "x.com" in out


def test_html_nested_table_not_tripled():
    # 巢狀表格：內層內容只應出現一次（回歸：曾被外層重複計入而三倍）
    out = _html_to_text(
        "<table><tr><td>OUTER<table><tr><td>INNER</td></tr></table></td></tr></table>"
    )
    assert out.count("INNER") == 1, out


def test_readwise_csv_url_reconcile_single_book():
    # 同 title+author，一列有 URL 一列空白 → 應合成一筆（回歸：複合鍵曾把一本書拆兩筆）
    csv_data = (
        "Highlight,Title,Author,URL\n"
        "亮點一,某本書,某作者,https://real\n"
        "亮點二,某本書,某作者,\n"
    )
    result = parse_readwise(csv_data.encode("utf-8"), filename="x.csv")
    assert len(result.notes) == 1, [n["title"] for n in result.notes]


# ─── parse_zip：格式覆蓋 + 丟棄回報 ──────────────────────────────────────

def _make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_parse_zip_coverage_and_drops():
    inner_zip = _make_zip({"nested.md": "# Nested\n巢狀壓縮檔裡的內容應該被讀出來"})
    z = _make_zip({
        "note.md": "# Title\n這是一則正常的 markdown 筆記內容。",
        "plain.txt": "純文字筆記，長度足夠通過。",
        "page.html": '<p>連結 <a href="https://ex.com">看這裡</a> 的內文足夠長。</p>',
        "data.csv": "Name,Value\nfoo,這是一列資料\nbar,另一列資料",
        "mystery.xyz": "不支援的副檔名內容",
        "inner.zip": inner_zip,
        "__MACOSX/._note.md": "junk",
    })
    result = parse_zip(z)
    assert isinstance(result, ParseResult)

    contents = "\n".join(n["content"] for n in result.notes)
    assert "markdown 筆記" in contents
    assert "純文字筆記" in contents
    assert "巢狀壓縮檔裡的內容" in contents   # 巢狀 zip 有遞迴
    assert "https://ex.com" in contents      # HTML 連結保留

    reasons = {d.reason for d in result.dropped}
    assert DropReason.UNSUPPORTED_EXT in reasons   # mystery.xyz 被具名丟棄
    names = {d.name for d in result.dropped}
    assert any("mystery.xyz" in n for n in names)
    # macOS 雜訊檔不應出現在 notes 也不算 submitted 的正式丟棄
    assert not any("._note.md" in n["content"] for n in result.notes)


# ─── ENEX：純附件筆記保留 ────────────────────────────────────────────────

def test_enex_attachment_only_note_survives():
    # 一則有正文、一則只有附件（無 content 文字）
    enex = """<?xml version="1.0" encoding="UTF-8"?>
<en-export>
  <note>
    <title>正常筆記</title>
    <content><![CDATA[<en-note><div>這是有正文的 Evernote 筆記。</div></en-note>]]></content>
  </note>
  <note>
    <title>只有附件</title>
    <content><![CDATA[<en-note></en-note>]]></content>
    <resource>
      <data encoding="base64">aGVsbG8gd29ybGQ=</data>
      <mime>application/pdf</mime>
      <resource-attributes><file-name>report.pdf</file-name></resource-attributes>
    </resource>
  </note>
</en-export>"""
    result = parse_enex(enex.encode("utf-8"))
    titles = {n["title"] for n in result.notes}
    assert "正常筆記" in titles
    # 純附件筆記不再消失：用占位正文保留，且帶著附件
    att_note = next((n for n in result.notes if n["title"] == "只有附件"), None)
    assert att_note is not None, "純附件筆記應被保留"
    assert att_note["attachments"] and att_note["attachments"][0]["filename"] == "report.pdf"
    assert "report.pdf" in att_note["content"]


# ─── Readwise CSV：同名不同作者不再被併 ──────────────────────────────────

def test_readwise_csv_composite_key():
    csv_data = (
        "Highlight,Title,Author,URL\n"
        "亮點一,Untitled,作者甲,http://a\n"
        "亮點二,Untitled,作者乙,http://b\n"
    )
    result = parse_readwise(csv_data.encode("utf-8"), filename="x.csv")
    # 兩個不同作者的 'Untitled' 應是兩筆，而非被併成一筆
    assert len(result.notes) == 2, [n["title"] for n in result.notes]
    authors_seen = "\n".join(n["content"] for n in result.notes)
    assert "作者甲" in authors_seen and "作者乙" in authors_seen
