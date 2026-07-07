import asyncio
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
    min_cluster_notes_for_draft: int | None = None
    connection_similarity_threshold: float = 0.60
    cluster_assignment_threshold: float = 0.65
    max_connections_per_note: int | None = None
    skip_connector_llm_verification: bool | None = None
    draft_max_chars_per_note: int | None = None
    draft_word_target_min: int | None = None
    draft_word_target_max: int | None = None
    draft_generation_concurrency: int | None = None
    draft_article_batch: int | None = None
    draft_analysis_batch: int | None = None
    draft_small_cluster_model: str | None = None
    draft_small_cluster_threshold: int | None = None
    chat_model: str | None = None
    ai_mode: str = "claude_code"  # "claude_code" | "api"
    api_protocol: str | None = None  # "openai" | "anthropic"
    api_base_url: str | None = None
    api_model: str | None = None
    api_advanced: bool | None = None  # 進階模式：低/中/高分別指定模型
    api_model_low: str | None = None
    api_model_mid: str | None = None
    api_model_high: str | None = None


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
    draft_word_target_min: int
    draft_word_target_max: int
    draft_generation_concurrency: int
    draft_article_batch: int
    draft_analysis_batch: int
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
    api_advanced: bool = False
    api_model_low: str = ""
    api_model_mid: str = ""
    api_model_high: str = ""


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
        draft_word_target_min=settings.draft_word_target_min,
        draft_word_target_max=settings.draft_word_target_max,
        draft_generation_concurrency=settings.draft_generation_concurrency,
        draft_article_batch=settings.draft_article_batch,
        draft_analysis_batch=settings.draft_analysis_batch,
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
        api_advanced=settings.api_advanced,
        api_model_low=settings.api_model_low,
        api_model_mid=settings.api_model_mid,
        api_model_high=settings.api_model_high,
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
    if payload.draft_word_target_min is not None:
        cfg["draft_word_target_min"] = max(500, min(20_000, int(payload.draft_word_target_min)))
    if payload.draft_word_target_max is not None:
        _lo = int(cfg.get("draft_word_target_min", 3000))
        cfg["draft_word_target_max"] = max(_lo, min(20_000, int(payload.draft_word_target_max)))
    if payload.draft_generation_concurrency is not None:
        cfg["draft_generation_concurrency"] = max(1, min(8, int(payload.draft_generation_concurrency)))
    if payload.draft_article_batch is not None:
        cfg["draft_article_batch"] = max(1, min(20, int(payload.draft_article_batch)))
    if payload.draft_analysis_batch is not None:
        cfg["draft_analysis_batch"] = max(1, min(20, int(payload.draft_analysis_batch)))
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
    if payload.api_advanced is not None:
        cfg["api_advanced"] = bool(payload.api_advanced)
    for _key, _val in (
        ("api_model_low", payload.api_model_low),
        ("api_model_mid", payload.api_model_mid),
        ("api_model_high", payload.api_model_high),
    ):
        if _val is not None:
            _v = _val.strip()
            if _v:
                cfg[_key] = _v
            else:
                cfg.pop(_key, None)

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
        draft_word_target_min=settings.draft_word_target_min,
        draft_word_target_max=settings.draft_word_target_max,
        draft_generation_concurrency=settings.draft_generation_concurrency,
        draft_article_batch=settings.draft_article_batch,
        draft_analysis_batch=settings.draft_analysis_batch,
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
        api_advanced=settings.api_advanced,
        api_model_low=settings.api_model_low,
        api_model_mid=settings.api_model_mid,
        api_model_high=settings.api_model_high,
    )


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••••••"
    return key[:6] + "••••••••" + key[-4:]
