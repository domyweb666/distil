import asyncio
import logging
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.config import load_config, save_config, settings

logger = logging.getLogger(__name__)

router = APIRouter()

# 追蹤重建進度
_rebuild_status = {"running": False, "total": 0, "done": 0, "error": ""}


class SettingsPayload(BaseModel):
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    data_dir: str = ""
    article_threshold: float = 150.0
    min_cluster_notes_for_draft: int | None = None
    connection_similarity_threshold: float = 0.60
    cluster_assignment_threshold: float = 0.65
    max_connections_per_note: int | None = None
    skip_connector_llm_verification: bool | None = None
    draft_max_chars_per_note: int | None = None
    draft_small_cluster_model: str | None = None
    draft_small_cluster_threshold: int | None = None
    chat_model: str | None = None
    ai_mode: str = "claude_code"  # "claude_code" | "api"
    api_protocol: str | None = None  # "openai" | "anthropic"
    api_base_url: str | None = None
    api_model: str | None = None


class SettingsResponse(BaseModel):
    anthropic_api_key_set: bool
    openai_api_key_set: bool
    data_dir: str
    article_threshold: float
    min_cluster_notes_for_draft: int
    connection_similarity_threshold: float
    cluster_assignment_threshold: float
    max_connections_per_note: int
    skip_connector_llm_verification: bool
    draft_max_chars_per_note: int
    draft_small_cluster_model: str
    draft_small_cluster_threshold: int
    anthropic_key_preview: str
    openai_key_preview: str
    # 目前實際使用的模型（可由 ~/.ainote/config.json 覆寫）
    analyzer_model: str = ""
    connector_model: str = ""
    draft_model: str = ""
    chat_model: str = ""
    embedding_model: str = ""
    ai_mode: str = "claude_code"  # "claude_code" | "api"
    api_protocol: str = "openai"
    api_base_url: str = ""
    api_model: str = ""


@router.get("", response_model=SettingsResponse)
async def get_settings():
    cfg = load_config()
    ak = settings.anthropic_api_key
    ok = settings.openai_api_key
    return SettingsResponse(
        anthropic_api_key_set=bool(ak),
        openai_api_key_set=bool(ok),
        data_dir=settings.data_dir,
        article_threshold=float(cfg.get("article_threshold", 150)),
        min_cluster_notes_for_draft=int(cfg.get("min_cluster_notes_for_draft", 2)),
        connection_similarity_threshold=float(cfg.get("connection_similarity_threshold", 0.60)),
        cluster_assignment_threshold=float(cfg.get("cluster_assignment_threshold", 0.65)),
        max_connections_per_note=settings.max_connections_per_note,
        skip_connector_llm_verification=settings.skip_connector_llm_verification,
        draft_max_chars_per_note=settings.draft_max_chars_per_note,
        draft_small_cluster_model=settings.draft_small_cluster_model,
        draft_small_cluster_threshold=settings.draft_small_cluster_threshold,
        anthropic_key_preview=_mask(ak),
        openai_key_preview=_mask(ok),
        analyzer_model=settings.analyzer_model,
        connector_model=settings.connector_model,
        draft_model=settings.draft_model,
        chat_model=settings.chat_model,
        embedding_model="text-embedding-3-small",
        ai_mode=cfg.get("ai_mode", "claude_code"),
        api_protocol=settings.api_protocol,
        api_base_url=settings.api_base_url,
        api_model=settings.api_model,
    )


