"""
Text cleaner: converts raw content into clean plain text before AI analysis.
Handles Google Keep HTML exports, HTML entities, raw CSS blocks, and more.
"""
import re
import html
import unicodedata
from functools import lru_cache


def clean_text(raw: str) -> str:
    """
    Takes a raw string that may contain HTML/CSS,
    returns clean plain text suitable for AI analysis.
    """
    if not raw or not raw.strip():
        return raw

    text = raw

    # 0. 先修 mojibake（上游解錯碼的亂碼，如 UTF-8 被當 latin-1 讀成「ä½ å¥½」），
    #    再去零寬/控制字元。mojibake 修復要在最前面（它動的是字元本身）；
    #    HTML entity 解碼後（步驟 3）可能又冒出零寬字元，故步驟 3 後再清一次。
    text = _fix_mojibake(text)
    text = _strip_invisibles(text)

    # 1. Remove <style>...</style> blocks (CSS inside tags)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)

    # 2. Remove <script>...</script> blocks
    text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.DOTALL | re.IGNORECASE)

    # 3. Decode HTML entities EARLY so we can work with real characters
    #    (&#24180; -> 年, &amp; -> &, etc.)
    text = html.unescape(text)
    # 3b. entity 解碼後可能出現零寬/控制字元（如 &#8203;、&#65279;），再清一次
    text = _strip_invisibles(text)

    # 4. Strip raw (bare) CSS rule blocks — Google Keep exports contain these
    #    without any enclosing <style> tags
    text = _strip_raw_css_blocks(text)

    # 5. Convert block-level HTML tags to newlines
    text = re.sub(r'<(br|p|div|li|tr|h[1-6])[^>]*>', '\n', text, flags=re.IGNORECASE)

    # 6. Remove remaining HTML tags
    text = re.sub(r'<[^>]+>', '', text)

    # 7. Remove Google Keep timestamp at the start (Chinese format: 2024年3月22日 20:55:05)
    text = re.sub(
        r'^\d{4}[\u5e74]\d{1,2}[\u6708]\d{1,2}[\u65e5]?\s*\d{2}:\d{2}:\d{2}\s*',
        '', text.strip()
    )
    # Also remove timestamp if it appears AGAIN after the CSS was stripped
    text = re.sub(
        r'^\d{4}[\u5e74]\d{1,2}[\u6708]\d{1,2}[\u65e5]?\s*\d{2}:\d{2}:\d{2}\s*',
        '', text.strip()
    )
    # English timestamp format
    text = re.sub(
        r'^\w+,\s+\w+\s+\d+,\s+\d{4}\s+\d+:\d+:\d+\s*(AM|PM)?\s*',
        '', text.strip(), flags=re.IGNORECASE
    )

    # 8. Collapse excessive blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    # 9. Strip leading/trailing whitespace from each line
    lines = [line.strip() for line in text.split('\n')]
    text = '\n'.join(lines)

    text = text.strip()

    # 10. Convert Simplified Chinese to Traditional Chinese
    text = to_traditional(text)

    return text


def _strip_raw_css_blocks(text: str) -> str:
    """
    Remove CSS rule blocks that appear as raw text (not inside <style> tags).
    Google Keep HTML exports include the entire stylesheet as plain text.

    Handles both multi-line CSS and single-line collapsed CSS
    (e.g. "body { } hr { } .note { }" all on one line).
    """
    css_signals = [
        'font-family', 'font-size', 'background-color', 'border-radius',
        'padding:', 'margin:', 'display:', 'background-image', 'url(data:image',
        'line-height', 'text-align:', 'max-width:', 'color:', '-webkit-',
        'box-shadow', 'border:', 'overflow:', 'position:', 'white-space:',
    ]
    css_hits = sum(1 for kw in css_signals if kw in text)
    braces = text.count('{')
    semis = text.count(';')
    # 舊版門檻為 2 個關鍵字，Evernote / 部分 HTML 匯出只會命中 1 個，導致整段裸 CSS 沒被剥
    looks_like_css = (
        css_hits >= 2
        or (css_hits >= 1 and braces >= 2 and semis >= 5)
        or (braces >= 4 and semis >= 8)
    )
    if not looks_like_css:
        return text

    # Remove CSS block comments: /* ... */
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.DOTALL)

    # Pass 1: Remove all { ... } blocks (with or without semicolons).
    # Iterate because removing inner blocks exposes outer ones.
    for _ in range(15):
        new_text = re.sub(r'\{[^{}]*\}', ' ', text, flags=re.DOTALL)
        if new_text == text:
            break
        text = new_text

    # Pass 2: Remove orphaned braces
    text = re.sub(r'\s*[{}]\s*', '\n', text)

    # Pass 3: Remove leftover CSS property declarations (property: value;)
    text = re.sub(r'\b[\w-]+\s*:\s*[^;\n{}]+;\s*', ' ', text)

    # Pass 4: Remove runs of CSS selector tokens on the SAME LINE
    # Google Keep collapses all selectors onto one line:
    #   "body hr .note .note .heading .note .title .note .content ..."
    # Pattern: 4+ consecutive tokens like "body ", "hr ", ".note ", ".chip-icon "
    #   token = optional(./#/:/@) + letter + word-chars + whitespace
    # Only remove if the run contains NO Chinese characters (protect mixed content)
    def _remove_if_no_chinese(m: re.Match) -> str:
        seg = m.group(0)
        if re.search(r'[\u4e00-\u9fff\u3400-\u4dbf]', seg):
            return seg  # Has Chinese — keep it
        return '\n'

    text = re.sub(
        r'(?:[.#:@]?[a-zA-Z][a-zA-Z0-9_-]*[ \t]+){4,}',
        _remove_if_no_chinese,
        text
    )

    # Pass 5: Remove remaining lines that are CSS selectors (start with . # @)
    text = re.sub(
        r'^\s*[.#@][\w\s.#:,\[\]>*()+~@"\'=^$|-]*\s*$',
        '',
        text,
        flags=re.MULTILINE
    )

    # Pass 6: Remove lines that are only HTML element names
    _HTML_TAGS = (
        r'body|html|div|span|p|a|ul|ol|li|h[1-6]|img|input|button|'
        r'section|nav|header|footer|main|article|form|table|tr|td|th|hr'
    )
    text = re.sub(
        rf'^\s*(?:{_HTML_TAGS})[\s,:.#>+~\[\]()*]*\s*$',
        '',
        text,
        flags=re.MULTILINE | re.IGNORECASE
    )

    # Clean up extra whitespace
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _fix_mojibake(text: str) -> str:
    """修復已解錯碼的亂碼（mojibake）：來源在上游用錯編碼解過一次，
    例如 UTF-8 被當成 latin-1 / cp1252 讀成「ä½ å¥½」。ftfy 只在高信心命中時
    修復，否則原樣返回，不會誤傷正常文字。ftfy 未安裝時安全跳過（回原字串）。"""
    if not text:
        return text
    try:
        from ftfy import fix_encoding
        return fix_encoding(text)
    except Exception:
        return text


