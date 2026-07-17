"""桌面版入口 — PyInstaller 打包目標（Tauri sidecar 啟動它）。

與 run_dev.py 的差異：
- 不開 reload / 不 watch 檔案（單一進程，PyInstaller 凍結後 reload 會炸）
- port 由 Tauri 傳入（argv[1] 或 AINOTE_PORT），被占用時自動改選空埠，
  並在 stdout 印出 `AINOTE_READY port=<port>` 讓 Tauri 接手
- 若打包資源裡帶了前端靜態檔（frontend_out/），設 AINOTE_STATIC_DIR
  讓 app.main 掛載——桌面版整個 app 只有這一個進程

Windows 的 ProactorEventLoop patch 與 run_dev.py 同源：claude_agent_sdk
要 spawn claude.exe 子進程，SelectorEventLoop 會 NotImplementedError。
"""
from __future__ import annotations

import asyncio
import os
import socket
import sys
from pathlib import Path


def _force_proactor_loop_factory() -> None:
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    import uvicorn.loops.asyncio as _u_asyncio
    _u_asyncio.asyncio_loop_factory = (
        lambda use_subprocess=False: asyncio.ProactorEventLoop
    )


if sys.platform == "win32":
    _force_proactor_loop_factory()

import uvicorn  # noqa: E402 — must come after the patch


# PATH 補齊（macOS + Windows）搬到 app/desktop_env.py：偵測端點每次重掃時要用同一份邏輯。
# desktop_env 只 import os/sys/pathlib，早於 AINOTE_STATIC_DIR 設定 import 也安全。
from app.desktop_env import augment_path_for_gui  # noqa: E402


def _resolve_static_dir() -> str | None:
    """打包後前端在 sys._MEIPASS/frontend_out；開發時可用環境變數指定。"""
    if os.environ.get("AINOTE_STATIC_DIR"):
        return os.environ["AINOTE_STATIC_DIR"]
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    candidate = base / "frontend_out"
    return str(candidate) if candidate.is_dir() else None


def _pick_port(preferred: int) -> int:
    """preferred 可用就用它；被占用（或傳 0）就讓 OS 配一個空埠。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    augment_path_for_gui()

    static_dir = _resolve_static_dir()
    if static_dir:
        os.environ["AINOTE_STATIC_DIR"] = static_dir

    try:
        preferred = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("AINOTE_PORT", "8710"))
    except ValueError:
        preferred = 8710
    port = _pick_port(preferred)

    # Tauri 讀 stdout 這一行取得實際 port（先印再啟動；就緒與否由 /health 輪詢判定）
    print(f"AINOTE_READY port={port}", flush=True)

    # 不用 "app.main:app" 字串（PyInstaller 靜態分析看不到、凍結後 ModuleNotFoundError）；
    # 且必須等 AINOTE_STATIC_DIR 設定完才 import——靜態掛載在 app.main import 時求值
    from app.main import app as fastapi_app
    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
