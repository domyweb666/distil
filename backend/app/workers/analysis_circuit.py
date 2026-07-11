"""
Stage 1（Claude 分析）全域熔斷：連續遇到「設定／帳務／模型」類錯誤時暫停佇列，
避免成千上萬筆筆記在同一個根因下全部標成 error。
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# 連續幾次「致命」錯誤後開啟熔斷
_FAILURE_STREAK_THRESHOLD = 2
# 熔斷期間（秒）— 期間內不再從佇列取新筆記、立即 enqueue 的任務會將 processing 退回 pending
_PAUSE_SECONDS = 600

_streak = 0
_open_until_monotonic = 0.0


def _msg(exc: BaseException) -> str:
    return str(exc).lower()


def is_fatal_api_error(exc: BaseException) -> bool:
    """應暫停整條分析線的錯誤（非單筆內容問題）。"""
    m = _msg(exc)
    # 訂閱用量耗盡（ClaudeUsageLimitError 訊息「用量已達上限」）與帶空格的 rate limit：
    # 過去只認 429/rate_limit 底線寫法，這串全 miss → 熔斷不開、streak 被歸零，
    # 5 個 worker 把整條 pending 佇列逐筆標成 error（2026-07-11 修）。
    if any(k in m for k in ("用量已達上限", "out of extra usage", "usage limit", "usage_limit")):
        return True
    if "404" in m and ("model" in m or "not_found" in m):
        return True
    if "401" in m or "authentication" in m or "invalid x-api-key" in m:
        return True
    if "403" in m and ("forbidden" in m or "not allowed" in m):
        return True
    if "402" in m or "credit balance" in m or "too low" in m:
        return True
    if "429" in m or "rate_limit" in m or "rate limit" in m:
        return True
    return False


def record_failure(exc: BaseException) -> None:
    global _streak, _open_until_monotonic
    if not is_fatal_api_error(exc):
        _streak = 0
        return
    _streak += 1
    if _streak >= _FAILURE_STREAK_THRESHOLD:
        _open_until_monotonic = time.monotonic() + _PAUSE_SECONDS
        if _streak == _FAILURE_STREAK_THRESHOLD:
            logger.error(
                "分析佇列已暫停約 %d 分鐘（連續致命 API 錯誤）。請檢查設定內模型 ID、金鑰與額度。最後錯誤：%s",
                _PAUSE_SECONDS // 60,
                exc,
            )


def record_success() -> None:
    global _streak
    _streak = 0


def reset() -> None:
    """手動解除熔斷（系統狀態頁的「恢復」按鈕用）。"""
    global _streak, _open_until_monotonic
    _streak = 0
    _open_until_monotonic = 0.0


def is_open() -> bool:
    return time.monotonic() < _open_until_monotonic


def seconds_remaining() -> float:
    return max(0.0, _open_until_monotonic - time.monotonic())
