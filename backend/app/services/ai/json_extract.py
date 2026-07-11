"""LLM 回應的 JSON 擷取共用工具。

過去 analyzer / connector / writing_style_service 各有一份 find("{")+rfind("}")
的手刻實作，容錯不一致（2026-07-11 收斂）。先直接 parse，失敗再退回抓第一個
open_ch 到最後一個 close_ch。全部失敗回 None，由呼叫端決定 fallback。
"""
from __future__ import annotations

import json
from typing import Any


def extract_json(raw: str | None, kind: str = "object") -> Any | None:
    """從 LLM 回應抓出 JSON。kind="object" 找 {}，kind="array" 找 []。失敗回 None。"""
    if not raw:
        return None
    text = raw.strip()
    # 先試整段直接 parse（回應本身就是乾淨 JSON 的常見情形）
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass
    open_ch, close_ch = ("[", "]") if kind == "array" else ("{", "}")
    start = text.find(open_ch)
    end = text.rfind(close_ch) + 1
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end])
    except (json.JSONDecodeError, ValueError):
        return None