# 零寬 / 格式字元：ZWSP、ZWNJ、ZWJ、word joiner、BOM/ZWNBSP、soft hyphen
_INVISIBLE_CHARS = dict.fromkeys([0x200b, 0x200c, 0x200d, 0x2060, 0xfeff, 0x00ad], None)


def _strip_invisibles(text: str) -> str:
    """去掉零寬字元與控制字元。這些字看不見卻會污染 embedding、讓去重指紋失準
    （兩則只差一個零寬字元會被當不同內容）、破壞正則比對。
    保留 \\n 與 \\t；\\r\\n / \\r 正規化為 \\n；其餘 Cc 類控制字元刪除。"""
    if not text:
        return text
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.translate(_INVISIBLE_CHARS)
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")


@lru_cache(maxsize=1)
def _s2tw():
    """簡轉繁（台灣用字，不換詞彙）。載入字典要零點幾秒，整個程序共用一份。"""
    try:
        import opencc
        return opencc.OpenCC('s2tw').convert
    except Exception:
        import zhconv
        return lambda t: zhconv.convert(t, 'zh-tw')


@lru_cache(maxsize=None)
def _simplified_only(ch: str) -> bool:
    """只有簡體才用的字（這、没）。「吃、床、里、了、台」繁體也用，Big5 有收，不算。"""
    if ch < '\u3400':
        return False
    try:
        ch.encode('big5')
        return False
    except UnicodeEncodeError:
        return _s2tw()(ch) != ch


def to_traditional(text: str) -> str:
    """簡體轉繁體（台灣用字）。只轉含有簡體字的行，本來就是繁體的行一字不動。

    轉換器把輸入一律當簡體，繁體文字丟進去會被改壞：
    吃→喫、床→牀、里長→裡長、周先生→週先生。"""
    if not text:
        return text
    try:
        return '\n'.join(
            _s2tw()(line) if any(map(_simplified_only, line)) else line
            for line in text.split('\n')
        )
    except Exception:
        return text


def is_bare_url(text: str) -> bool:
    """Return True if the text is just a URL with no meaningful surrounding content."""
    cleaned = text.strip()
    no_urls = re.sub(r'https?://[^\s]+', '', cleaned).strip()
    no_urls = re.sub(r'[\s\n\r,;|]+', '', no_urls)
    return len(no_urls) < 10


def is_garbage(text: str) -> tuple[bool, str]:
    """
    Determine if the text is junk content.
    Returns (is_garbage: bool, reason: str).

    NOTE: This is called AFTER clean_text(), so raw CSS blocks are already
    stripped. These checks are a final safety net.
    """
    if not text or len(text.strip()) < 5:
        return True, "內容為空或過短"

    # Pure URL with no surrounding explanation
    if is_bare_url(text):
        return True, "僅包含網址，無文字內容"

    # Still has CSS leftovers after stripping (unusual format)
    css_keywords = ['font-family', 'font-size', 'background-color',
                    'border-radius', 'padding:', 'margin:', 'display:',
                    'position:', 'background-image', 'url(data:image']
    css_hits = sum(1 for kw in css_keywords if kw in text)
    if css_hits >= 4:
        # Extra check: is there meaningful text mixed in?
        meaningful = len(re.findall(r'[\u4e00-\u9fff]|\b[a-zA-Z]{3,}\b', text))
        if meaningful < 30:
            return True, "內容為 CSS/HTML 程式碼"

    # Too few meaningful characters (>80% is non-alphanumeric)
    alpha_ratio = len(re.sub(r'[^\w\u4e00-\u9fff]', '', text)) / max(len(text), 1)
    if alpha_ratio < 0.2 and len(text) > 100:
        return True, "有效文字比例過低"

    return False, ""


