import asyncio
import logging
import re
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.config import config_lock, load_config, save_config, settings
from app.services.ai.embedder import MODEL_LABELS

logger = logging.getLogger(__name__)

router = APIRouter()


class SettingsPayload(BaseModel):
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    data_dir: str | None = None
    # 這三個門檻改 Optional：None＝前端沒送就不動（保留後端現值）。
    # 過去帶非 None 預設（150/0.60）+ 無條件寫入，任何一次儲存都會把使用者調過的值
    # 洗回前端預設（article_threshold 30→150 會靜默掏空領域重建，2026-07-11 修）。
    article_threshold: float | None = None
    min_cluster_notes_for_draft: int | None = None
    connection_similarity_threshold: float | None = None
    cluster_assignment_threshold: float | None = None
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
    # None＝前端沒送就不動：色調那種單欄小更新不能把 ai_mode 洗回 claude_code
    ai_mode: str | None = None  # "claude_code" | "codex_cli" | "api"
    codex_model: str | None = None
    codex_model_low: str | None = None
    codex_model_mid: str | None = None
    codex_model_high: str | None = None
    api_protocol: str | None = None  # "openai" | "anthropic"
    api_base_url: str | None = None
    api_model: str | None = None
    api_advanced: bool | None = None  # 進階模式：低/中/高分別指定模型
    api_model_low: str | None = None
    api_model_mid: str | None = None
    api_model_high: str | None = None
    # 介面色調：system（跟系統）| light（筍肉）| dark（夜筍）。存後端而不是 localStorage，
    # 桌面版 WebView2 的 localStorage 跟著 origin 走，以前換埠就歸零（2026-11-01）。
    ui_theme: str | None = None
    # 看過的引導代號（首次導覽 tour.v1、單步提示 hint.*）。整份清單覆寫：前端送「看過的全部」，
    # 送空清單就是「重看教學」。跟色調一樣存後端，不放 localStorage。
    coach_seen: list[str] | None = None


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
    ai_mode: str = "claude_code"  # "claude_code" | "codex_cli" | "api"
    codex_model: str = ""
    codex_model_low: str = ""
    codex_model_mid: str = ""
    codex_model_high: str = ""
    api_protocol: str = "openai"
    api_base_url: str = ""
    api_model: str = ""
    api_advanced: bool = False
    api_model_low: str = ""
    api_model_mid: str = ""
    api_model_high: str = ""
    ui_theme: str = "system"
    coach_seen: list[str] = []


UI_THEMES = ("system", "light", "dark")
_COACH_ID = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")
_COACH_MAX = 64


def _coach_seen(cfg: dict) -> list[str]:
    """config 裡看過的引導代號；格式不對的丟掉（手改壞了也不會讓設定頁整個掛掉）。"""
    raw = cfg.get("coach_seen", [])
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for v in raw:
        if isinstance(v, str) and _COACH_ID.match(v) and v not in out:
            out.append(v)
    return out[:_COACH_MAX]


def _ui_theme(cfg: dict) -> str:
    v = cfg.get("ui_theme", "system")
    return v if v in UI_THEMES else "system"


@router.get("", response_model=SettingsResponse)
async def get_settings():
    cfg = load_config()
    ak = settings.anthropic_api_key
    ok = settings.openai_api_key
    return SettingsResponse(
        anthropic_api_key_set=bool(ak),
        openai_api_key_set=bool(ok),
        data_dir=settings.data_dir,
        # 讀單一事實來源（settings property），不再帶第二套會漂移的 fallback
        article_threshold=settings.article_threshold,
        min_cluster_notes_for_draft=settings.min_cluster_notes_for_draft,
        connection_similarity_threshold=settings.connection_similarity_threshold,
        cluster_assignment_threshold=settings.cluster_assignment_threshold,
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
        embedding_model=MODEL_LABELS[settings.embedding_provider],
        ai_mode=cfg.get("ai_mode", "claude_code"),
        codex_model=settings.codex_model,
        codex_model_low=settings.codex_model_low,
        codex_model_mid=settings.codex_model_mid,
        codex_model_high=settings.codex_model_high,
        api_protocol=settings.api_protocol,
        api_base_url=settings.api_base_url,
        api_model=settings.api_model,
        api_advanced=settings.api_advanced,
        api_model_low=settings.api_model_low,
        api_model_mid=settings.api_model_mid,
        api_model_high=settings.api_model_high,
        ui_theme=_ui_theme(cfg),
        coach_seen=_coach_seen(cfg),
    )


