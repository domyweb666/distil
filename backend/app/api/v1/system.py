"""系統狀態燈：一個 endpoint 回答「系統現在健不健康、卡在哪、怎麼救」。

前端 Sidebar 的狀態燈輪詢 GET /status；黃燈時顯示原因與「恢復」按鈕，
按鈕打 POST /resume 一次解除所有可自救的暫停狀態。
紅燈（backend 完全沒回應）由前端 fetch 失敗自行判定，不經過這裡。
"""
import asyncio
import logging

from fastapi import APIRouter
from sqlalchemy import func, select

from app.workers import analysis_circuit

logger = logging.getLogger(__name__)

router = APIRouter()


async def _queue_counts() -> dict:
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note

    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Note.status, func.count()).group_by(Note.status)
            )
        ).all()
    counts = {status: n for status, n in rows}
    return {
        "pending": counts.get("pending", 0),
        "processing": counts.get("processing", 0),
        "linking_pending": counts.get("linking_pending", 0),
        "ready": counts.get("ready", 0),
        "error": counts.get("error", 0),
    }


@router.get("/status")
async def system_status():
    from app import config as app_config
    from app.config import ai_backend_available, settings
    from app.services.ai import embedder

    reasons: list[dict] = []

    if app_config.sync_hold:
        reasons.append({
            "code": "sync_waiting",
            "message": "另一台電腦有比較新的筆記庫，背景分析先等你決定要不要載入（設定頁的「多台電腦同步」）",
            "recoverable": True,
        })
    elif settings.processing_paused:
        reasons.append({
            "code": "processing_paused",
            "message": "背景處理已暫停（processing_paused 旗標開啟），筆記不會被分析",
            "recoverable": True,
        })
    if analysis_circuit.is_open():
        remaining = int(analysis_circuit.seconds_remaining())
        reasons.append({
            "code": "circuit_open",
            "message": f"AI 分析暫停中（連續 API 錯誤觸發熔斷，約 {max(1, remaining // 60)} 分鐘後自動恢復）。請檢查模型 ID、金鑰與額度",
            "recoverable": True,
        })
    # 沒填金鑰與填了但失效要分開報：前者要使用者去設定頁補（引導卡負責），
    # 後者才是「按恢復鍵可能救得回來」的暫時狀態。混成一碼的話引導卡認不出來。
    from app.services.ai import local_embedder
    if settings.embedding_provider == "local" and not local_embedder.is_installed():
        reasons.append({
            "code": "no_embedding_model",
            "message": "本機語意模型還沒下載：筆記連結、主題叢集、草稿生成與語意搜尋都不會運作",
            "recoverable": False,
        })
    elif settings.embedding_provider == "openai" and not settings.openai_api_key:
        reasons.append({
            "code": "no_embedding_key",
            "message": "尚未設定 OpenAI API key：筆記連結、主題叢集、草稿生成與語意搜尋都不會運作（也可以到設定頁改用免金鑰的本機模型）",
            "recoverable": False,
        })
    elif embedder.embedding_service_paused():
        reasons.append({
            "code": "embedding_paused",
            "message": f"筆記連結已暫停：{embedder.embedding_pause_reason() or '語意引擎停用'}",
            "recoverable": True,
        })
    if not ai_backend_available():
        reasons.append({
            "code": "no_ai_backend",
            "message": "尚未設定 AI 引擎（缺 API 金鑰），筆記會排隊等待",
            "recoverable": False,
        })

    return {
        "level": "warn" if reasons else "ok",
        "reasons": reasons,
        "queue": await _queue_counts(),
    }


@router.get("/env")
async def system_env():
    """環境自檢（桌面版首次啟動的引導頁用）：AI 引擎與金鑰是否就緒。"""
    from app.config import (
        ai_backend_available, claude_code_available, codex_cli_available, settings,
    )

    return {
        "ai_mode": settings.ai_mode,
        "claude_cli": claude_code_available(),
        "codex_cli": codex_cli_available(),
        "openai_key": bool(settings.openai_api_key),
        "ai_ready": ai_backend_available(),
    }


@router.post("/resume")
async def system_resume():
    """一鍵恢復：解除 processing_paused、熔斷、embedding 暫停。"""
    from app.config import load_config, update_config

    cfg = load_config()
    cleared: list[str] = []

    if cfg.get("processing_paused"):
        await asyncio.to_thread(update_config, processing_paused=False)
        cleared.append("processing_paused")

    from app import config as app_config
    if app_config.sync_hold:
        from app.services import library_sync
        await library_sync.dismiss()
        cleared.append("sync_waiting")

    if analysis_circuit.is_open():
        analysis_circuit.reset()
        cleared.append("circuit_open")

    from app.services.ai import embedder
    # 只清「呼叫失敗被停用」；缺金鑰造成的暫停 reset 不掉（要去設定頁填），
    # 否則這裡會回報清除成功但狀態燈馬上又亮起來。
    if embedder.embedding_paused_by_error():
        embedder.reset()
        cleared.append("embedding_paused")

    logger.info("System resume: cleared=%s", cleared or "nothing")
    return {"cleared": cleared, "status": await system_status()}
