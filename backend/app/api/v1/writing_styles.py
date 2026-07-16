import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete as sql_delete

from app.db.session import get_db
from app.models.writing_style import WritingStyle
from app.schemas.writing_style import (
    WritingStyleOut,
    WritingStyleCreate,
    WritingStyleUpdate,
    AddSampleIn,
)
from app.services.ai.writing_style_service import (
    extract_style_profile,
    compute_readiness,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _now() -> str:
    return datetime.utcnow().isoformat()


def _migrate_legacy_rules(style: WritingStyle) -> None:
    """把舊資料塞在 style_profile 裡的 user_rules 搬到獨立欄位。

    順手清掉「只剩 user_rules 的假畫像」：舊版把規則寫進 profile，會讓從沒訓練過的
    風格看起來已訓練（style_profile 變 truthy）。讀取時就地修正；之後任何一次
    commit 會把修正持久化，純讀取時修正只活在回應中，無副作用。
    """
    profile = style.style_profile if isinstance(style.style_profile, dict) else None
    if profile is None or "user_rules" not in profile:
        return
    legacy = profile.get("user_rules")
    if not style.user_rules and isinstance(legacy, list):
        cleaned = [str(rule).strip() for rule in legacy if str(rule).strip()]
        if cleaned:
            style.user_rules = cleaned
    rest = {key: value for key, value in profile.items() if key != "user_rules"}
    style.style_profile = rest or None


async def _get_or_404(db: AsyncSession, style_id: str) -> WritingStyle:
    result = await db.execute(select(WritingStyle).where(WritingStyle.id == style_id))
    style = result.scalar_one_or_none()
    if not style:
        raise HTTPException(status_code=404, detail="Writing style not found")
    _migrate_legacy_rules(style)
    return style


@router.get("", response_model=list[WritingStyleOut])
async def list_styles(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WritingStyle).order_by(WritingStyle.created_at.desc()))
    styles = list(result.scalars().all())
    for style in styles:
        _migrate_legacy_rules(style)
    return styles


@router.post("", response_model=WritingStyleOut)
async def create_style(payload: WritingStyleCreate, db: AsyncSession = Depends(get_db)):
    sample = (payload.sample_text or "").strip()
    style = WritingStyle(
        name=(payload.name or None),
        sample_text=sample or None,
        sample_char_count=len(sample),
        status="ready" if (payload.name or "").strip() else "draft",
    )
    db.add(style)
    await db.commit()
    await db.refresh(style)
    return style


@router.get("/{style_id}", response_model=WritingStyleOut)
async def get_style(style_id: str, db: AsyncSession = Depends(get_db)):
    return await _get_or_404(db, style_id)


@router.patch("/{style_id}", response_model=WritingStyleOut)
async def update_style(style_id: str, payload: WritingStyleUpdate, db: AsyncSession = Depends(get_db)):
    style = await _get_or_404(db, style_id)
    if payload.name is not None:
        name = payload.name.strip()
        style.name = name or None
        if name:
            style.status = "ready"
    if payload.sample_text is not None:
        sample = payload.sample_text.strip()
        style.sample_text = sample or None
        style.sample_char_count = len(sample)
        # 樣本整批換掉，舊畫像作廢，等使用者重新訓練
        style.style_profile = None
        style.readiness = 0.0
        style.readiness_note = None
    if payload.user_rules is not None:
        # 獨立欄位，不碰 style_profile：未訓練的風格不會因此被誤標成已訓練
        style.user_rules = [rule.strip() for rule in payload.user_rules if rule.strip()]
    style.updated_at = _now()
    await db.commit()
    await db.refresh(style)
    return style


@router.post("/{style_id}/samples", response_model=WritingStyleOut)
async def add_sample(style_id: str, payload: AddSampleIn, db: AsyncSession = Depends(get_db)):
    """追加一段樣本文字（累加到既有樣本後，以分隔線串接）。"""
    style = await _get_or_404(db, style_id)
    addition = (payload.text or "").strip()
    if not addition:
        raise HTTPException(status_code=400, detail="樣本文字不可為空")
    existing = (style.sample_text or "").strip()
    combined = f"{existing}\n\n---\n\n{addition}" if existing else addition
    style.sample_text = combined
    style.sample_char_count = len(combined)
    style.updated_at = _now()
    await db.commit()
    await db.refresh(style)
    return style


@router.post("/{style_id}/train", response_model=WritingStyleOut)
async def train_style(style_id: str, db: AsyncSession = Depends(get_db)):
    """讀當前樣本 → 萃取風格畫像 → 更新進度。同步等待 LLM（前端顯示 loading）。"""
    style = await _get_or_404(db, style_id)
    sample = (style.sample_text or "").strip()
    if len(sample) < 50:
        raise HTTPException(status_code=400, detail="樣本太短，至少提供 50 字再訓練")

    token_stats: dict = {}
    profile = await extract_style_profile(sample, token_stats=token_stats)
    if not profile:
        raise HTTPException(status_code=502, detail="風格萃取失敗，請稍後再試")

    # 固定規則存獨立欄位（user_rules），畫像裡不留模型臆測的規則。
    profile.pop("user_rules", None)

    confidence = profile.get("confidence", 0)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 0.0

    style.style_profile = profile
    style.readiness = compute_readiness(style.sample_char_count, confidence)
    style.readiness_note = str(profile.get("missing") or "").strip() or None
    style.updated_at = _now()
    await db.commit()
    await db.refresh(style)
    logger.info(
        "風格訓練完成：id=%s readiness=%.0f%% chars=%d conf=%.0f",
        style.id[:8], style.readiness, style.sample_char_count, confidence,
    )
    return style


@router.delete("/{style_id}", status_code=204)
async def delete_style(style_id: str, db: AsyncSession = Depends(get_db)):
    await _get_or_404(db, style_id)
    await db.execute(sql_delete(WritingStyle).where(WritingStyle.id == style_id))
    await db.commit()
