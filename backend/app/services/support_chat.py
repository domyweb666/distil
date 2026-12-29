"""支援對話：把使用者寫給多米的訊息轉送到官網（契約：domyweb 的 docs/支援對話-API.md）。

前端只打本機後端，由這裡連官網。官網沒開 CORS，裝置代碼也不該出現在前端。

三條規則：
1. 沒傳過訊息（沒有裝置代碼）就完全不連官網。讀取類的函式在發請求之前就回空的。
2. 裝置代碼在第一次真的傳送時才產生，只留在這支模組和它的檔案裡，不回給前端、不寫進 log。
3. 只轉送契約裡那五支。網址由這裡的常數組出來，呼叫端給不了網址；附圖路徑先驗格式。

代碼存在 ~/.ainote/support-chat.json：
- 不放 data_dir：那裡是筆記庫，使用者會備份、搬到雲端資料夾、交給別人。
- 不放 config.json：那個檔除錯時常被整份貼出去。
外流等於別人能讀你的對話、用你的名義寫訊息。檔案不在安裝目錄裡，升級、重裝都還在。
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import platform
import re
import secrets
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps

from app import config

logger = logging.getLogger(__name__)

APP_SLUG = "sunji"
SITE_URL = "https://domyweb.org"

BODY_MAX = 4000
ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024
# 使用者選的原圖可以大一點，送出前會縮小；再大就不讀了
SOURCE_IMAGE_MAX_BYTES = 30 * 1024 * 1024
SOURCE_IMAGE_MAX_PIXELS = 100_000_000
IMAGE_MAX_SIDE = 2560

_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID_RE = re.compile(_UUID)
_CLIENT_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_FILE_RE = re.compile(_UUID + r"\.(png|jpg|webp|gif)")
_AFTER_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:?\d{2})")
_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class SupportChatError(Exception):
    """code 給前端判斷，message 直接顯示給使用者。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# ── 官網網址 ─────────────────────────────────────────────────────


def _base_url() -> str:
    """固定是官網。開發時可以用 SUNJI_SUPPORT_BASE_URL 指到本機的假伺服器，
    只認 127.0.0.1／localhost；打包版不看這個變數，免得代碼被騙去別的地方。"""
    override = os.environ.get("SUNJI_SUPPORT_BASE_URL", "").rstrip("/")
    if override and not getattr(sys, "frozen", False):
        if urlsplit(override).hostname in ("127.0.0.1", "localhost"):
            return override
        logger.warning("[support] SUNJI_SUPPORT_BASE_URL 只能指到本機，已忽略")
    return SITE_URL


# ── 本機狀態（裝置代碼、同意）────────────────────────────────────


_state_lock = threading.Lock()


def _state_file() -> Path:
    return config._BOOTSTRAP_DIR / "support-chat.json"


def _read_state() -> dict:
    path = _state_file()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        # 檔案在但讀不到（被鎖住、沒權限）：不能當成沒有，否則會產生新代碼蓋掉舊的，
        # 以前的對話就再也找不回來
        logger.error("[support] 讀不到 support-chat.json：%s", type(exc).__name__)
        raise SupportChatError(
            500, "state_unreadable", "讀不到這台電腦存的對話代碼。把筍記關掉重開，再試一次。"
        ) from exc
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    logger.error("[support] support-chat.json 毀損，改名為 .corrupt 保留現場")
    os.replace(path, path.with_suffix(".json.corrupt"))
    return {}


def _write_state(data: dict) -> None:
    path = _state_file()
    tmp = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 只給自己讀（Windows 靠使用者資料夾本身的權限）
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)
    except OSError as exc:
        logger.error("[support] 寫不進 support-chat.json：%s", type(exc).__name__)
        raise SupportChatError(
            500, "state_unwritable", "這台電腦存不了對話代碼，訊息還沒送出。看一下磁碟是不是滿了。"
        ) from exc


def _token() -> str | None:
    with _state_lock:
        token = _read_state().get("token")
    return token if isinstance(token, str) and _TOKEN_RE.fullmatch(token) else None


