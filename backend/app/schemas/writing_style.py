from typing import Literal

from pydantic import BaseModel


class WritingStyleOut(BaseModel):
    id: str
    name: str | None
    sample_text: str | None = None
    sample_char_count: int = 0
    style_profile: dict | None = None
    user_rules: list[str] | None = None
    readiness: float = 0.0
    readiness_note: str | None = None
    status: str = "draft"
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class WritingStyleCreate(BaseModel):
    """建立一個新風格；可同時附上初始樣本文字。"""
    name: str | None = None
    sample_text: str | None = None


class WritingStyleUpdate(BaseModel):
    """更新風格：命名，或整批覆寫樣本文字。"""
    name: str | None = None
    sample_text: str | None = None
    user_rules: list[str] | None = None


class AddSampleIn(BaseModel):
    """追加一段樣本文字（累加到既有樣本後）。"""
    text: str


class ApplyStyleIn(BaseModel):
    style_id: str
    # UI 已只提供強風格（2026-07-17 使用者拍板）；faithful 保留為 API 相容選項
    mode: Literal["faithful", "strong"] = "strong"