# ─── Shared ingestion helpers (used by every import entry point) ───────────────

def count_words(text: str) -> int:
    """統一的字數計算：CJK 逐字計、拉丁文以 token 計。
    取代各入口散落的 len(text)（字元數），避免 word_count 語意分歧。"""
    if not text:
        return 0
    cjk = len(re.findall(r'[一-鿿㐀-䶿]', text))
    latin = len(re.findall(r'[A-Za-z0-9]+', text))
    return cjk + latin


def normalize_for_hash(text: str) -> str:
    """把文字正規化成去重用的比對鍵：Unicode NFKC、壓縮所有空白、去頭尾。
    不改大小寫（中文無大小寫，英文大小寫視為不同內容）。"""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"\s+", " ", t).strip()
    return t


# 去重鍵演算法版本。改了 dedup_key 的規則就 +1：init_db 看到 PRAGMA user_version 落後
# 會分批重算全部 notes.content_hash（舊 hash 對不上新匯入的內容，去重會失效）。
CONTENT_HASH_VERSION = 3


def dedup_key(text: str) -> str:
    """去重比對鍵（v3）：NFKC、轉簡體、去掉所有空白與標點符號、英文轉小寫。

    v1 只壓空白，同一段文字差一個標點、簡繁不同、全半形不同就算兩筆，
    全庫 35% 筆記因此有雙胞胎（docs/linking_audit_2026-11-07.md）。
    v3 改收斂到簡體：異體字（吃喫、床牀、了瞭）在簡體是同一個字，
    舊版清理時被改過字的筆記，重新匯入原文仍然認得出來。
    這把鍵也給近重複判定（services/dedup.py）當包含比對用。"""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    try:
        import zhconv
        t = zhconv.convert(t, "zh-hans")
    except Exception:
        pass
    t = re.sub(r"[\s\W_]+", "", t)
    return t.lower()


def content_hash(text: str) -> str:
    """內容去重指紋：dedup_key 後取 sha256。空字串回空字串（不當重複）。"""
    import hashlib
    key = dedup_key(text)
    if not key:
        return ""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def decode_bytes(content: bytes) -> tuple[str, str, bool]:
    """把未知編碼的 bytes 解成文字，回傳 (text, encoding_used, lossy)。

    順序：BOM 偵測（UTF-8/16/32）→ charset-normalizer 偵測（涵蓋 Shift-JIS/
    EUC-KR/GBK 等）→ 舊有固定鏈 → 最後才 errors='replace'。
    lossy=True 代表最後被迫用替代字元，內容可能損壞（呼叫端應標記，別靜默）。
    """
    if not content:
        return "", "empty", False

    # 1. BOM sniffing — 最可靠，優先。用不帶端序的 codec（utf-16/utf-32）
    #    讓 Python 依 BOM 自動判端序「並去掉 BOM 字元」，避免正文殘留 ﻿。
    #    UTF-32 的 BOM 要排在 UTF-16 之前（\xff\xfe 是 \xff\xfe\x00\x00 的前綴）。
    boms = [
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe\x00\x00", "utf-32"),
        (b"\x00\x00\xfe\xff", "utf-32"),
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
    ]
    for bom, enc in boms:
        if content.startswith(bom):
            try:
                return content.decode(enc), enc, False
            except Exception:
                break

    # 2. charset-normalizer 自動偵測（已裝，涵蓋 CJK/歐語）
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(content).best()
        if best is not None:
            enc = (best.encoding or "utf-8").lower()
            return str(best), enc, False
    except Exception:
        pass

    # 3. 固定鏈（保留舊行為當保險）
    for enc in ("utf-8", "utf-8-sig", "big5", "gbk", "shift_jis", "euc-kr", "latin-1"):
        try:
            return content.decode(enc), enc, False
        except Exception:
            continue

    # 4. 最後手段：replace（有損，回報 lossy=True）
    return content.decode("utf-8", errors="replace"), "utf-8/replace", True


def clean_text_report(raw: str) -> tuple[str, float]:
    """呼叫 clean_text，另外回傳「被清掉的字元比例」。
    比例偏高（例如 >0.6）代表可能誤刪正文，匯入端可據此標記 heavily_cleaned，
    讓內容被大幅刪改這件事「看得見」，而不是靜默發生。"""
    if not raw or not raw.strip():
        return clean_text(raw), 0.0
    before = len(normalize_for_hash(raw))
    cleaned = clean_text(raw)
    after = len(normalize_for_hash(cleaned))
    removed_ratio = 0.0 if before == 0 else max(0.0, (before - after) / before)
    return cleaned, removed_ratio