def _apply_payload(cfg: dict, payload: SettingsPayload) -> None:
    """把這次送來的欄位寫進 cfg；不合法就丟 HTTPException，整份不存。"""
    if payload.anthropic_api_key:
        cfg["anthropic_api_key"] = payload.anthropic_api_key
    if payload.openai_api_key:
        cfg["openai_api_key"] = payload.openai_api_key
        # 換金鑰後把「金鑰無效／額度不足」的停用狀態清掉，否則新金鑰要等重啟才生效
        from app.services.ai import embedder
        embedder.reset()

    # Validate custom data dir if provided.
    # 只在明確送非空路徑時才設；不再對空字串 pop（前端傻瓜化後寫死 data_dir 會靜默
    # 刪掉自訂資料目錄，讓 uploads 無聲搬家，2026-07-11 修）。要重置請直接編輯 config.json。
    if payload.data_dir:
        p = Path(payload.data_dir)
        try:
            p.mkdir(parents=True, exist_ok=True)
            cfg["data_dir"] = str(p)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"無效的資料夾路徑：{e}")

    if payload.article_threshold is not None:
        cfg["article_threshold"] = max(0.0, min(100_000.0, float(payload.article_threshold)))
    if payload.min_cluster_notes_for_draft is not None:
        cfg["min_cluster_notes_for_draft"] = max(1, min(500, int(payload.min_cluster_notes_for_draft)))
    if payload.connection_similarity_threshold is not None:
        cfg[settings.vector_key("connection_similarity_threshold")] = max(0.35, min(0.98, float(payload.connection_similarity_threshold)))
    if payload.cluster_assignment_threshold is not None:
        cfg[settings.vector_key("cluster_assignment_threshold")] = max(0.35, min(0.98, float(payload.cluster_assignment_threshold)))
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
    if payload.ai_mode in ("claude_code", "codex_cli", "api"):
        cfg["ai_mode"] = payload.ai_mode
    if payload.codex_model is not None:
        v = payload.codex_model.strip()
        if v:
            cfg["codex_model"] = v
        else:
            cfg.pop("codex_model", None)
    for _key, _val in (
        ("codex_model_low", payload.codex_model_low),
        ("codex_model_mid", payload.codex_model_mid),
        ("codex_model_high", payload.codex_model_high),
    ):
        if _val is not None:
            _v = _val.strip()
            if _v:
                cfg[_key] = _v
            else:
                cfg.pop(_key, None)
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

    if payload.ui_theme is not None:
        if payload.ui_theme not in UI_THEMES:
            raise HTTPException(status_code=400, detail="ui_theme 只能是 system / light / dark")
        cfg["ui_theme"] = payload.ui_theme

    if payload.coach_seen is not None:
        if len(payload.coach_seen) > _COACH_MAX or not all(_COACH_ID.match(v) for v in payload.coach_seen):
            raise HTTPException(status_code=400, detail="coach_seen 只能是引導代號的清單")
        cfg["coach_seen"] = list(dict.fromkeys(payload.coach_seen))


