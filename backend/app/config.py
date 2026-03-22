"""
Application configuration.
API keys and data directory are stored in ~/.ainote/config.json.
All other settings can be updated via the settings UI.
"""
import json
import os
from pathlib import Path


# Bootstrap config file lives here, always
_BOOTSTRAP_DIR = Path.home() / ".ainote"
_BOOTSTRAP_DIR.mkdir(exist_ok=True)
CONFIG_FILE = _BOOTSTRAP_DIR / "config.json"


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(data: dict):
    CONFIG_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def get_setting(key: str, default: str = "") -> str:
    env_val = os.environ.get(key.upper(), "")
    if env_val:
        return env_val
    return load_config().get(key, default)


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
        "db_path": data_dir / "ainote.db",
    }


# Convenience accessors (re-evaluated on import of callers)
@property
def _data_dir(self): return get_paths()["data_dir"]


class Settings:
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
        db_path = get_paths()["db_path"]
        return f"sqlite+aiosqlite:///{db_path}"

    @property
    def article_threshold(self) -> float:
        return float(get_setting("article_threshold", "10"))

    @property
    def connection_similarity_threshold(self) -> float:
        return float(get_setting("connection_similarity_threshold", "0.72"))

    @property
    def cluster_assignment_threshold(self) -> float:
        return float(get_setting("cluster_assignment_threshold", "0.65"))

    @property
    def max_connections_per_note(self) -> int:
        return int(get_setting("max_connections_per_note", "10"))

    def is_configured(self) -> bool:
        return bool(self.anthropic_api_key)


settings = Settings()


# Shortcut helpers used by other modules
def get_uploads_dir() -> Path:
    return get_paths()["uploads_dir"]


def get_db_path() -> Path:
    return get_paths()["db_path"]
