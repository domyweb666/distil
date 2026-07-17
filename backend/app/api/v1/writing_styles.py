import asyncio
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


# ── 風格訓練背景 job ─────────────────────────────────────
# 早期版本在 request 內同步訓練、後端 100s 就放棄：實測 2 萬字樣本的萃取
# 要跑約 150s（2026-07-17），額度滿了也永遠 502。改為入列即回 + SSE 通知
# （style_train_done / style_train_failed），前端另可輪詢 job 兜底。
# 註冊表純記憶體、重啟歸零——同 drafts.py 的潤飾 job 模式。

_TRAIN_JOBS: dict[str, dict] = {}
_MAX_TRAIN_JOBS = 20


def _create_train_job(style_id: str) -> str:
    import uuid

    job_id = uuid.uuid4().hex
    _TRAIN_JOBS[job_id] = {
        "status": "running",
        "style_id": style_id,
        "readiness": None,
        "error": None,
        "created_at": _now(),
    }
    while len(_TRAIN_JOBS) > _MAX_TRAIN_JOBS:
        _TRAIN_JOBS.pop(next(iter(_TRAIN_JOBS)))
    return job_id


def _train_job_running_for(style_id: str) -> bool:
    return any(
        job["style_id"] == style_id and job["status"] == "running"
        for job in _TRAIN_JOBS.values()
    )


def _usage_limit_message(exc: Exception) -> str:
    """把額度例外翻成使用者看得懂的話（含恢復時間，若有）。"""
    detail = str(exc).strip()
    return detail or "Claude 額度已達上限，等額度重置後再按一次「儲存並訓練」"


async def _run_train_job(job_id: str, style_id: str, sample: str) -> None:
    """背景訓練一個風格。所有例外收斂成 job 狀態 + SSE 事件，不往外拋。"""
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.notifications import notification_manager

    error_message: str | None = None
    done_payload: dict | None = None
    try:
        token_stats: dict = {}
        profile = await extract_style_profile(sample, token_stats=token_stats)
        if not profile:
            error_message = "風格萃取失敗（模型回應無法解析），請再試一次"
        else:
            # 固定規則存獨立欄位（user_rules），畫像裡不留模型臆測的規則。
            profile.pop("user_rules", None)
            confidence = profile.get("confidence", 0)
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                confidence = 0.0

            async with AsyncSessionLocal() as db:
                result = await db.execute(select(WritingStyle).where(WritingStyle.id == style_id))
                style = result.scalar_one_or_none()
                if not style:
                    raise RuntimeError("風格在訓練期間被刪除")
                # 訓練期間樣本若被改過，畫像對不上新樣本，寧可作廢也不寫髒資料
                if (style.sample_text or "").strip() != sample:
                    error_message = "樣本在訓練期間被修改過，這次結果未套用，請再訓練一次"
                else:
                    style.style_profile = profile
                    style.readiness = compute_readiness(style.sample_char_count, confidence)
                    style.readiness_note = str(profile.get("missing") or "").strip() or None
                    style.updated_at = _now()
                    await db.commit()
                    done_payload = {
                        "type": "style_train_done",
                        "job_id": job_id,
                        "style_id": style_id,
                        "style_name": style.name or "未命名風格",
                        "readiness": style.readiness,
                    }
                    logger.info(
                        "風格訓練完成：id=%s readiness=%.0f%% chars=%d conf=%.0f",
                        style_id[:8], style.readiness, style.sample_char_count, confidence,
                    )
    except ClaudeUsageLimitError as exc:
        error_message = _usage_limit_message(exc)
    except Exception as exc:  # noqa: BLE001 — 背景 task 例外沒人接，必須自己收斂
        logger.error("風格訓練背景 job 失敗：style=%s: %s", style_id[:8], exc, exc_info=True)
        error_message = f"風格訓練失敗：{exc}"

    job = _TRAIN_JOBS.get(job_id)
    if done_payload:
        if job is not None:
            job.update(status="done", readiness=done_payload["readiness"])
        await notification_manager.broadcast(done_payload)
    else:
        if job is not None:
            job.update(status="failed", error=error_message)
        await notification_manager.broadcast({
            "type": "style_train_failed",
            "job_id": job_id,
            "style_id": style_id,
            "message": error_message or "風格訓練失敗",
        })


@router.post("/{style_id}/train", status_code=202)
async def train_style(style_id: str, db: AsyncSession = Depends(get_db)):
    """讀當前樣本 → 背景萃取風格畫像 → SSE 通知結果。

    入列即回：萃取一次要跑 2–3 分鐘（2 萬字樣本），不能讓前端同步等。
    """
    style = await _get_or_404(db, style_id)
    sample = (style.sample_text or "").strip()
    if len(sample) < 50:
        raise HTTPException(status_code=400, detail="樣本太短，至少提供 50 字再訓練")
    if _train_job_running_for(style_id):
        raise HTTPException(status_code=409, detail="這個風格已經在訓練中，等它完成再試")

    job_id = _create_train_job(style_id)
    asyncio.create_task(
        _run_train_job(job_id, style_id, sample),
        name=f"style-train-{job_id}",
    )
    return {"job_id": job_id, "style_id": style_id}


@router.get("/train/jobs/{job_id}")
async def train_job_status(job_id: str):
    """SSE 斷線時的兜底：查背景訓練 job 狀態。"""
    job = _TRAIN_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到這個訓練任務（後端可能已重啟）")
    return dict(job)


@router.delete("/{style_id}", status_code=204)
async def delete_style(style_id: str, db: AsyncSession = Depends(get_db)):
    await _get_or_404(db, style_id)
    await db.execute(sql_delete(WritingStyle).where(WritingStyle.id == style_id))
    await db.commit()
