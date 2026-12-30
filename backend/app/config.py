"""
Application configuration.
API keys and data directory are stored in ~/.ainote/config.json.
All other settings can be updated via the settings UI.
"""
import json
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)


# Bootstrap config file lives here, always
_BOOTSTRAP_DIR = Path.home() / ".ainote"
_BOOTSTRAP_DIR.mkdir(exist_ok=True)
CONFIG_FILE = _BOOTSTRAP_DIR / "config.json"

# 所有「讀 → 改 → 寫」共用這把鎖，否則兩邊會互蓋，還會搶同一個 .tmp。
# 是執行緒鎖：持有期間只准做檔案讀寫，不准 await。
config_lock = threading.RLock()


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with config_lock:      # Windows 上檔案正被讀取時 os.replace 會失敗，讀寫要錯開
                raw = CONFIG_FILE.read_text(encoding="utf-8")
            return json.loads(raw)
        except Exception as exc:
            # 壞檔不要靜默回 {}：config.json 是 API key 與全部旋鈕的唯一事實來源，
            # 若靜默回空，下一次任何寫入會以 {} 為基底把損壞「洗白」成永久遺失。
            # 改名保留現場（讓使用者/log 看得到），本次回 {} 讓程式仍能用預設起來。
            logger.error("config.json 解析失敗，已改名為 .corrupt 保留現場：%s", exc)
            try:
                CONFIG_FILE.replace(CONFIG_FILE.with_suffix(".json.corrupt"))
            except Exception:
                pass
    return {}


def save_config(data: dict):
    # 原子寫入：先寫 temp 再 os.replace（同磁碟 rename，Windows/POSIX 皆原子）。
    # 直接覆寫原檔時若寫到一半當機/斷電，config.json 會截斷成壞檔（見 load_config）。
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    with config_lock:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)


def update_config(**changes) -> None:
    """只改指定的 key（None＝刪掉），其他照磁碟上的最新值。要改 config 一律走這裡或自己拿 config_lock。"""
    with config_lock:
        cfg = load_config()
        for k, v in changes.items():
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        save_config(cfg)


def get_setting(key: str, default: str = "") -> str:
    """config.json（設定頁寫入的地方）優先，環境變數只當 fallback。

    舊行為是環境變數優先——系統殘留的舊 OPENAI_API_KEY 會無聲蓋掉使用者
    在設定頁貼的新 key，筆記全卡 embedding 又查不出原因（2026-07 踩過）。
    桌面版語意必須是「使用者在 UI 填的贏」；環境變數保留給沒 config 的
    新裝機與 dev 流程。"""
    cfg_val = load_config().get(key, "")
    if cfg_val not in ("", None):
        return cfg_val
    env_val = os.environ.get(key.upper(), "")
    if env_val:
        return env_val
    return default


def _float_setting(key: str, default: float, lo: float | None = None,
                   hi: float | None = None) -> float:
    """讀數值設定並容錯：手改 config.json 打錯字（如 "600s"、空字串）時回退預設 + clamp，
    不讓一個 typo 讓讀設定的呼叫端（run_once / 各 API）當場 ValueError。"""
    try:
        v = float(get_setting(key, str(default)))
    except (TypeError, ValueError):
        v = float(default)
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _int_setting(key: str, default: int, lo: int | None = None,
                 hi: int | None = None) -> int:
    try:
        v = int(float(get_setting(key, str(default))))
    except (TypeError, ValueError):
        v = int(default)
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


# Anthropic Messages API（ai_mode == "api"）：模型必須寫完整 ID，送別名會 404。
# 3.5 Haiku/Sonnet 20241022 等已自 API 下架（404 not_found_error），
# 預設改為官方文件中的現行 ID（見 https://docs.anthropic.com/en/docs/about-claude/models ）
_DEFAULT_ANALYZER_MODEL = "claude-haiku-4-5-20251001"
_DEFAULT_CONNECTOR_MODEL = "claude-haiku-4-5-20251001"
_DEFAULT_DRAFT_MODEL = "claude-sonnet-4-6"
_DEFAULT_TRANSFORM_MODEL = "claude-sonnet-5"

# Claude Code CLI（ai_mode == "claude_code"）：`claude --model` 收別名，由 CLI 自己
# 解析成該系列的最新版（`claude --help` 原文："Provide an alias for the latest
# model"）。出 Opus 5 / Sonnet 6 會自動跟進，不必回來改這裡。
# 訂閱模式吃的是額度池不是 token 計費，所以自動升版不會有帳單意外；
# API 模式則相反，繼續釘完整 ID，兩組預設因此分開。
_CLI_LOW_MODEL = "haiku"
_CLI_MID_MODEL = "sonnet"

