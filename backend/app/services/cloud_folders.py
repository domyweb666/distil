"""找出這台電腦上已經裝好的雲端同步資料夾。

筍記不跟任何一家雲端的 API 往來：只要那家的桌面程式會在硬碟上長出一個資料夾，
把快照放進去就會自己同步。這裡只負責認出常見幾家的位置，認不出來的由使用者自己選。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

# Google 雲端硬碟的根目錄名稱跟著帳號語言走
_GOOGLE_ROOTS = ("My Drive", "我的雲端硬碟", "我的云端硬盘", "マイドライブ")


def _dropbox(home: Path) -> list[Path]:
    infos = [home / ".dropbox" / "info.json"]
    for var in ("APPDATA", "LOCALAPPDATA"):
        if os.environ.get(var):
            infos.append(Path(os.environ[var]) / "Dropbox" / "info.json")
    found: list[Path] = []
    for info in infos:
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
            found += [Path(acc["path"]) for acc in data.values() if isinstance(acc, dict) and acc.get("path")]
        except (OSError, ValueError, AttributeError):
            continue
    return found + [home / "Dropbox"]


def _onedrive(home: Path) -> list[Path]:
    paths = [Path(os.environ[v]) for v in ("OneDriveConsumer", "OneDriveCommercial", "OneDrive") if os.environ.get(v)]
    return paths + [home / "OneDrive"]


def _fixed_drives() -> list[Path]:
    """只看本機磁碟：斷線的網路磁碟機一碰就會卡好幾十秒。Google 雲端硬碟掛出來的也算本機磁碟。"""
    if sys.platform != "win32":
        return []
    import ctypes
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    roots = [f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i)]
    return [Path(r) for r in roots if k32.GetDriveTypeW(ctypes.c_wchar_p(r)) == 3]


def _google(home: Path) -> list[Path]:
    return [base / name for base in [*_fixed_drives(), home] for name in _GOOGLE_ROOTS]


def _icloud(home: Path) -> list[Path]:
    return [home / "iCloudDrive", home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"]


def _mac_cloud_storage(home: Path) -> list[tuple[str, str, Path]]:
    """macOS 12 起各家都搬進 ~/Library/CloudStorage/<服務>-<帳號>。"""
    try:
        entries = sorted(p for p in (home / "Library" / "CloudStorage").iterdir() if p.is_dir())
    except OSError:
        return []
    out = []
    for p in entries:
        if p.name.startswith("GoogleDrive"):
            out += [("google", "Google 雲端硬碟", p / n) for n in _GOOGLE_ROOTS]
        elif p.name.startswith("OneDrive"):
            out.append(("onedrive", "OneDrive", p))
        elif p.name.startswith("Dropbox"):
            out.append(("dropbox", "Dropbox", p))
        elif p.name.startswith("Box"):
            out.append(("box", "Box", p))
    return out


def detect(home: Path | None = None) -> list[dict]:
    home = home or Path.home()
    candidates: list[tuple[str, str, Path]] = []
    candidates += [("dropbox", "Dropbox", p) for p in _dropbox(home)]
    candidates += [("google", "Google 雲端硬碟", p) for p in _google(home)]
    candidates += [("onedrive", "OneDrive", p) for p in _onedrive(home)]
    candidates += [("icloud", "iCloud 雲碟", p) for p in _icloud(home)]
    candidates += _mac_cloud_storage(home)
    candidates += [
        ("box", "Box", home / "Box"),
        ("mega", "MEGA", home / "MEGA"),
        ("nextcloud", "Nextcloud", home / "Nextcloud"),
        ("synology", "Synology Drive", home / "SynologyDrive"),
    ]
    out, seen = [], set()
    for key, name, path in candidates:
        try:
            if not path.is_dir():
                continue
            real = os.path.normcase(os.path.realpath(path))
        except OSError:
            continue
        if real in seen:
            continue
        seen.add(real)
        out.append({"key": key, "name": name, "path": str(path)})
    return out


_PICK_WINDOWS = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false; Opacity=0; StartPosition='CenterScreen'}
$owner.Show(); $owner.Activate()
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = '選一個會同步到雲端的資料夾'
if ($d.ShowDialog($owner) -eq 'OK') { [Console]::Write($d.SelectedPath) }
$owner.Close()
"""


def pick_folder() -> str | None:
    """開系統的選資料夾視窗（會等到使用者選完）。取消回 None；開不起來丟 OSError。"""
    if sys.platform == "win32":
        import base64
        encoded = base64.b64encode(_PICK_WINDOWS.encode("utf-16-le")).decode()
        cmd = ["powershell.exe", "-NoProfile", "-STA", "-EncodedCommand", encoded]
        flags = 0x08000000  # CREATE_NO_WINDOW
    elif sys.platform == "darwin":
        cmd = ["osascript", "-e", 'POSIX path of (choose folder with prompt "選一個會同步到雲端的資料夾")']
        flags = 0
    else:
        raise OSError("這個系統沒有選資料夾視窗，請直接貼上路徑")
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=flags)
    except subprocess.TimeoutExpired:
        return None
    err = r.stderr.decode("utf-8", "replace")
    if r.returncode != 0 and "-128" not in err:      # macOS 按取消是錯誤碼 -128
        raise OSError("請改用貼上路徑")
    return r.stdout.decode("utf-8", "replace").strip() or None
