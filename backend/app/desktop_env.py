"""macOS GUI 進程的 PATH 補齊。

Finder/Dock 啟動的 app 只繼承系統最小 PATH（/usr/bin:/bin:...），不讀 .zshrc，
所以 shutil.which("claude") 與 Agent SDK spawn claude 都會撲空、首頁一直卡
「AI 未設定」。這裡把 claude / codex / node 的常見安裝位置補進 os.environ["PATH"]：

- 啟動時（run_desktop）呼叫一次，早於 app.main import
- 每次偵測（claude_code_available / codex resolve_command / GET /env）前再呼叫，
  使用者開著 Distil 才去裝 claude 也能立刻偵測到，不用重開 app

冪等且便宜（幾個 stat + 兩個 glob）；非 darwin 直接 return。
Windows 不需要：npm 全域目錄本來就在使用者 PATH，GUI 進程會繼承。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _node_version_key(name: str) -> tuple[int, ...]:
    """nvm / fnm 目錄名形如 v18.20.3，轉數字 tuple 排序用（非數字段當 0）。"""
    return tuple(int(x) if x.isdigit() else 0 for x in name.lstrip("v").split("."))


def augment_path_for_gui() -> None:
    if sys.platform != "darwin":
        return
    home = Path.home()
    candidates: list[Path] = [
        home / ".local" / "bin",       # 官方 native 安裝器（curl … install.sh）
        home / ".claude" / "local",    # claude 自帶 local 安裝（migrate-installer）
        Path("/opt/homebrew/bin"),     # Apple Silicon Homebrew / npm 全域
        Path("/usr/local/bin"),        # Intel Homebrew / npm 全域
        home / ".npm-global" / "bin",  # npm prefix 常見自訂位置
        home / "Library" / "pnpm",     # pnpm 全域 bin
        home / ".volta" / "bin",       # volta
        home / ".bun" / "bin",         # bun
    ]
    # nvm / fnm：每個 node 版本各自帶 bin，claude 裝在哪一版說不準 → 全補、新版在前
    candidates += sorted(
        (home / ".nvm" / "versions" / "node").glob("*/bin"),
        key=lambda p: _node_version_key(p.parent.name),
        reverse=True,
    )
    candidates += sorted(
        (home / "Library" / "Application Support" / "fnm" / "node-versions").glob(
            "*/installation/bin"
        ),
        key=lambda p: _node_version_key(p.parent.parent.name),
        reverse=True,
    )

    current = os.environ.get("PATH", "")
    existing = current.split(os.pathsep) if current else []
    prepend = [str(p) for p in candidates if p.is_dir() and str(p) not in existing]
    if prepend:
        os.environ["PATH"] = os.pathsep.join(prepend + existing)
