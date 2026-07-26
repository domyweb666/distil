"""風格畫像、真實舊文取樣、草稿改寫與內容保護。"""

from collections import Counter
import logging
import re

from app.config import settings
from app.services.ai.claude_code_client import ClaudeUsageLimitError, run_once
from app.services.ai.json_extract import extract_json
from app.services.ai.writing_style_prompts import (
    STYLE_EXTRACTION_PROMPT,
    build_polish_prompt,
    build_voice_review_prompt,
)

logger = logging.getLogger(__name__)


def _parse_json_object(text: str) -> dict | None:
    """從 LLM 回應中抽出第一個 JSON 物件。"""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)
    result = extract_json(cleaned, "object")
    return result if isinstance(result, dict) else None


def compute_readiness(sample_char_count: int, confidence: float) -> float:
    """綜合進度 = 樣本量分與模型信心分各半。"""
    target = max(1, settings.writing_style_target_chars)
    quantity = min(100.0, sample_char_count / target * 100.0)
    conf = max(0.0, min(100.0, float(confidence or 0.0)))
    return round(0.5 * quantity + 0.5 * conf, 1)


def effective_user_rules(user_rules: list | None, style_profile: dict | None) -> list[str]:
    """取使用者固定規則：新欄位優先，舊資料（塞在 style_profile 裡）兜底。"""
    for source in (user_rules, (style_profile or {}).get("user_rules") if isinstance(style_profile, dict) else None):
        if isinstance(source, list):
            cleaned = [str(rule).strip() for rule in source if str(rule).strip()]
            if cleaned:
                return cleaned
    return []


def profile_to_text(profile: dict) -> str:
    """把風格畫像攤平成改寫 prompt 可讀文字。使用者固定規則不在這裡——
    它有更高優先級，由 build_polish_prompt 獨立成硬性規則區塊。"""
    if not profile:
        return "（尚無風格畫像）"
    labels = {
        "tone": "語氣",
        "sentence_style": "句式",
        "reasoning_cadence": "推演節奏",
        "vocabulary": "高頻語氣零件",
        "punctuation_habits": "標點習慣",
        "opening_habits": "開頭習慣",
        "ending_habits": "收尾習慣",
        "signature_moves": "招牌手法",
        "person_and_stance": "人稱與立場",
        "unlike_author": "不像作者的寫法（避免）",
        "verbatim_anchors": "逐字模仿錨點",
    }
    lines: list[str] = []
    for key, label in labels.items():
        value = profile.get(key)
        if not value:
            continue
        if isinstance(value, list):
            value = "、".join(str(item) for item in value)
        lines.append(f"- {label}：{value}")
    return "\n".join(lines) if lines else "（風格畫像為空）"