# Codex / ChatGPT subscription equivalents.  Keep these separate from the
# Anthropic IDs: callers still describe the workload with tier, then the active
# provider resolves its own model family.
# 預設留空＝不傳 `-m`，讓 codex CLI 用它自己的預設模型（跟著 CLI 版本走，
# 出新模型自動跟進）。codex 沒有列出模型的指令，寫死型號只會愈放愈舊；
# 要釘特定型號或恢復分級，到設定頁三個欄位自行填。
_DEFAULT_CODEX_MODEL_LOW = ""
_DEFAULT_CODEX_MODEL_MID = ""
_DEFAULT_CODEX_MODEL_HIGH = ""

# 若設定檔仍為已下架 ID，改寫為上列預設（不需使用者手動刪 config）
_LEGACY_MODEL_MARKERS = (
    "claude-3-opus",
    "claude-3-sonnet-202402",
    "claude-3-haiku-202403",
    "claude-3-5-sonnet-202406",
    # 以下曾為預設，現回 404：
    "claude-3-5-haiku-20241022",
    "claude-3-5-sonnet-20241022",
)


def _model_default(cli_alias: str, api_model: str) -> str:
    """依目前 ai_mode 決定「使用者沒填時」給哪個模型預設值。

    claude_code：給別名（haiku / sonnet），CLI 自動解析成該系列最新版。
    api / codex_cli：給完整 ID（api 模式別名會 404；codex 只拿它做 tier 對照）。
    使用者在設定頁填過的值一律優先，這裡只管沒填的情況。
    """
    mode = (get_setting("ai_mode", "claude_code") or "claude_code").strip()
    return cli_alias if mode == "claude_code" else api_model


def _normalize_anthropic_model(raw: str, fallback: str) -> str:
    name = (raw or "").strip()
    if not name:
        return fallback
    low = name.lower()
    if any(m in low for m in _LEGACY_MODEL_MARKERS):
        return fallback
    return name


# 同步資料夾有另一台的新版、還沒決定要不要載入時為 True（library_sync 維護）。
# 只放記憶體：寫進 config.json 的話，沒處理就關掉 app 會讓背景分析永遠停著。
sync_hold = False


def _resolve_data_dir() -> Path:
    """Returns the active data directory (custom or default)."""
    custom = get_setting("data_dir")
    if custom:
        p = Path(custom)
        p.mkdir(parents=True, exist_ok=True)
        return p
    default = _BOOTSTRAP_DIR / "data"
    default.mkdir(exist_ok=True)
    return default


def get_paths():
    """Returns all active paths, re-evaluated on every call so path changes take effect."""
    data_dir = _resolve_data_dir()
    uploads_dir = data_dir / "uploads"
    uploads_dir.mkdir(exist_ok=True)
    return {
        "data_dir": data_dir,
        "uploads_dir": uploads_dir,
    }


# 啟動時依筆記庫定案的語意引擎。以記憶體為準：設定頁「讀整份 config → 改 → 寫回」
# 若剛好跟切換撞在一起會蓋回舊值，而引擎判斷錯會把兩種維度的向量混進同一個庫。
_active_embedding_provider: str | None = None


def set_active_embedding_provider(provider: str | None) -> None:
    global _active_embedding_provider
    _active_embedding_provider = provider


def _vector_setting(key: str, openai_default: float, local_default: float,
                    lo: float, hi: float) -> float:
    """相似度門檻：每個語意引擎的分數刻度不同，各存各的。

    OpenAI 用原本的 key，本機用 key + "_local"——舊 config 幾乎都寫了 0.60 這類
    OpenAI 刻度的值，共用同一個 key 會讓本機引擎把一半以上的隨機配對當成相關。"""
    if settings.embedding_provider == "local":
        return _float_setting(f"{key}_local", local_default, lo=lo, hi=hi)
    return _float_setting(key, openai_default, lo=lo, hi=hi)


