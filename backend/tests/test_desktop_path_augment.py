"""
Smoke test：macOS GUI 啟動時的 PATH 補齊（run_desktop._augment_path_macos）。

背景：Finder/Dock 啟動的 app 只繼承系統最小 PATH、不讀 .zshrc，
導致 shutil.which("claude") 找不到、首頁一直卡「AI 未設定」。
這裡只測純邏輯：monkeypatch 掉 platform / home / PATH，不碰真檔案系統。
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_desktop


def _run_on_fake_macos(monkeypatch, home: Path, path_value: str):
    monkeypatch.setattr(run_desktop.sys, "platform", "darwin")
    monkeypatch.setattr(run_desktop.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("PATH", path_value)
    run_desktop._augment_path_macos()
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


def test_noop_off_darwin(monkeypatch, tmp_path):
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    monkeypatch.setattr(run_desktop.sys, "platform", "win32")
    monkeypatch.setattr(run_desktop.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("PATH", SYS_PATH)

    run_desktop._augment_path_macos()

    assert os.environ["PATH"] == SYS_PATH  # 非 macOS 完全不動