def _token_for_sending() -> str:
    """傳送用：沒有就產生一個，先存好才拿去用。"""
    with _state_lock:
        state = _read_state()
        token = state.get("token")
        if isinstance(token, str) and _TOKEN_RE.fullmatch(token):
            return token
        token = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        state["token"] = token
        _write_state(state)
        return token


def local_state() -> dict:
    """給前端看的本機狀態。只說有沒有，不給代碼。"""
    with _state_lock:
        state = _read_state()
    return {"started": bool(state.get("token")), "consented": bool(state.get("consented_at"))}


def give_consent() -> None:
    with _state_lock:
        state = _read_state()
        if not state.get("consented_at"):
            state["consented_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            _write_state(state)


# ── 裝置資訊：拿不到就不送 ───────────────────────────────────────


def _app_version() -> str | None:
    """版本號只有一個來源：tauri.conf.json。打包時由 spec 帶進 app-meta/。"""
    bundled = getattr(sys, "_MEIPASS", None)
    path = (
        Path(bundled) / "app-meta" / "tauri.conf.json"
        if bundled
        else Path(__file__).resolve().parents[3] / "desktop" / "src-tauri" / "tauri.conf.json"
    )
    try:
        version = json.loads(path.read_text(encoding="utf-8")).get("version")
        return version if isinstance(version, str) else None
    except (OSError, ValueError):
        return None


def _windows_label(build: int) -> str:
    """Windows 11 的主版號還是 10，要看 build。"""
    return f"Windows {11 if build >= 22000 else 10} ({build})"


def _os_version() -> str | None:
    if sys.platform == "win32":
        # 不看 platform_version：那是 kernel32.dll 的檔案版本，會停在舊的 build
        return _windows_label(sys.getwindowsversion().build)
    if sys.platform == "darwin":
        version = platform.mac_ver()[0]
        # 舊 SDK 編出來的 Python 在新系統上一律拿到 10.16
        if not version or version.startswith("10.16"):
            version = _mac_output(["/usr/bin/sw_vers", "-productVersion"])
        return f"macOS {version}" if version else None
    return None


def _device_model() -> str | None:
    machine = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine) or None


def _locale() -> str | None:
    if sys.platform == "win32":
        import ctypes

        buf = ctypes.create_unicode_buffer(85)
        return buf.value or None if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85) else None
    if sys.platform == "darwin":
        # GUI 啟動的進程沒有 LANG，要問系統設定
        raw = _mac_output(["/usr/bin/defaults", "read", "-g", "AppleLocale"])
        return raw.split("@")[0].replace("_", "-") if raw else None
    return None


def _mac_output(cmd: list[str]) -> str:
    env = {**os.environ, "SYSTEM_VERSION_COMPAT": "0"}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5, env=env).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


@lru_cache(maxsize=1)
def device_info() -> dict[str, str]:
    info = {}
    for key, read in (
        ("app_version", _app_version),
        ("os_version", _os_version),
        ("device_model", _device_model),
        ("locale", _locale),
    ):
        try:
            value = read()
        except Exception as exc:  # 少一項裝置資訊不能擋住訊息
            logger.warning("[support] 讀不到 %s：%s", key, type(exc).__name__)
            continue
        if value:
            info[key] = value[:64]
    return info


# ── 附圖 ─────────────────────────────────────────────────────────