@router.post("", response_model=SettingsResponse)
async def update_settings(payload: SettingsPayload):
    def write() -> dict:
        with config_lock:
            cfg = load_config()
            _apply_payload(cfg, payload)
            save_config(cfg)
            return cfg

    # 避免同步寫檔阻塞事件迴圈，導致其他請求與此回應一起卡住
    cfg = await asyncio.to_thread(write)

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
        article_threshold=settings.article_threshold,
        min_cluster_notes_for_draft=settings.min_cluster_notes_for_draft,
        connection_similarity_threshold=settings.connection_similarity_threshold,
        cluster_assignment_threshold=settings.cluster_assignment_threshold,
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
        embedding_model=MODEL_LABELS[settings.embedding_provider],
        ai_mode=cfg.get("ai_mode", "claude_code"),
        codex_model=settings.codex_model,
        codex_model_low=settings.codex_model_low,
        codex_model_mid=settings.codex_model_mid,
        codex_model_high=settings.codex_model_high,
        api_protocol=settings.api_protocol,
        api_base_url=settings.api_base_url,
        api_model=settings.api_model,
        api_advanced=settings.api_advanced,
        api_model_low=settings.api_model_low,
        api_model_mid=settings.api_model_mid,
        api_model_high=settings.api_model_high,
        ui_theme=_ui_theme(cfg),
        coach_seen=_coach_seen(cfg),
    )


class TestConnectionResponse(BaseModel):
    ok: bool
    mode: str          # "claude_code" | "codex_cli" | "api"
    model: str = ""    # 空字串表示由訂閱 CLI 自行選擇
    reply: str = ""    # 成功時的極短回覆（截斷）
    error: str = ""    # 失敗原因（給非技術使用者看的白話）


# 測試用的極短 prompt：只要能一來一回就算通，不燒額度、不需要模型多聰明。
_PING_PROMPT = "請只回覆兩個字：OK。不要有其他任何內容。"


@router.post("/test-connection", response_model=TestConnectionResponse)
async def test_connection():
    """跑一次極短的真實 LLM 呼叫，驗證目前這套 AI 設定能不能通。

    測的是「已儲存」的設定（config.json 現值），所以前端改動後要先按儲存再測。
    三種模式都走統一入口 claude_code_client.run_once，行為與正式分析一致。
    """
    from app.config import claude_code_available, codex_cli_available, settings as _settings
    from app.services.ai import claude_code_client
    from app.services.ai.claude_code_client import ClaudeUsageLimitError

    mode = _settings.ai_mode

    # 先做本地預檢，把「根本沒設好」跟「設了但打不通」分開，錯誤訊息才精準。
    if mode == "claude_code":
        if not claude_code_available():
            return TestConnectionResponse(
                ok=False, mode=mode,
                error="找不到本機 claude 指令。請先安裝 Claude Code 並在終端機執行過一次 "
                      "`claude` 登入你的 Claude 帳號，再重新啟動筍記。",
            )
    elif mode == "codex_cli":
        if not codex_cli_available():
            return TestConnectionResponse(
                ok=False, mode=mode,
                error="找不到可執行的 codex 指令。請先執行 `npm install -g @openai/codex`，"
                      "再執行 `codex login` 登入 ChatGPT。",
            )
    else:  # api
        if not _settings.api_model_for_tier(None):
            return TestConnectionResponse(
                ok=False, mode=mode,
                error="尚未填 Model name。請在上方填入模型名稱（例如 deepseek-chat）並儲存後再測。",
            )
        if not (_settings.anthropic_api_key or "").strip():
            return TestConnectionResponse(
                ok=False, mode=mode,
                error="尚未填 API Key。請在上方填入金鑰並儲存後再測。",
            )

    if mode == "api":
        model_used = _settings.api_model_for_tier(None)
    elif mode == "codex_cli":
        model_used = _settings.codex_model_for_tier("low")
    else:
        model_used = ""
    try:
        # api 模式給 1024：Gemini 2.5 這類思考型模型的思考量會先吃掉配額，
        # 16 個 token 的上限讓正文永遠是空的、測試必失敗。CLI 模式不吃這個參數，維持 16。
        reply = await claude_code_client.run_once(
            _PING_PROMPT,
            max_tokens=1024 if mode == "api" else 16,
            tier="low" if mode == "codex_cli" else None,
            timeout_seconds=30 if mode == "codex_cli" else None,
        )
    except ClaudeUsageLimitError as exc:
        provider = "Codex" if mode == "codex_cli" else "Claude"
        return TestConnectionResponse(
            ok=False, mode=mode, model=model_used,
            error=f"連得上，但 {provider} 訂閱額度目前已滿：{exc}。額度重置後即可恢復。",
        )
    except TimeoutError:
        return TestConnectionResponse(
            ok=False, mode=mode, model=model_used,
            error="呼叫逾時（一直沒回應）。CLI 模式請確認已登入且網路正常；"
                  "自訂 API 請確認 Base URL 正確且端點在線。",
        )
    except Exception as exc:  # noqa: BLE001 — 測試端點就是要把任何失敗原因原樣回給使用者看
        logger.warning("[test-connection] %s 模式測試失敗：%r", mode, exc)
        return TestConnectionResponse(
            ok=False, mode=mode, model=model_used,
            error=f"呼叫失敗：{exc}",
        )

    text = (reply or "").strip()
    if not text:
        return TestConnectionResponse(
            ok=False, mode=mode, model=model_used,
            error="連得上但回覆是空的。若是自訂 API，請確認 Model name 正確、且該模型支援對話。",
        )
    return TestConnectionResponse(ok=True, mode=mode, model=model_used, reply=text[:120])


