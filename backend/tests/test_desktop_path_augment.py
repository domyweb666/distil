"""
Smoke test：macOS GUI 啟動時的 PATH 補齊（app.desktop_env.augment_path_for_gui）。

背景：Finder/Dock 啟動的 app 只繼承系統最小 PATH、不讀 .zshrc，
導致 shutil.which("claude") 找不到、首頁一直卡「AI 未設定」。
這裡只測純邏輯：monkeypatch 掉 platform / home / PATH，用 tmp_path 當假檔案系統。
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import desktop_env


def _run_on_fake_macos(monkeypatch, home: Path, path_value: str):
    monkeypatch.setattr(desktop_env.sys, "platform", "darwin")
    monkeypatch.setattr(desktop_env.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("PATH", path_value)
    desktop_env.augment_path_for_gui()
    return os.environ["PATH"].split(os.pathsep)


SYS_PATH = os.pathsep.join(["/usr/bin", "/bin"])  # 用平台 pathsep，與函式一致


def test_prepends_existing_local_bin(monkeypatch, tmp_path):
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)

    parts = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)

    assert parts[0] == str(local_bin)          # 補在最前面（優先於系統路徑）
    assert "/usr/bin" in parts and "/bin" in parts  # 原有的不丟


def test_skips_missing_dirs(monkeypatch, tmp_path):
    # home 底下什麼都沒建 → 沒有可補的 home 目錄
    parts = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)

    assert str(tmp_path / ".local" / "bin") not in parts
    assert str(tmp_path / ".claude" / "local") not in parts


def test_no_duplicate_when_already_in_path(monkeypatch, tmp_path):
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)

    parts = _run_on_fake_macos(monkeypatch, tmp_path, os.pathsep.join([str(local_bin), "/usr/bin"]))

    assert parts.count(str(local_bin)) == 1    # 已在 PATH 就不重複塞


def test_nvm_versions_newest_first(monkeypatch, tmp_path):
    # nvm：claude 可能裝在任一版 node 底下 → 全部補進來，新版排前面
    for ver in ("v18.20.3", "v22.4.0", "v20.11.1"):
        (tmp_path / ".nvm" / "versions" / "node" / ver / "bin").mkdir(parents=True)

    parts = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)

    nvm_root = tmp_path / ".nvm" / "versions" / "node"
    expected = [str(nvm_root / v / "bin") for v in ("v22.4.0", "v20.11.1", "v18.20.3")]
    got = [p for p in parts if str(nvm_root) in p]
    assert got == expected


def test_node_manager_dirs_added(monkeypatch, tmp_path):
    pnpm = tmp_path / "Library" / "pnpm"
    volta = tmp_path / ".volta" / "bin"
    fnm = tmp_path / "Library" / "Application Support" / "fnm" / "node-versions" / "v20.0.0" / "installation" / "bin"
    for d in (pnpm, volta, fnm):
        d.mkdir(parents=True)

    parts = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)

    assert str(pnpm) in parts
    assert str(volta) in parts
    assert str(fnm) in parts


def test_idempotent_rescan(monkeypatch, tmp_path):
    # 偵測端點每次呼叫都會重掃：跑兩次 PATH 不得長出重複項
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    parts_first = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)

    desktop_env.augment_path_for_gui()
    parts_second = os.environ["PATH"].split(os.pathsep)

    assert parts_first == parts_second


def test_install_after_launch_detected_on_rescan(monkeypatch, tmp_path):
    # 使用者開著 app 才裝 claude：第一次掃沒有、裝完重掃就要補進來（免重開 app）
    parts = _run_on_fake_macos(monkeypatch, tmp_path, SYS_PATH)
    local_bin = tmp_path / ".local" / "bin"
    assert str(local_bin) not in parts

    local_bin.mkdir(parents=True)
    desktop_env.augment_path_for_gui()

    assert str(local_bin) in os.environ["PATH"].split(os.pathsep)


def test_noop_on_other_platforms(monkeypatch, tmp_path):
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    monkeypatch.setattr(desktop_env.sys, "platform", "linux")
    monkeypatch.setattr(desktop_env.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("PATH", SYS_PATH)

    desktop_env.augment_path_for_gui()

    assert os.environ["PATH"] == SYS_PATH  # darwin / win32 以外完全不動


# ---------- Windows：registry PATH 重掃 ----------
# 只能在真 Windows 跑：測試資料是 C:\... 路徑，POSIX 的 pathsep 是「:」，
# split 會把磁碟機字母切碎（CI 的 ubuntu runner 2026-07 踩過）。
win_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows 路徑語意，POSIX 跑不了")

WIN_SYS_PATH = os.pathsep.join([r"C:\Windows\system32", r"C:\Windows"])


def _run_on_fake_windows(monkeypatch, tmp_path, registry_entries, path_value=WIN_SYS_PATH):
    monkeypatch.setattr(desktop_env.sys, "platform", "win32")
    monkeypatch.setattr(desktop_env.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(desktop_env, "_windows_registry_path", lambda: list(registry_entries))
    # 讓 known 目錄（%APPDATA%\npm 等）都指向 tmp_path 底下，測試可控
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    monkeypatch.setenv("PATH", path_value)
    desktop_env.augment_path_for_gui()
    return os.environ["PATH"].split(os.pathsep)


@win_only
def test_win_appends_new_registry_dir(monkeypatch, tmp_path):
    # 開著 app 才裝 node/claude：registry 有新目錄、進程 PATH 沒有 → 補在尾端
    npm_dir = tmp_path / "npm-global"
    npm_dir.mkdir()

    parts = _run_on_fake_windows(monkeypatch, tmp_path, [str(npm_dir)])

    assert parts[-1] == str(npm_dir)                 # append，不 shadow 系統目錄
    assert parts[0] == r"C:\Windows\system32"        # 原有順序不動


@win_only
def test_win_skips_missing_and_dedupes_case_insensitive(monkeypatch, tmp_path):
    real_dir = tmp_path / "Tools"
    real_dir.mkdir()
    already = str(real_dir).upper()  # Windows PATH 大小寫不敏感

    parts = _run_on_fake_windows(
        monkeypatch, tmp_path,
        [str(real_dir), str(tmp_path / "not-there")],
        path_value=os.pathsep.join([r"C:\Windows\system32", already]),
    )

    assert str(tmp_path / "not-there") not in parts          # 不存在的不補
    lowered = [p.lower() for p in parts]
    assert lowered.count(str(real_dir).lower()) == 1         # 大小寫不同視為同一目錄


@win_only
def test_win_expands_registry_percent_vars(monkeypatch, tmp_path):
    # registry 的 REG_EXPAND_SZ 常存 %APPDATA%\npm 這種原始字串
    npm_dir = tmp_path / "AppData" / "Roaming" / "npm"
    npm_dir.mkdir(parents=True)

    parts = _run_on_fake_windows(monkeypatch, tmp_path, [r"%APPDATA%\npm"])

    assert str(npm_dir) in parts


@win_only
def test_win_known_npm_dir_added_without_registry(monkeypatch, tmp_path):
    # registry 讀不到也要補常見安裝位置（%APPDATA%\npm 是 claude.cmd 所在）
    npm_dir = tmp_path / "AppData" / "Roaming" / "npm"
    npm_dir.mkdir(parents=True)

    parts = _run_on_fake_windows(monkeypatch, tmp_path, [])

    assert str(npm_dir) in parts


def test_run_desktop_delegates_to_desktop_env():
    # run_desktop 入口用的必須是同一份邏輯（改一處兩處都生效）
    import run_desktop
    assert run_desktop.augment_path_for_gui is desktop_env.augment_path_for_gui