def prepare_image(raw: bytes) -> tuple[bytes, str, str]:
    """縮小、重新編碼，回 (內容, 檔名, content type)。

    只把像素搬到新的圖上，拍照位置、相機這些附帶資料都不會跟著走。
    會動的 GIF 只留第一格。
    """
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP", "GIF")) as src:
            if src.width * src.height > SOURCE_IMAGE_MAX_PIXELS:
                raise SupportChatError(413, "attachment_too_large", "這張圖太大了，裁小一點再附上。")
            lossless = src.format in ("PNG", "GIF")
            upright = ImageOps.exif_transpose(src)
            has_alpha = "A" in upright.getbands() or "transparency" in upright.info
            pixels = upright.convert("RGBA" if has_alpha else "RGB")
    except SupportChatError:
        raise
    except Exception as exc:
        raise SupportChatError(
            422, "unsupported_attachment", "這個檔讀不出圖片。請附 PNG、JPG、WebP 或 GIF。"
        ) from exc

    pixels.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE), Image.Resampling.LANCZOS)
    clean = Image.new(pixels.mode, pixels.size)
    clean.paste(pixels)

    # 螢幕截圖存 PNG 字才清楚；照片或 PNG 還是太大就用 JPEG
    if lossless:
        out = io.BytesIO()
        clean.save(out, "PNG", optimize=True)
        if out.tell() <= ATTACHMENT_MAX_BYTES:
            return out.getvalue(), "screenshot.png", "image/png"

    if clean.mode == "RGBA":
        flat = Image.new("RGB", clean.size, "white")
        flat.paste(clean, mask=clean.getchannel("A"))
        clean = flat
    for quality in (88, 75, 60, 40):
        out = io.BytesIO()
        clean.save(out, "JPEG", quality=quality, optimize=True)
        if out.tell() <= ATTACHMENT_MAX_BYTES:
            return out.getvalue(), "screenshot.jpg", "image/jpeg"
    raise SupportChatError(413, "attachment_too_large", "這張圖縮小後還是超過 5MB，裁小一點再附上。")


# ── 連官網 ───────────────────────────────────────────────────────

_NOT_FOUND = (404, "not_found", "這則回報已經不在了。")

# 測試換成 httpx.MockTransport 用
_transport: httpx.AsyncBaseTransport | None = None


def _windows_socks_proxy(host: str) -> str | None:
    """Windows 的代理設定只填 SOCKS 時，沒寫是哪一版，Python 一律標成 socks4://，httpx 不收。
    現在的代理程式大多收 SOCKS5，改用它連；其他情況回 None，讓 httpx 照原本的規則找代理。"""
    if sys.platform != "win32" or urllib.request.getproxies_environment():
        return None
    url = urllib.request.getproxies().get("https", "")
    if not url.startswith("socks4://") or urllib.request.proxy_bypass(host):
        return None
    return "socks5://" + url.removeprefix("socks4://")


async def _request(method: str, path: str, token: str, **kwargs) -> httpx.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": f"Sunji/{device_info().get('app_version', 'dev')}",
    }
    # 有附圖時上傳可能要一陣子
    timeout = httpx.Timeout(60 if "files" in kwargs else 20, connect=10)
    base_url = _base_url()
    try:
        proxy = None if _transport else _windows_socks_proxy(urlsplit(base_url).hostname or "")
        # follow_redirects 維持關閉：代碼只能交給官網，不能跟著轉址走
        async with httpx.AsyncClient(
            base_url=base_url, timeout=timeout, transport=_transport, proxy=proxy, follow_redirects=False
        ) as client:
            return await client.request(method, path, headers=headers, **kwargs)
    except httpx.TimeoutException as exc:
        raise SupportChatError(504, "timed_out", "連線太久沒有回應，等一下再試一次。") from exc
    except Exception as exc:
        # 不只 httpx.HTTPError：代理設定用不了時，丟的是 ImportError（少 socksio）、ValueError
        # （不認得的代理種類）、httpx.InvalidURL 或 socksio 自己的錯誤
        logger.warning("[support] 連不上官網：%s", type(exc).__name__)
        raise SupportChatError(
            502, "offline", "連不上 domyweb.org。看一下網路有沒有通，再試一次。"
        ) from exc


def _json_or_raise(res: httpx.Response) -> dict:
    try:
        data = res.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = {}
    if res.is_success and data.get("ok") is True:
        return data

    code, message = data.get("code"), data.get("message")
    if not res.is_success and isinstance(code, str) and isinstance(message, str) and message:
        raise SupportChatError(res.status_code, code, message)
    # 以下都不是官網 API 自己的格式，例如 Cloudflare 擋下來的 429 是一整頁 HTML
    if res.status_code == 429:
        raise SupportChatError(429, "rate_limited", "傳得太快了，等一分鐘再試一次。")
    if res.status_code >= 500:
        raise SupportChatError(503, "unavailable", "官網暫時有狀況，等一下再試一次。")
    raise SupportChatError(502, "bad_response", "官網的回應看不懂，等一下再試一次。")