class Settings:
    @property
    def embedding_provider(self) -> str:
        """語意引擎："openai" | "local"。啟動時會依筆記庫現有向量校正並寫回 config
        （embedding_switch.sync_provider_with_library）。沒寫過就看有沒有 OpenAI 金鑰。"""
        if _active_embedding_provider:
            return _active_embedding_provider
        v = str(get_setting("embedding_provider", "") or "").strip().lower()
        if v in ("openai", "local"):
            return v
        return "openai" if self.openai_api_key else "local"

    def vector_key(self, key: str) -> str:
        """目前引擎下，這個相似度門檻實際存在 config 的哪個 key。"""
        return f"{key}_local" if self.embedding_provider == "local" else key

    @property
    def dedup_similarity_floor(self) -> float:
        return _vector_setting("dedup_similarity_floor", 0.95, 0.93, 0.80, 1.0)

    @property
    def retrieval_similarity_threshold(self) -> float:
        """問問：短問句找筆記的下限。"""
        return _vector_setting("retrieval_similarity_threshold", 0.40, 0.55, 0.0, 1.0)

    @property
    def topic_retrieval_threshold(self) -> float:
        """主題寫作：檢索句找筆記的下限。"""
        return _vector_setting("topic_retrieval_threshold", 0.35, 0.55, 0.0, 1.0)

    @property
    def related_draft_max_distance(self) -> float:
        return _vector_setting("related_draft_max_distance", 0.50, 0.28, 0.0, 1.0)

    @property
    def cross_domain_distance_relaxed(self) -> float:
        """跨領域配對找不到 peer 時放寬到的距離上限。"""
        return max(self.cross_domain_distance_max,
                   _vector_setting("cross_domain_distance_relaxed", 0.60, 0.34, 0.0, 1.0))

    @property
    def anthropic_api_key(self) -> str:
        return get_setting("anthropic_api_key")

    @property
    def openai_api_key(self) -> str:
        return get_setting("openai_api_key")

    @property
    def data_dir(self) -> str:
        return str(get_paths()["data_dir"])

    @property
    def database_url(self) -> str:
        # 優先讀取環境變數 (支援 .env)；未設定時用 data_dir 下的 SQLite 單檔
        env_val = get_setting("DATABASE_URL")
        if env_val:
            return env_val
        db_path = get_paths()["data_dir"] / "ainote.db"
        return f"sqlite+aiosqlite:///{db_path.as_posix()}"

    @property
    def article_threshold(self) -> float:
        return _float_setting("article_threshold", 10, lo=0, hi=100_000)

    @property
    def min_cluster_notes_for_draft(self) -> int:
        """叢集內至少幾篇筆記才允許觸發草稿（與 concept_score 門檻并用）。"""
        return _int_setting("min_cluster_notes_for_draft", 2, lo=1, hi=500)

    @property
    def connection_similarity_threshold(self) -> float:
        """連結候選召回的向量相似度下限。預設 0.60（2026-11-08 從 0.65 降）：
        這類短筆記第 6 近鄰相似度中位數只有 0.664，門檻太高會讓 Haiku 驗證器沒候選可判，
        結果三成一的筆記一條驗證邊都沒有。誤連的把關交給 LLM 驗證，門檻只負責召回。"""
        # 本機引擎：有 Haiku 驗證時放寬到 0.74 多撈候選，沒驗證就用等比例換算的 0.77
        local = 0.77 if self.skip_connector_llm_verification else 0.74
        return _vector_setting("connection_similarity_threshold", 0.60, local, 0.0, 1.0)

    @property
    def cluster_assignment_threshold(self) -> float:
        return _vector_setting("cluster_assignment_threshold", 0.65, 0.80, 0.0, 1.0)

    @property
    def supercluster_similarity_threshold(self) -> float:
        """Supercluster rebuild：叢集 centroid 與既有 supercluster centroid 的
        cosine 相似度超過此值即指派；低於此值則新建 supercluster。
        預設 0.55（刻意比 cluster_assignment_threshold 的 0.65 鬆一點：領域聚合
        允許比筆記入叢更寬）。太高會讓不像任何既有領域的 cluster 留 unassigned
        （supercluster_id=NULL），等累積到能成群再合成。"""
        return _vector_setting("supercluster_similarity_threshold", 0.55, 0.74, 0.30, 0.95)

    @property
    def max_connections_per_note(self) -> int:
        """每篇送驗的候選數。驗證是一篇一次批次呼叫，候選多只多幾百個輸入 token、不多呼叫；
        預設 10（2026-11-08 從 3 升）。skip 驗證模式下就是每篇最多建幾條純向量邊。"""
        return _int_setting("max_connections_per_note", 10, lo=1, hi=50)

    @property
    def skip_connector_llm_verification(self) -> bool:
        """為 True 時僅依向量相似度建立連結，不呼叫 Claude 逐對驗證（省錢，誤連風險較高）。
        預設 True — 訂閱週限額相對稀缺，多數用戶不希望每新筆記都燒 N 次 Haiku 驗證。"""
        raw = load_config().get("skip_connector_llm_verification", True)
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return True
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def connector_hybrid_keyword(self) -> bool:
        """為 True 時，連結器候選召回採「向量 + pg_trgm 關鍵字」混合（RRF 融合），
        補回向量會平滑掉的專有名詞／書名／人名共現。預設 True。
        純資料庫查詢、零額外 API 成本；關掉則退回純向量召回（舊行為）。"""
        raw = load_config().get("connector_hybrid_keyword", True)
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return True
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def connector_keyword_threshold(self) -> float:
        """連結器關鍵字通道的 pg_trgm 相似度下限。太低 → 噪音連結；太高 → 召不回。"""
        return _float_setting("connector_keyword_threshold", 0.12, lo=0.0, hi=1.0)

    @property
    def relink_enabled(self) -> bool:
        """連結重驗 worker 開關（預設 True）。connector.LINKING_VERSION 升版後，舊筆記由這個
        worker 低優先逐篇重驗；只想停它、不停其他背景處理就設 False（最多 30 秒生效）。"""
        raw = load_config().get("relink_enabled", True)
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return True
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def relink_concurrency(self) -> int:
        """重驗 worker 路數（1～3，啟動時讀一次）。每多一路就多一個 claude.exe 跟你的互動搶額度，
        機器閒著再開 2～3。"""
        return _int_setting("relink_concurrency", 1, lo=1, hi=3)

    @property
    def processing_paused(self) -> bool:
        """True 時暫停所有背景處理 worker（分析/連結/草稿/領域指派），但 API 照常服務。
        用來臨時止血 token 消耗。預設 False。改 config 後最多 10 秒內生效，免重啟。"""
        if sync_hold:
            return True
        raw = load_config().get("processing_paused", False)
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def auto_cluster_maintenance(self) -> bool:
        """True 時 supercluster worker 每輪先自動命名一小批未命名叢集（≥2 篇、概念分高者優先），
        讓「AI 命名 → 領域指派」不再依賴 /clusters 頁的手動按鈕。
        每輪上限由 auto_name_batch_per_cycle 控制以壓 Claude 費用。預設 True。"""
        raw = load_config().get("auto_cluster_maintenance", True)
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def auto_name_batch_per_cycle(self) -> int:
        """自動命名每輪（30 分鐘）最多處理幾個叢集。命名一次 = 一次 Claude 呼叫。"""
        try:
            return max(1, min(100, int(get_setting("auto_name_batch_per_cycle", "20"))))
        except (TypeError, ValueError):
            return 20

    @property
    def auto_name_gap_seconds(self) -> float:
        """自動命名每個叢集之間的間隔秒數。命名一次 spawn 一個 claude.exe，連續不停會把
        生成的資源餓死；插入間隔讓其他 worker（尤其草稿生成）有空檔。預設 3 秒，config.json 可調。"""
        try:
            return max(0.0, min(30.0, float(get_setting("auto_name_gap_seconds", "3"))))
        except (TypeError, ValueError):
            return 3.0

    @property
    def legacy_draft_auto_trigger(self) -> bool:
        """False 時關閉舊質心路徑的草稿自動觸發（Stage 3 draft worker 巡邏），
        改由 Leiden 路徑（scripts/leiden_draft_trigger.py）手動控量生草稿。
        只擋背景自動觸發；前端「立即生成」的手動 API 不受影響。
        預設 True（維持舊行為）。改 config 後下一輪巡邏（60 秒內）生效，免重啟。"""
        raw = load_config().get("legacy_draft_auto_trigger", True)
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def auto_article_generation(self) -> bool:
        """筆記頁「自動生成文章」總開關（預設 False）。True 時 Stage 6 worker 定期小批
        把 Leiden 成熟子題生成文章（含 gap/矛盾/連結接力）。改 config 後下一輪（≤30 分）
        生效、免重啟。開啟時舊質心自動路徑會被 API 一併關掉，不讓兩套並跑。"""
        raw = load_config().get("auto_article_generation", False)
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    @property
    def leiden_auto_maintain_hours(self) -> float:
        """Plan B 階段 3b：每隔幾小時自動跑一次 Leiden 維護（回補孤兒+重建+命名新社群）。
        0 = 關閉（預設，手動跑 scripts/leiden_maintain.py）。建議值如 168（每週）。"""
        try:
            return max(0.0, float(get_setting("leiden_auto_maintain_hours", "0")))
        except (TypeError, ValueError):
            return 0.0

    @property
    def leiden_coarse_resolution(self) -> float:
        """Leiden 領域層 resolution（值小 → 領域少而大）。圖大改（連結層重做）後用
        scripts/leiden_resolution_scan.py 重掃一次再定，之後固定。預設 1.0（2026-07 定的）。"""
        return _float_setting("leiden_coarse_resolution", 1.0, lo=0.05, hi=20.0)

    @property
    def leiden_fine_resolution(self) -> float:
        """Leiden 子題層 resolution（值大 → 子題多而小）。目標是子題配對中位數落在 20～40 則。
        預設 2.0（7 千條邊的 PoC 挑的；圖重建後要重掃）。"""
        return _float_setting("leiden_fine_resolution", 2.0, lo=0.05, hi=50.0)

    @property
    def leiden_tag_weight(self) -> float:
        """Leiden 邊權重裡標籤 Jaccard 的係數：權重 = 連結 strength + 係數 × 兩篇標籤的 Jaccard
        （標籤先正規化成繁體、去標點）。審查實驗顯示只小賺穩定度，預設 1.0；設 0 關閉。"""
        return _float_setting("leiden_tag_weight", 1.0, lo=0.0, hi=10.0)

    @property
    def draft_max_chars_per_note(self) -> int:
        """長文草稿 prompt 內每篇筆記正文上限（字元），避免 72 篇長文單次爆 token。"""
        return _int_setting("draft_max_chars_per_note", 2500, lo=500, hi=20_000)

    @property
    def draft_total_chars_budget(self) -> int:
        """草稿 prompt 的筆記正文總預算（字元）。總量超出時按篇數攤薄每篇上限
        （下限 500 字），小叢集不受影響。0 = 不設限（舊行為：72 篇 × 2500 字
        最壞 18 萬字，會撞 context 上限直接生成失敗）。"""
        try:
            return max(0, min(300_000, int(get_setting("draft_total_chars_budget", "60000"))))
        except (TypeError, ValueError):
            return 60_000

    @property
    def book_min_articles(self) -> int:
        """一個領域至少要有幾篇子題文章才開放編書（太少編不出論證主線）。"""
        try:
            return max(2, min(100, int(get_setting("book_min_articles", "5"))))
        except (TypeError, ValueError):
            return 5

    @property
    def book_architect_model(self) -> str:
        """書籍架構師（編目錄）用的模型。編目錄是一本書一次性的規劃活、最吃判斷，
        可單獨升級（如 "opus"）；章節寫手照舊吃 draft_model，不跟著變貴。
        沒設就跟隨 draft_model。"""
        return _normalize_anthropic_model(
            get_setting("book_architect_model", ""), self.draft_model
        )

    @property
    def draft_word_target_min(self) -> int:
        """長文草稿目標字數下限（繁中）：素材夠時盡量寫到這個量，避免濃縮成摘要體。"""
        try:
            return max(300, min(20_000, int(get_setting("draft_word_target_min", "3000"))))
        except (TypeError, ValueError):
            return 3000

    @property
    def draft_word_target_max(self) -> int:
        """長文草稿目標字數上限（繁中）：硬壓在這、不隨叢集大小暴衝。越長越慢，
        且中途撞額度會整篇報廢重生，故預設 5000 保守可控。改 config.json 可調。"""
        lo = self.draft_word_target_min
        try:
            return max(lo, min(20_000, int(get_setting("draft_word_target_max", "5000"))))
        except (TypeError, ValueError):
            return max(lo, 5000)

    @property
    def compilation_min_articles(self) -> int:
        """領域綜述（compilation）門檻：同一 Leiden 領域底下至少幾篇子題文章才值得
        往上合成一篇領域級長文。太少不如直接看子題文章。預設 3，改 config.json 可調 2–10。"""
        try:
            return max(2, min(10, int(get_setting("compilation_min_articles", "3"))))
        except (TypeError, ValueError):
            return 3

    @property
    def draft_generation_concurrency(self) -> int:
        """生成文章的並發上限：同時最多幾篇一起打 Claude。舊路徑是無上限 fire-and-forget
        (又快又多，但會搶 claude.exe)，這裡用有界並發折衷。太高會讓多個 claude.exe 互搶
        初始化而逾時（run_once 有 init-timeout 重試墊底）。預設 3。
        註：2026-07-06 曾出現自動生成把後端拖死，真因是自動路徑用 asyncio.wait_for 包
        anyio 的 SDK query()（破壞 cancel scope），已移除；並行本身沒問題（舊模式也並行）。
        改 config.json 可調 1–8。文章與分析共用此上限。"""
        try:
            return max(1, min(8, int(get_setting("draft_generation_concurrency", "3"))))
        except (TypeError, ValueError):
            return 3

    @property
    def draft_article_batch(self) -> int:
        """自動生成 worker 每輪（每 3 分鐘）最多生幾篇文章。配合並發上限一波跑滿。
        預設 5，改 config.json 可調 1–20（每輪重讀，免重啟）。"""
        try:
            return max(1, min(20, int(get_setting("draft_article_batch", "5"))))
        except (TypeError, ValueError):
            return 5

    @property
    def draft_analysis_batch(self) -> int:
        """自動生成 worker 每輪（每 3 分鐘）文章追平後，最多補幾個配對的分析
        （gap/contradiction/insight）。預設 5，改 config.json 可調 1–20（每輪重讀，免重啟）。"""
        try:
            return max(1, min(20, int(get_setting("draft_analysis_batch", "5"))))
        except (TypeError, ValueError):
            return 5

    @property
    def analyzer_model(self) -> str:
        default = _model_default(_CLI_LOW_MODEL, _DEFAULT_ANALYZER_MODEL)
        return _normalize_anthropic_model(get_setting("analyzer_model", default), default)

    @property
    def connector_model(self) -> str:
        default = _model_default(_CLI_LOW_MODEL, _DEFAULT_CONNECTOR_MODEL)
        return _normalize_anthropic_model(get_setting("connector_model", default), default)

    @property
    def draft_model(self) -> str:
        default = _model_default(_CLI_MID_MODEL, _DEFAULT_DRAFT_MODEL)
        return _normalize_anthropic_model(get_setting("draft_model", default), default)

    @property
    def draft_small_cluster_model(self) -> str:
        """小叢集 draft 改用的便宜模型（預設 Haiku）。"""
        default = _model_default(_CLI_LOW_MODEL, _DEFAULT_ANALYZER_MODEL)
        return _normalize_anthropic_model(get_setting("draft_small_cluster_model", default), default)

    @property
    def draft_small_cluster_threshold(self) -> int:
        """叢集筆記數 < 此值時改用 draft_small_cluster_model（Haiku）。設 0 強制永遠用 draft_model。"""
        return max(0, int(get_setting("draft_small_cluster_threshold", "10")))

    # ── 風格潤稿 旋鈕 ───────────────────────────────────────
    @property
    def writing_style_model(self) -> str:
        """萃取風格畫像與潤飾草稿用的模型。風格改寫吃品質，預設用 draft_model（Sonnet）。"""
        default = _model_default(_CLI_MID_MODEL, _DEFAULT_DRAFT_MODEL)
        return _normalize_anthropic_model(get_setting("writing_style_model", default), default)

    @property
    def writing_style_target_chars(self) -> int:
        """視為「樣本量已足夠」的目標字數；進度的樣本量分以此為分母。"""
        return _int_setting("writing_style_target_chars", 3000, lo=500)

    @property
    def writing_style_max_chars(self) -> int:
        """單次送進 LLM 的字數上限（樣本萃取截斷用、草稿潤飾超過則拒絕），防 token 暴衝。"""
        return _int_setting("writing_style_max_chars", 20_000, lo=2000, hi=60_000)

    @property
    def writing_style_call_timeout_seconds(self) -> float:
        """風格潤飾單次 LLM 呼叫逾時。潤飾已改背景 job（202 即回＋SSE 通知），
        這裡只是「單一 claude.exe 吊死不能拖垮整個 job」的保險，不再受前端連線
        時限綁架。舊值 240s 是同步 API 時代抓的，實測 2500 字草稿一次改寫呼叫
        就要 ~240s（2026-07-26 貼線逾時，改寫失敗率高的主因之一），放寬到 600s。"""
        return _float_setting("writing_style_call_timeout_seconds", 600, lo=30.0)

    # ── Cross-domain insight 旋鈕 ───────────────────────────
    # 跨叢集抽象連結的配對與筆記抽樣參數。詳見 docs/tuning.md。

    @property
    def cross_domain_distance_min(self) -> float:
        """peer 叢集與 seed centroid 的 cosine 距離下限。太近（同主題重複）就跟 article 重疊。"""
        return _vector_setting("cross_domain_distance_min", 0.30, 0.175, 0.0, 0.95)

    @property
    def cross_domain_distance_max(self) -> float:
        """peer 叢集與 seed centroid 的 cosine 距離上限。太遠（完全無關）拼不出連結。"""
        return _vector_setting("cross_domain_distance_max", 0.55, 0.31, 0.05, 1.0)

    @property
    def cross_domain_peer_k(self) -> int:
        """每個 seed 挑幾個跨領域 peer 叢集（不含 seed 自己）。"""
        return _int_setting("cross_domain_peer_k", 3, lo=1, hi=10)

    @property
    def cross_domain_seed_notes_cap(self) -> int:
        """種子叢集抽多少篇代表筆記。"""
        return _int_setting("cross_domain_seed_notes_cap", 8, lo=1, hi=40)

    @property
    def cross_domain_peer_notes_cap(self) -> int:
        """每個 peer 叢集抽多少篇代表筆記。"""
        return _int_setting("cross_domain_peer_notes_cap", 4, lo=1, hi=20)

    @property
    def chat_model(self) -> str:
        default = _model_default(_CLI_LOW_MODEL, _DEFAULT_ANALYZER_MODEL)
        return _normalize_anthropic_model(get_setting("chat_model", default), default)

    @property
    def transform_model(self) -> str:
        """草稿頁「快速動作」改寫選取段落用的模型。改寫吃品質，預設 Sonnet（CLI 走最新版）。"""
        default = _model_default(_CLI_MID_MODEL, _DEFAULT_TRANSFORM_MODEL)
        return _normalize_anthropic_model(get_setting("transform_model", default), default)

    # ── 覆蓋盤點 旋鈕 ───────────────────────
    @property
    def coverage_audit_model(self) -> str:
        """領域覆蓋盤點用的模型。需要較廣的世界知識來判斷『這主題還缺哪些面向』，
        預設用 draft_model 等級（Sonnet）。"""
        default = _model_default(_CLI_MID_MODEL, _DEFAULT_DRAFT_MODEL)
        return _normalize_anthropic_model(get_setting("coverage_audit_model", default), default)

    @property
    def draft_debounce_minutes(self) -> int:
        return _int_setting("draft_debounce_minutes", 10, lo=0, hi=1440)

    @property
    def capture_api_token(self) -> str:
        return get_setting("capture_api_token", "")

    # ── 自訂 API 端點（ai_mode == "api"）─────────────────────
    @property
    def ai_mode(self) -> str:
        """目前使用的 AI provider。"""
        m = (get_setting("ai_mode", "claude_code") or "claude_code").strip()
        return m if m in ("claude_code", "codex_cli", "api") else "claude_code"

    @property
    def codex_model(self) -> str:
        """Codex 全域模型覆寫；留空時依 low/mid/high 分級。"""
        return (get_setting("codex_model", "") or "").strip()

    @property
    def codex_model_low(self) -> str:
        """Claude Haiku 的 Codex 同級模型。"""
        return (get_setting("codex_model_low", _DEFAULT_CODEX_MODEL_LOW) or _DEFAULT_CODEX_MODEL_LOW).strip()

    @property
    def codex_model_mid(self) -> str:
        """Claude Sonnet 的 Codex 同級模型。"""
        return (get_setting("codex_model_mid", _DEFAULT_CODEX_MODEL_MID) or _DEFAULT_CODEX_MODEL_MID).strip()

    @property
    def codex_model_high(self) -> str:
        """Claude Opus 的 Codex 同級模型。"""
        return (get_setting("codex_model_high", _DEFAULT_CODEX_MODEL_HIGH) or _DEFAULT_CODEX_MODEL_HIGH).strip()

    def codex_model_for_tier(self, tier: str | None) -> str:
        """依 workload tier 選 Codex 模型；codex_model 可強制全域覆寫。"""
        if self.codex_model:
            return self.codex_model
        return {
            "low": self.codex_model_low,
            "mid": self.codex_model_mid,
            "high": self.codex_model_high,
        }.get(tier or "mid", self.codex_model_mid)

    @property
    def api_protocol(self) -> str:
        """api 模式的協定："openai"（含 DeepSeek 等相容端點）或 "anthropic"。"""
        p = (get_setting("api_protocol", "openai") or "openai").strip().lower()
        return p if p in ("openai", "anthropic") else "openai"

    @property
    def api_base_url(self) -> str:
        """自訂端點 Base URL（空字串＝用該 SDK 預設官方端點）。"""
        return (get_setting("api_base_url", "") or "").strip()

    @property
    def api_model(self) -> str:
        """api 模式統一使用的模型名稱（如 deepseek-chat）。"""
        return (get_setting("api_model", "") or "").strip()

    @property
    def api_advanced(self) -> bool:
        """api 模式進階：低/中/高各自指定模型（雜活走便宜模型省錢）。關則所有工作共用 api_model。"""
        return str(get_setting("api_advanced", "")).strip().lower() in ("1", "true", "yes", "on")

    @property
    def api_model_low(self) -> str:
        """進階低階模型：筆記分析、連結驗證、叢集命名等高頻雜活。空則退回 api_model。"""
        return (get_setting("api_model_low", "") or "").strip()

    @property
    def api_model_mid(self) -> str:
        """進階中階模型：對話。空則退回 api_model。"""
        return (get_setting("api_model_mid", "") or "").strip()

    @property
    def api_model_high(self) -> str:
        """進階高階模型：長文草稿、缺漏/矛盾/連結分析。空則退回 api_model。"""
        return (get_setting("api_model_high", "") or "").strip()

    def api_model_for_tier(self, tier: str | None) -> str:
        """依 tier（low/mid/high）取 api 模式模型。
        未開進階：一律用單一 api_model。
        開進階：用該檔；該檔留空則依序退回 api_model → mid → high → low，確保永遠有模型可用。"""
        if self.api_advanced:
            low, mid, high = self.api_model_low, self.api_model_mid, self.api_model_high
            picked = {"low": low, "mid": mid, "high": high}.get(tier or "", "")
            return picked or self.api_model or mid or high or low
        return self.api_model

    @property
    def analysis_min_notes(self) -> int:
        """缺漏/矛盾分析的筆記下限（比文章門檻高，避免筆記太少硬生分析）。可由 config.json 覆寫。"""
        return _int_setting("analysis_min_notes", 12, lo=2)

    @property
    def draft_auto_length(self) -> bool:
        """草稿篇幅是否依筆記數自動決定（素材多→長、素材少→短，維持健康的蒸餾比例，
        自動避開「筆記不夠硬拉長→灌水」與「筆記多卻寫太短→浪費素材」）。
        True：draft_word_target_min/max 當成「最短/最長」帶，系統依筆記數在帶內插值。
        False：直接照 min/max 固定範圍走。可由 config.json 覆寫。
        預設 True：設定頁「文章長度」文案就是承諾自動篇幅（依素材多寡、不灌水），
        預設關會讓新安裝拿到「8 篇小配對也被要求寫到上限」的固定範圍行為（2026-07-11 對齊）。"""
        return str(get_setting("draft_auto_length", "true")).strip().lower() in ("1", "true", "yes", "on")

    @property
    def draft_pause_on_usage_warning(self) -> bool:
        """訂閱額度進入警戒（CLI 回報 allowed_warning 且加購額度不可用）時，
        自動生成是否讓路暫停。預設 True：把最後一段額度留給使用者的互動工作
        （Claude Code 對話與後端共用同一額度池；2026-07-11 教訓——自動生成
        把額度燒光，互動工作跟著全斷三天）。設 False 恢復「燒到撞牆為止」。"""
        return str(get_setting("draft_pause_on_usage_warning", "true")).strip().lower() in ("1", "true", "yes", "on")

    @property
    def claude_call_timeout_seconds(self) -> float:
        """單次 Claude Code 呼叫（run_once）的逾時秒數。用 anyio.move_on_after 實作，
        逾時就放棄該次、讓上層跳過並在下輪重試，避免一個卡住的 claude.exe 凍結整個生成。
        0 = 不設限（回到舊行為，不建議）。可由 config.json 覆寫。
        預設 1800：真草稿（72 筆記 + 3-5 千字 + max_turns 續寫）實測 5-10 分鐘，
        傻瓜化後「長文 8000–12000」檔位更久；設太短（舊預設 600）會在快完成時把長草稿
        砍掉、每 3 分鐘重試白燒 token（= 開了生成卻不出文章的真兇，2026-07-11 對齊）。"""
        return _float_setting("claude_call_timeout_seconds", 1800, lo=0.0)

    @property
    def codex_call_timeout_seconds(self) -> float:
        """單次 Codex CLI 呼叫逾時；預設沿用 Claude 呼叫的長文安全值。"""
        return _float_setting(
            "codex_call_timeout_seconds", self.claude_call_timeout_seconds, lo=0.0
        )

    @property
    def api_configured(self) -> bool:
        """api 模式是否已備妥可呼叫（model + key 必填，base_url 可留空用官方端點）。
        進階模式下只要三檔任一有填，即視為已備妥（不強制單一 api_model）。"""
        has_model = bool(
            self.api_model
            or (self.api_advanced and (self.api_model_low or self.api_model_mid or self.api_model_high))
        )
        return bool(has_model and (self.anthropic_api_key or "").strip())

    def is_configured(self) -> bool:
        return bool(self.anthropic_api_key)


settings = Settings()


def claude_code_available() -> bool:
    """Return True if the claude CLI is in PATH (required by Agent SDK)."""
    import shutil
    from app.desktop_env import augment_path_for_gui
    # macOS/Windows：使用者可能開著 Distil 才去裝 claude，偵測前重掃 PATH 免重開 app
    augment_path_for_gui()
    return shutil.which("claude") is not None


def codex_cli_available() -> bool:
    """Return True only for a standalone CLI that the backend can execute."""
    from app.services.ai.codex_cli_client import is_available
    return is_available()


def ai_backend_available() -> bool:
    """AI 後端是否可用（worker 用此閘門決定要不要處理筆記）。
    CLI 模式看本機指令；api 模式看是否已填 model + key。"""
    if settings.ai_mode == "api":
        return settings.api_configured
    if settings.ai_mode == "codex_cli":
        return codex_cli_available()
    return claude_code_available()


# Shortcut helpers used by other modules
def get_uploads_dir() -> Path:
    return get_paths()["uploads_dir"]