@router.post("", response_model=SettingsResponse)
async def update_settings(payload: SettingsPayload):
    cfg = load_config()

    if payload.anthropic_api_key:
        cfg["anthropic_api_key"] = payload.anthropic_api_key
    if payload.openai_api_key:
        cfg["openai_api_key"] = payload.openai_api_key

    # Validate custom data dir if provided
    if payload.data_dir:
        p = Path(payload.data_dir)
        try:
            p.mkdir(parents=True, exist_ok=True)
            cfg["data_dir"] = str(p)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"無效的資料夾路徑：{e}")
    elif payload.data_dir == "":
        # Empty string = reset to default (remove key)
        cfg.pop("data_dir", None)

    cfg["article_threshold"] = payload.article_threshold
    if payload.min_cluster_notes_for_draft is not None:
        cfg["min_cluster_notes_for_draft"] = max(1, min(500, int(payload.min_cluster_notes_for_draft)))
    cfg["connection_similarity_threshold"] = max(0.35, min(0.98, float(payload.connection_similarity_threshold)))
    cfg["cluster_assignment_threshold"] = max(0.35, min(0.98, float(payload.cluster_assignment_threshold)))
    if payload.max_connections_per_note is not None:
        cfg["max_connections_per_note"] = max(1, min(20, int(payload.max_connections_per_note)))
    if payload.skip_connector_llm_verification is not None:
        cfg["skip_connector_llm_verification"] = bool(payload.skip_connector_llm_verification)
    if payload.draft_max_chars_per_note is not None:
        cfg["draft_max_chars_per_note"] = max(500, min(20_000, int(payload.draft_max_chars_per_note)))
    if payload.draft_small_cluster_model is not None:
        v = payload.draft_small_cluster_model.strip()
        if v:
            cfg["draft_small_cluster_model"] = v
        else:
            cfg.pop("draft_small_cluster_model", None)
    if payload.draft_small_cluster_threshold is not None:
        cfg["draft_small_cluster_threshold"] = max(0, min(500, int(payload.draft_small_cluster_threshold)))
    if payload.chat_model is not None:
        v = payload.chat_model.strip()
        if v:
            cfg["chat_model"] = v
        else:
            cfg.pop("chat_model", None)
    if payload.ai_mode in ("claude_code", "api"):
        cfg["ai_mode"] = payload.ai_mode
    if payload.api_protocol in ("openai", "anthropic"):
        cfg["api_protocol"] = payload.api_protocol
    if payload.api_base_url is not None:
        v = payload.api_base_url.strip()
        if v:
            cfg["api_base_url"] = v
        else:
            cfg.pop("api_base_url", None)
    if payload.api_model is not None:
        v = payload.api_model.strip()
        if v:
            cfg["api_model"] = v
        else:
            cfg.pop("api_model", None)

    # 避免同步寫檔阻塞事件迴圈，導致其他請求與此回應一起卡住
    await asyncio.to_thread(save_config, cfg)

    # 重置 OpenAI client（讓新 key 生效）
    if payload.openai_api_key:
        from app.services.ai.embedder import reset as reset_embedder
        reset_embedder()

    ak = cfg.get("anthropic_api_key", "")
    ok = cfg.get("openai_api_key", "")
    return SettingsResponse(
        anthropic_api_key_set=bool(ak),
        openai_api_key_set=bool(ok),
        data_dir=settings.data_dir,
        article_threshold=cfg["article_threshold"],
        min_cluster_notes_for_draft=int(cfg.get("min_cluster_notes_for_draft", 2)),
        connection_similarity_threshold=float(cfg.get("connection_similarity_threshold", 0.60)),
        cluster_assignment_threshold=float(cfg.get("cluster_assignment_threshold", 0.65)),
        max_connections_per_note=settings.max_connections_per_note,
        skip_connector_llm_verification=settings.skip_connector_llm_verification,
        draft_max_chars_per_note=settings.draft_max_chars_per_note,
        draft_small_cluster_model=settings.draft_small_cluster_model,
        draft_small_cluster_threshold=settings.draft_small_cluster_threshold,
        anthropic_key_preview=_mask(ak),
        openai_key_preview=_mask(ok),
        analyzer_model=settings.analyzer_model,
        connector_model=settings.connector_model,
        draft_model=settings.draft_model,
        chat_model=settings.chat_model,
        embedding_model="text-embedding-3-small",
        ai_mode=cfg.get("ai_mode", "claude_code"),
        api_protocol=settings.api_protocol,
        api_base_url=settings.api_base_url,
        api_model=settings.api_model,
    )


@router.post("/rebuild-embeddings")
async def rebuild_embeddings():
    """重建所有筆記的 embedding（用增強後的 標題+摘要+原文）"""
    if _rebuild_status["running"]:
        return {"status": "already_running", **_rebuild_status}

    asyncio.create_task(_do_rebuild_embeddings())
    return {"status": "started"}


@router.get("/rebuild-embeddings/status")
async def rebuild_embeddings_status():
    return _rebuild_status


async def _do_rebuild_embeddings():
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from app.services.ai.embedder import generate_embedding
    from app.services.notifications import notification_manager
    from sqlalchemy import select, func
    import json

    _rebuild_status.update(running=True, total=0, done=0, error="")

    try:
        async with AsyncSessionLocal() as db:
            count_result = await db.execute(
                select(func.count()).select_from(Note).where(Note.status == "ready")
            )
            _rebuild_status["total"] = count_result.scalar() or 0

        # 分批處理，每批 50 筆
        batch_size = 50
        offset = 0

        while True:
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(Note)
                    .where(Note.status == "ready")
                    .order_by(Note.created_at)
                    .offset(offset)
                    .limit(batch_size)
                )
                notes = result.scalars().all()
                if not notes:
                    break

                for note in notes:
                    parts = []
                    if note.title:
                        parts.append(note.title)
                    if note.summary:
                        parts.append(note.summary)
                    parts.append(note.processed_text or note.raw_content)
                    enriched_text = "\n".join(parts)

                    embedding = await generate_embedding(enriched_text)
                    if embedding:
                        note.embedding = embedding

                    _rebuild_status["done"] += 1

                await db.commit()

            offset += batch_size
            await asyncio.sleep(0.1)  # 讓出控制權

        _rebuild_status["running"] = False
        logger.info(f"Embedding rebuild complete: {_rebuild_status['done']}/{_rebuild_status['total']}")

        await notification_manager.broadcast({
            "type": "processing_complete",
            "message": f"向量重建完成：已更新 {_rebuild_status['done']} 篇筆記",
        })

    except Exception as exc:
        _rebuild_status["running"] = False
        _rebuild_status["error"] = str(exc)
        logger.error(f"Embedding rebuild failed: {exc}")


@router.get("/token-stats")
async def get_token_stats():
    """Return token usage stats accumulated since server start."""
    from app.services.token_tracker import token_tracker
    return token_tracker.snapshot()


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••••••"
    return key[:6] + "••••••••" + key[-4:]