async def unread() -> dict:
    token = _token()
    if token is None:
        return {"ok": True, "unread": 0, "conversations": []}
    return _json_or_raise(
        await _request("GET", "/api/support/unread/", token, params={"app": APP_SLUG})
    )


async def conversations() -> dict:
    token = _token()
    if token is None:
        return {"ok": True, "conversations": []}
    return _json_or_raise(
        await _request("GET", "/api/support/conversations/", token, params={"app": APP_SLUG})
    )


async def messages(conversation_id: str, after: str = "") -> dict:
    """拉一張工單的訊息。官網會同時把它記成已讀，只在使用者真的打開那張時呼叫。"""
    token = _token()
    if token is None or not _UUID_RE.fullmatch(conversation_id):
        raise SupportChatError(*_NOT_FOUND)
    params = {"app": APP_SLUG, "conversation_id": conversation_id}
    if after:
        if not _AFTER_RE.fullmatch(after):
            raise SupportChatError(422, "invalid_after", "時間格式不對。")
        params["after"] = after
    return _json_or_raise(await _request("GET", "/api/support/messages/", token, params=params))


async def send(
    body: str, client_id: str, conversation_id: str = "", image: bytes | None = None
) -> dict:
    """送一則訊息。失敗重送要用同一個 client_id，官網靠它認出同一則。"""
    # 瀏覽器送表單時把換行變成 \r\n，換回來再算字數，才跟畫面上的一樣
    body = body.replace("\r\n", "\n").strip()
    if not _CLIENT_ID_RE.fullmatch(client_id):
        raise SupportChatError(422, "invalid_client_id", "訊息代碼格式不對。")
    if conversation_id and not _UUID_RE.fullmatch(conversation_id):
        raise SupportChatError(*_NOT_FOUND)
    if not body and not image:
        raise SupportChatError(422, "empty_message", "寫幾個字或附一張圖再傳。")
    # 官網用 JavaScript 的 length 算，一個 emoji 算兩個字
    if len(body.encode("utf-16-le", "surrogatepass")) // 2 > BODY_MAX:
        raise SupportChatError(422, "body_too_long", f"一則最多 {BODY_MAX} 字，分兩則傳。")
    if not local_state()["consented"]:
        raise SupportChatError(403, "consent_required", "要先同意才會傳送。")

    fields = {"app": APP_SLUG, "body": body, "client_id": client_id}
    if conversation_id:
        fields["conversation_id"] = conversation_id
    # 圖有問題要在產生代碼之前就擋下來
    prepared = await asyncio.to_thread(prepare_image, image) if image else None
    fields.update(await asyncio.to_thread(device_info))

    token = _token_for_sending()
    if prepared:
        content, name, mime = prepared
        res = await _request(
            "POST", "/api/support/messages/", token,
            data=fields, files={"attachment": (name, content, mime)},
        )
    else:
        res = await _request("POST", "/api/support/messages/", token, json=fields)
    return _json_or_raise(res)


async def attachment(conversation_id: str, filename: str) -> tuple[bytes, str]:
    token = _token()
    if token is None or not _UUID_RE.fullmatch(conversation_id) or not _FILE_RE.fullmatch(filename):
        raise SupportChatError(404, "not_found", "圖片讀不出來。")
    res = await _request("GET", f"/api/support/attachment/{conversation_id}/{filename}/", token)
    mime = res.headers.get("content-type", "").split(";")[0].strip().lower()
    if res.status_code == 404:
        raise SupportChatError(404, "not_found", "這張圖已經不在了。")
    if not res.is_success or mime not in _IMAGE_TYPES:
        raise SupportChatError(502, "bad_response", "圖片讀不出來。")
    return res.content, mime
