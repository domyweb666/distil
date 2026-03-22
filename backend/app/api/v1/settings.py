import logging
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.config import load_config, save_config, settings

logger = logging.getLogger(__name__)

router = APIRouter()


class SettingsPayload(BaseModel):
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    data_dir: str = ""
    article_threshold: float = 150.0
    connection_similarity_threshold: float = 0.72
    cluster_assignment_threshold: float = 0.65


class SettingsResponse(BaseModel):
    anthropic_api_key_set: bool
    openai_api_key_set: bool
    data_dir: str
    article_threshold: float
    connection_similarity_threshold: float
    cluster_assignment_threshold: float
    anthropic_key_preview: str
    openai_key_preview: str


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
        connection_similarity_threshold=float(cfg.get("connection_similarity_threshold", 0.72)),
        cluster_assignment_threshold=float(cfg.get("cluster_assignment_threshold", 0.65)),
        anthropic_key_preview=_mask(ak),
        openai_key_preview=_mask(ok),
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
    cfg["connection_similarity_threshold"] = payload.connection_similarity_threshold
    cfg["cluster_assignment_threshold"] = payload.cluster_assignment_threshold

    save_config(cfg)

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
        connection_similarity_threshold=cfg["connection_similarity_threshold"],
        cluster_assignment_threshold=cfg["cluster_assignment_threshold"],
        anthropic_key_preview=_mask(ak),
        openai_key_preview=_mask(ok),
    )


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••••••"
    return key[:6] + "••••••••" + key[-4:]
