"""
Text cleaner: converts raw content into clean plain text before AI analysis.
Handles Google Keep HTML exports, HTML entities, raw CSS blocks, and more.
"""
import re
import html


def clean_text(raw: str) -> str:
    """
    Takes a raw string that may contain HTML/CSS,
    returns clean plain text suitable for AI analysis.
    """
    if not raw or not raw.strip():
        return raw

    text = raw

    # 1. Remove <style>...</style> blocks (CSS inside tags)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)

    # 2. Remove <script>...</script> blocks
    text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.DOTALL | re.IGNORECASE)

    # 3. Decode HTML entities EARLY so we can work with real characters
    #    (&#24180; -> 年, &amp; -> &, etc.)
    text = html.unescape(text)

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
    text = _to_traditional(text)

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


def _to_traditional(text: str) -> str:
    """Convert Simplified Chinese to Traditional Chinese (Taiwan).
    Uses opencc s2t (character-level only, no phrase substitution); falls back to zhconv."""
    _TW_COMMON = str.maketrans({'羣': '群', '峯': '峰', '爲': '為', '裏': '裡', '衆': '眾', '纔': '才'})
    try:
        import opencc
        return opencc.OpenCC('s2t').convert(text).translate(_TW_COMMON)
    except Exception:
        pass
    try:
        import zhconv
        return zhconv.convert(text, 'zh-tw')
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
