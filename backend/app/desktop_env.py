"""GUI 進程的 PATH 補齊（macOS + Windows）。

GUI 進程拿到的 PATH 是啟動當下的快照：
- macOS：Finder/Dock 啟動的 app 只繼承系統最小 PATH（/usr/bin:/bin:...），不讀
  .zshrc，claude / node 裝在哪都找不到 → 首頁永遠卡「AI 未設定」
- Windows：GUI 會繼承使用者 PATH，但使用者「開著 Distil 才去裝 node + claude」時，
  安裝器只更新 registry，跑到一半的進程拿不到 → 偵測失敗到重開 app 為止

呼叫時機：
- 啟動時（run_desktop）跑一次，早於 app.main import
- 每次偵測（claude_code_available / codex resolve_command / GET /env）前再跑，
  使用者開著 Distil 才裝 CLI 也能立刻偵測到，不用重開 app

冪等且便宜（幾個 stat + 兩個 glob；Windows 多兩次 registry 讀取）；
其他平台直接 return。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def augment_path_for_gui() -> None:
    if sys.platform == "darwin":
        _augment_darwin()
    elif sys.platform == "win32":
        _augment_windows()


# ---------- macOS ----------

def _node_version_key(name: str) -> tuple[int, ...]:
    """nvm / fnm 目錄名形如 v18.20.3，轉數字 tuple 排序用（非數字段當 0）。"""
    return tuple(int(x) if x.isdigit() else 0 for x in name.lstrip("v").split("."))


def _augment_darwin() -> None:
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
    # prepend：系統最小 PATH 裡沒有這些目錄，使用者裝的要壓過系統路徑
    prepend = [str(p) for p in candidates if p.is_dir() and str(p) not in existing]
    if prepend:
        os.environ["PATH"] = os.pathsep.join(prepend + existing)


# ---------- Windows ----------

def _windows_registry_path() -> list[str]:
    """讀 registry 裡最新的 PATH（使用者 + 系統）。安裝器（node、claude 等）改的是
    registry；已在跑的進程只有靠這裡才拿得到新目錄。"""
    import winreg
    entries: list[str] = []
    for hive, subkey in (
        (winreg.HKEY_CURRENT_USER, "Environment"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    ):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "Path")
        except OSError:
            continue
        entries += str(value).split(os.pathsep)
    return entries


def _windows_candidates() -> list[str]:
    dirs = _windows_registry_path()
    home = Path.home()
    appdata = os.environ.get("APPDATA", "")
    localappdata = os.environ.get("LOCALAPPDATA", "")
    known = [
        str(Path(appdata) / "npm") if appdata else "",             # npm 全域（claude.cmd）
        str(home / ".local" / "bin"),                              # 官方 native 安裝器
        str(Path(localappdata) / "pnpm") if localappdata else "",  # pnpm 全域
        str(Path(localappdata) / "Volta" / "bin") if localappdata else "",
        str(home / ".bun" / "bin"),
    ]
    dirs += [d for d in known if d]
    return [os.path.expandvars(d).strip() for d in dirs if d and d.strip()]


def _augment_windows() -> None:
    current = os.environ.get("PATH", "")
    # append 不 prepend：現有 PATH 已含系統目錄，補進來的目錄不該 shadow system32
    existing = {p.rstrip("\\").lower() for p in current.split(os.pathsep) if p}
    add: list[str] = []
    for d in _windows_candidates():
        norm = d.rstrip("\\").lower()
        if norm in existing or not os.path.isdir(d):
            continue
        existing.add(norm)
        add.append(d)
    if add:
        os.environ["PATH"] = (current + os.pathsep if current else "") + os.pathsep.join(add)