def _stratified_excerpt(text: str, budget: int) -> str:
    """從單篇文章的開頭、中段與結尾平均取樣，避免只學到開場。"""
    text = text.strip()
    if not text or budget <= 0:
        return ""
    if len(text) <= budget:
        return text
    if budget < 12:
        return text[:budget]

    marker = "\n…\n"
    usable = max(3, budget - len(marker) * 2)
    first = usable // 3
    middle = usable // 3
    last = usable - first - middle
    center = len(text) // 2
    middle_start = max(first, center - middle // 2)
    middle_start = min(middle_start, len(text) - last - middle)
    return marker.join((text[:first], text[middle_start:middle_start + middle], text[-last:]))


def sample_voice_excerpts(sample_text: str, max_chars: int = 6000) -> str:
    """在多篇舊文之間分配額度，每篇再取開頭、中段與結尾。"""
    raw = (sample_text or "").strip()
    if not raw or max_chars <= 0:
        return ""
    if len(raw) <= max_chars:
        return raw

    documents = [part.strip() for part in re.split(r"\n\s*---+\s*\n", raw) if part.strip()]
    if not documents:
        documents = [raw]
    separator = "\n\n---\n\n"
    content_budget = max(1, max_chars - len(separator) * (len(documents) - 1))
    base, remainder = divmod(content_budget, len(documents))
    excerpts = [
        _stratified_excerpt(doc, base + (1 if index < remainder else 0))
        for index, doc in enumerate(documents)
    ]
    return separator.join(excerpts)[:max_chars]


async def extract_style_profile(
    sample_text: str,
    token_stats: dict | None = None,
) -> dict | None:
    """讀分層取樣後的舊文，產出完整風格畫像。"""
    sample = sample_voice_excerpts(sample_text, settings.writing_style_max_chars)
    if not sample:
        return None
    prompt = STYLE_EXTRACTION_PROMPT.replace("{sample_text}", sample)
    try:
        raw = await run_once(
            prompt,
            model=settings.writing_style_model,
            max_tokens=3000,
            token_stats=token_stats,
            # 訓練已改背景 job（入列即回 + SSE），不再受前端同步等待限制。
            # 實測 2 萬字樣本＋完整 JSON 畫像要跑約 150s（2026-07-17），
            # 舊的 100s 同步上限就是「額度滿了也永遠訓練失敗」的死因。
            timeout_seconds=settings.writing_style_call_timeout_seconds,
        )
    except ClaudeUsageLimitError:
        # 額度問題要讓使用者看到「幾點恢復」，不能吞成籠統的失敗
        raise
    except Exception as exc:
        logger.error("風格萃取 LLM 呼叫失敗: %s", exc)
        return None
    profile = _parse_json_object(raw)
    if not isinstance(profile, dict):
        logger.error("風格萃取回傳非 JSON: %r", (raw or "")[:200])
        return None
    return profile


# 全形數字／百分比／分隔符轉半形，比對前先套用，避免「42%→42 %／４２％」這種
# 純格式差異被判成資訊改動（誤殺會讓使用者白等一次重試甚至整次失敗）
_NUMBER_NORMALIZE = str.maketrans("０１２３４５６７８９％，．", "0123456789%,.")


def _normalize_number(token: str) -> str:
    return re.sub(r"\s+", "", token).translate(_NUMBER_NORMALIZE)


def _protected_items(text: str) -> dict[str, Counter[str]]:
    patterns = {
        "網址": r"https?://[^\s<>)]+",
        "書名": r"《[^》\n]+》",
        "行內程式碼": r"(?<!`)`[^`\n]+`(?!`)",
        "註腳": r"\[(?:\^)?\d+\]",
        # lookbehind 不用 \w：\w 含中文，會讓「有42%」這種緊貼漢字的數字漏計，
        # 模型加減一個空格就造成計數不一致的誤殺
        "數字或百分比": r"(?<![0-9０-９A-Za-z_\[])\d+(?:[,.，．]\d+)*(?:\s*[%％])?",
    }
    items = {name: Counter(re.findall(pattern, text)) for name, pattern in patterns.items()}
    items["數字或百分比"] = Counter(
        _normalize_number(token) for token in items["數字或百分比"].elements()
    )
    return items


def _heading_levels(text: str) -> list[int]:
    return [len(match.group(1)) for match in re.finditer(r"(?m)^(#{1,6})\s+\S", text)]


def _list_item_count(text: str) -> int:
    return len(re.findall(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+\S", text))


def validate_polished_draft(original: str, candidate: str) -> list[str]:
    """回傳會阻止覆寫原文的具體問題；空陣列代表通過。"""
    issues: list[str] = []
    original = (original or "").strip()
    candidate = (candidate or "").strip()
    if not candidate:
        return ["輸出為空"]
    minimum = max(40, int(len(original) * 0.5))
    if len(candidate) < minimum:
        issues.append(f"輸出異常截短：{len(candidate)} 字，至少應有 {minimum} 字")
    if re.sub(r"\s+", "", candidate) == re.sub(r"\s+", "", original):
        issues.append("輸出與原文完全相同，等於沒有改寫")

    # 只驗「原文的保護項目不能遺失」，不罰新增：改寫把「三個」寫成「3 個」
    # 會多出一個數字 token，雙向相等會把這種正常改寫誤殺，逼模型愈改愈小。
    # 且只驗「相異 token 是否存活」不驗出現次數：原文同一數字／註腳重複提及
    # （[1]×5、50%×2），強風格重組段落合併重複提及是正常改寫，按次數比對
    # 會整篇判死（2026-07-26 實測：失敗率極高的主因之一）。
    original_items = _protected_items(original)
    candidate_items = _protected_items(candidate)
    for label, expected in original_items.items():
        found = candidate_items[label]
        missing = [token for token in expected if found[token] <= 0]
        if missing:
            issues.append(f"{label}不一致：遺失 " + "、".join(missing[:5]))

    expected_headings = _heading_levels(original)
    actual_headings = _heading_levels(candidate)
    if expected_headings != actual_headings:
        issues.append(f"Markdown 標題層級不一致：原文 {expected_headings}，輸出 {actual_headings}")
    expected_lists = _list_item_count(original)
    actual_lists = _list_item_count(candidate)
    if expected_lists != actual_lists:
        issues.append(f"清單數量不一致：原文 {expected_lists}，輸出 {actual_lists}")
    return issues


def _clean_markdown_output(value: str | None) -> str:
    output = (value or "").strip()
    output = re.sub(r"^```(?:markdown)?\s*", "", output)
    output = re.sub(r"\s*```$", "", output)
    return output.strip()


def _note_failure(reasons: list[str] | None, message: str) -> None:
    if reasons is not None:
        reasons.append(message)


# 這兩種驗證問題代表「沒有可保留的成品」：空輸出沒東西可存，原樣吐回存了也沒意義。
# 其餘問題（保護項目遺失、截短、標題不一致）都改走「套用＋警告」——使用者拍板：
# 成品不管怎樣都不能消失，寧可帶風險提示（2026-07-26；改寫前原文永遠有版本備份）。
_UNSALVAGEABLE_MARKERS = ("輸出為空", "輸出與原文完全相同")


def _salvageable(issues: list[str], candidate: str) -> bool:
    return bool(candidate) and not any(
        issue.startswith(marker) for issue in issues for marker in _UNSALVAGEABLE_MARKERS
    )


async def polish_draft(
    style_profile: dict,
    draft_content: str,
    sample_text: str = "",
    mode: str = "faithful",
    user_rules: list[str] | None = None,
    token_stats: dict | None = None,
    failure_reasons: list[str] | None = None,
    warnings: list[str] | None = None,
) -> str | None:
    """以忠實或強風格模式改寫。保護檢查沒過不再丟棄成品：只要有非空、
    非原樣的產出，挑問題最少的那份回傳，並把問題寫進 `warnings`。
    回 None 只剩「完全沒有可用產出」（呼叫全失敗／輸出全空或原樣）。

    `failure_reasons`：呼叫端給 list 就收集失敗的具體原因（逾時、哪個保護項目
    遺失…），讓上層能把死因透明帶給使用者，而不是一句籠統的「失敗」。
    `warnings`：成品有套用但帶風險時的具體問題清單（遺失了哪個數字…）。"""
    content = (draft_content or "").strip()
    if not content or mode not in {"faithful", "strong"}:
        _note_failure(failure_reasons, "草稿為空或改寫模式不支援")
        return None
    if len(content) > settings.writing_style_max_chars:
        logger.warning("草稿長度 %d 超過潤飾上限，拒絕", len(content))
        _note_failure(
            failure_reasons,
            f"草稿 {len(content)} 字超過潤飾上限 {settings.writing_style_max_chars} 字",
        )
        return None

    profile_text = profile_to_text(style_profile)
    examples = sample_voice_excerpts(sample_text, 6000) or "（沒有可用的舊文節錄）"
    max_out = min(32000, int(len(content) * 1.8) + 1200)

    async def call(prompt: str) -> str:
        result = await run_once(
            prompt,
            model=settings.writing_style_model,
            max_tokens=max_out,
            token_stats=token_stats,
            # 背景 job 也要單次上限：吊死的 claude.exe 不能佔著 job 跑到全域 1800s
            timeout_seconds=settings.writing_style_call_timeout_seconds,
        )
        return _clean_markdown_output(result)

    first = ""
    first_error: str | None = None
    try:
        first = await call(build_polish_prompt(profile_text, content, examples, mode, user_rules=user_rules))
    except Exception as exc:
        first_error = str(exc)
        logger.error("風格潤飾第一次呼叫失敗: %s", exc)

    # 強風格：聲音校對優先；它若弄壞保護項目，退回第一次改寫，別白燒一次重試
    candidates = []
    if mode == "strong" and first:
        try:
            reviewed = await call(
                build_voice_review_prompt(profile_text, examples, content, first, user_rules=user_rules)
            )
            if reviewed:
                candidates.append(reviewed)
        except Exception as exc:
            logger.error("強風格聲音校對失敗，改驗證第一次改寫: %s", exc)
    if first:
        candidates.append(first)

    # 走到重試的兩種路：呼叫失敗（沒有候選稿）或候選稿全沒過驗證。
    # issues 只在真的有候選稿時才有意義——呼叫失敗就別拿「輸出為空」去誤導重試
    issues: list[str] = []
    salvage: list[tuple[list[str], str]] = []  # 沒過驗證但可保留的成品，墊底用
    for index, candidate in enumerate(candidates):
        issues = validate_polished_draft(content, candidate)
        if not issues:
            if index > 0:
                logger.warning("聲音校對輸出未通過內容保護，退回第一次改寫")
            return candidate
        salvage.append((issues, candidate))

    if not candidates:
        _note_failure(failure_reasons, f"模型呼叫失敗：{first_error or '未知錯誤'}")
        logger.warning("風格潤飾第一次呼叫無產出，直接重試一次")
    else:
        _note_failure(failure_reasons, "內容保護未通過：" + "；".join(issues))
        logger.warning("風格潤飾未通過內容保護，重試一次：%s", "；".join(issues))
    retried = ""
    try:
        retried = await call(
            build_polish_prompt(
                profile_text, content, examples, mode,
                retry_issues=issues or None, user_rules=user_rules,
            )
        )
    except Exception as exc:
        logger.error("風格潤飾保護性重試失敗: %s", exc)
        _note_failure(failure_reasons, f"重試呼叫失敗：{exc}")
    if retried:
        retry_issues = validate_polished_draft(content, retried)
        if not retry_issues:
            return retried
        _note_failure(failure_reasons, "重試仍未通過內容保護：" + "；".join(retry_issues))
        # 重試稿是看過修正回饋寫的，通常保護項目最完整——同分時優先選它
        salvage.insert(0, (retry_issues, retried))

    # 永不丟棄：兩輪都沒有乾淨成品，挑問題最少的那份套用＋警告，
    # 空輸出與原樣吐回除外（沒東西可保留）。改寫前原文由呼叫端存版本備份。
    usable = [(iss, cand) for iss, cand in salvage if _salvageable(iss, cand)]
    if usable:
        best_issues, best = min(usable, key=lambda pair: len(pair[0]))
        if warnings is not None:
            warnings.extend(best_issues)
        logger.warning("風格潤飾未完全通過內容保護，仍套用成品（風險：%s）", "；".join(best_issues))
        return best
    logger.error("風格潤飾沒有任何可保留的成品，保留原文")
    return None