class DetectModelsResponse(BaseModel):
    ok: bool
    mode: str                          # "claude_code" | "codex_cli" | "api"
    models: list[str] = []             # 端點回報的可用模型（新→舊）
    suggestion: dict[str, str] = {}    # 建議填入的 low/mid/high
    hint: str = ""                     # 該模式怎麼跟上最新模型的白話說明
    error: str = ""


@router.post("/detect-models", response_model=DetectModelsResponse)
async def detect_models():
    """偵測目前這套 AI 設定「有哪些模型可用、最新的是哪個」。

    三種模式能做到的程度天差地遠，這裡誠實分開回：
      claude_code — 沒有列模型的端點，但 `claude --model` 吃別名（haiku/sonnet/opus），
                    由 CLI 解析成該系列最新版，所以本來就不需要偵測。
      codex_cli   — codex 沒有列模型的指令；三個欄位留空＝用 codex 自己的預設。
      api         — 真的去打 /v1/models（或相容端點的 /models）拿現行清單。
    """
    from app.config import settings as _settings

    mode = _settings.ai_mode

    if mode == "claude_code":
        return DetectModelsResponse(
            ok=True, mode=mode,
            models=["haiku", "sonnet", "opus"],
            suggestion={"low": "haiku", "mid": "sonnet", "high": "opus"},
            hint="Claude Code 模式的模型欄位填別名就好（haiku / sonnet / opus）。"
                 "CLI 會自動對應到該系列目前的最新版，出新模型不用回來改設定。",
        )

    if mode == "codex_cli":
        return DetectModelsResponse(
            ok=True, mode=mode,
            hint="codex 指令沒有提供列出模型的功能。三個模型欄位留空即可——"
                 "留空代表不指定模型，由 codex 用它自己的預設（會跟著 codex 版本更新）。"
                 "要釘特定型號再自行填入。",
        )

    # api 模式：唯一能真的問出「現在有哪些模型」的路徑
    from app.services.ai import custom_api_client

    try:
        models = await custom_api_client.list_models()
    except Exception as exc:  # noqa: BLE001 — 偵測端點就是要把失敗原因原樣回給使用者看
        logger.warning("[detect-models] api 模式偵測失敗：%r", exc)
        return DetectModelsResponse(
            ok=False, mode=mode,
            error=f"偵測失敗：{exc}。請確認 API Key 與 Base URL 正確、且該端點支援列出模型。",
        )

    if not models:
        return DetectModelsResponse(
            ok=False, mode=mode,
            error="端點回了空清單。有些第三方中轉站不支援列出模型，此時請自行填入模型名稱。",
        )

    return DetectModelsResponse(
        ok=True, mode=mode,
        models=models[:100],
        suggestion=custom_api_client.suggest_tiers(models),
        hint="清單依新→舊排序；已從清單挑出各檔位的建議模型。",
    )


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••••••"
    return key[:6] + "••••••••" + key[-4:]
