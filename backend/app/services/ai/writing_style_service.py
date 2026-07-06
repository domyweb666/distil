"""風格潤稿核心邏輯：萃取風格畫像、計算進度、用風格改寫草稿。

沒有真正的模型訓練。「訓練」= 讓 Claude 讀樣本產出結構化風格畫像；「進度」=
樣本量分數與 Claude 對特徵鮮明度信心的加權平均。所有 LLM 呼叫走 run_once 統一入口。
"""
import json
import logging
import re

from app.config import settings
from app.services.ai.claude_code_client import run_once
from app.services.ai.writing_style_prompts import (
    STYLE_EXTRACTION_PROMPT,
    build_polish_prompt,
)

logger = logging.getLogger(__name__)


def _parse_json_object(text: str) -> dict | None:
    """從 LLM 回應中抽出第一個 JSON 物件，容忍 ```json 圍欄與前後雜訊。"""
    if not text:
        return None
    t = text.strip()
    # 去掉 markdown code fence
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        pass
    # 退而求其次：抓第一個 { 到最後一個 }
    start = t.find("{")
    end = t.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(t[start:end + 1])
        except Exception:
            return None
    return None


def compute_readiness(sample_char_count: int, confidence: float) -> float:
    """綜合進度 0–100 = 0.5 × 樣本量分 + 0.5 × Claude 信心分。

    樣本量分 = min(100, 字數 / 目標字數 × 100)，目標字數見 config。
    """
    target = max(1, settings.writing_style_target_chars)
    quantity = min(100.0, sample_char_count / target * 100.0)
    conf = max(0.0, min(100.0, float(confidence or 0.0)))
    return round(0.5 * quantity + 0.5 * conf, 1)


def profile_to_text(profile: dict) -> str:
    """把風格畫像 dict 攤平成給潤飾 prompt 用的可讀文字。"""
    if not profile:
        return "（尚無風格畫像）"
    label = {
        "tone": "語氣",
        "sentence_style": "句式",
        "vocabulary": "招牌用詞",
        "punctuation_habits": "標點習慣",
        "opening_habits": "開頭習慣",
        "ending_habits": "收尾習慣",
        "signature_moves": "招牌手法",
        "person_and_stance": "人稱與立場",
    }
    lines: list[str] = []
    for key, zh in label.items():
        val = profile.get(key)
        if not val:
            continue
        if isinstance(val, list):
            val = "、".join(str(v) for v in val)
        lines.append(f"- {zh}：{val}")
    return "\n".join(lines) if lines else "（風格畫像為空）"


async def extract_style_profile(
    sample_text: str,
    token_stats: dict | None = None,
) -> dict | None:
    """讀樣本產出風格畫像 dict（含 confidence、missing）。失敗回 None。"""
    sample = (sample_text or "").strip()
    if not sample:
        return None
    cap = settings.writing_style_max_chars
    if len(sample) > cap:
        sample = sample[:cap]

    prompt = STYLE_EXTRACTION_PROMPT.replace("{sample_text}", sample)
    try:
        raw = await run_once(
            prompt,
            model=settings.writing_style_model,
            max_tokens=2000,
            token_stats=token_stats,
        )
    except Exception as exc:
        logger.error("風格萃取 LLM 呼叫失敗: %s", exc)
        return None

    profile = _parse_json_object(raw)
    if not isinstance(profile, dict):
        logger.error("風格萃取回傳非 JSON: %r", (raw or "")[:200])
        return None
    return profile


async def polish_draft(
    style_profile: dict,
    draft_content: str,
    token_stats: dict | None = None,
) -> str | None:
    """用目標風格改寫草稿，回傳改寫後 Markdown。失敗回 None。"""
    content = (draft_content or "").strip()
    if not content:
        return None
    cap = settings.writing_style_max_chars
    if len(content) > cap:
        # 潤飾不該截掉使用者內容；超長就拒絕，讓上層回明確錯誤
        logger.warning("草稿長度 %d 超過潤飾上限 %d，拒絕", len(content), cap)
        return None

    prompt = build_polish_prompt(profile_to_text(style_profile), content)
    # 輸出上限跟著草稿長度動態放大（繁中約 1 字 ≥ 1 token，抓 1.8 倍留餘裕）
    max_out = min(32000, int(len(content) * 1.8) + 1200)
    # 整篇重寫應與原文長度相當；回傳明顯過短多半是模型只回了一句致意/被中途截掉，
    # 視為失敗並重試一次，拉高實際複寫成功率（潤飾成功率低的主因之一）。
    min_len = max(40, int(len(content) * 0.5))

    last_reason = "未知"
    for attempt in range(2):
        try:
            out = await run_once(
                prompt,
                model=settings.writing_style_model,
                max_tokens=max_out,
                token_stats=token_stats,
            )
        except Exception as exc:
            last_reason = f"LLM 呼叫失敗：{exc}"
            logger.error("風格潤飾 LLM 呼叫失敗（第 %d 次）: %s", attempt + 1, exc)
            continue

        out = (out or "").strip()
        # 保險：若模型仍用 code fence 包住整篇，剝掉
        out = re.sub(r"^```(?:markdown)?\s*", "", out)
        out = re.sub(r"\s*```$", "", out)
        out = out.strip()

        if len(out) >= min_len:
            return out
        last_reason = f"回傳過短（{len(out)} 字 < 門檻 {min_len}）"
        logger.warning(
            "風格潤飾回傳過短（第 %d 次）：out=%d chars, 原文=%d chars，%s",
            attempt + 1, len(out), len(content),
            "重試" if attempt == 0 else "放棄",
        )

    logger.error("風格潤飾最終失敗：%s", last_reason)
    return None
