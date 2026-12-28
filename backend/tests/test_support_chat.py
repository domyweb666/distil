"""支援對話的轉送層：不碰真的官網（httpx.MockTransport）、不碰真的 ~/.ainote。"""
import io
import json
import re
import socket
import sqlite3
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config
from app.api.v1 import backup, support
from app.services import support_chat

CONV = "d0a2729d-2864-4ff2-8b31-21b27886c57a"
FILE = "5d99e8a2-1111-4222-8333-444455556666.png"
OURS = {"X-Sunji-Support": "1"}
P = "/api/v1/support"


class FakeSite:
    """記下每個送到官網的請求；respond 可換成別的回應。照契約用 client_id 去重。"""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.respond = None
        self.saved: dict[str, dict] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        if self.respond:
            return self.respond(request)
        path = request.url.path
        if path == "/api/support/unread/":
            return httpx.Response(200, json={"ok": True, "unread": 1, "conversations": []})
        if path == "/api/support/conversations/":
            return httpx.Response(200, json={"ok": True, "conversations": []})
        if path.startswith("/api/support/attachment/"):
            return httpx.Response(200, content=b"img", headers={"content-type": "image/png"})
        if request.method == "GET":
            return httpx.Response(200, json={"ok": True, "conversation": {}, "messages": []})
        cid = json.loads(request.content)["client_id"]
        self.saved.setdefault(cid, {"id": f"m{len(self.saved) + 1}", "client_id": cid})
        return httpx.Response(
            200, json={"ok": True, "message": self.saved[cid], "conversation": {"id": CONV}}
        )


@pytest.fixture
def site(monkeypatch, tmp_path):
    fake = FakeSite()
    monkeypatch.setattr(config, "_BOOTSTRAP_DIR", tmp_path)
    monkeypatch.setattr(support_chat, "_transport", httpx.MockTransport(fake))
    monkeypatch.delenv("SUNJI_SUPPORT_BASE_URL", raising=False)
    return fake


@pytest.fixture
def client(site):
    app = FastAPI()
    app.include_router(support.router, prefix=P)
    return TestClient(app, base_url="http://127.0.0.1:8710", headers=OURS)


def _send(client, client_id="c-1", **extra):
    return client.post(f"{P}/messages", data={"body": "匯入壞了", "client_id": client_id, **extra})


def _png(size=(40, 30), color="red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


# ── 沒傳過就不連網 ───────────────────────────────────────────────


def test_nothing_reaches_the_site_before_first_message(client, site, tmp_path):
    assert client.get(f"{P}/state").json() == {"ok": True, "started": False, "consented": False}
    assert client.get(f"{P}/unread").json() == {"ok": True, "unread": 0, "conversations": []}
    assert client.get(f"{P}/conversations").json() == {"ok": True, "conversations": []}
    assert client.get(f"{P}/messages", params={"conversation_id": CONV}).status_code == 404
    assert client.get(f"{P}/attachment/{CONV}/{FILE}").status_code == 404
    # 同意了但還沒真的傳，也不連、也還沒有代碼
    client.post(f"{P}/consent")
    client.get(f"{P}/unread")
    assert site.requests == []
    assert "token" not in json.loads((tmp_path / "support-chat.json").read_text("utf-8"))


def test_send_without_consent_is_refused(client, site, tmp_path):
    res = _send(client)
    assert (res.status_code, res.json()["code"]) == (403, "consent_required")
    assert site.requests == []
    assert not (tmp_path / "support-chat.json").exists()


@pytest.mark.parametrize("data,code", [
    ({"body": "  "}, "empty_message"),
    ({"body": "字" * 4001}, "body_too_long"),
    ({"body": "😀" * 2001}, "body_too_long"),  # 官網用 UTF-16 長度算
    ({"client_id": "有中文"}, "invalid_client_id"),
    ({"conversation_id": "../unread"}, "not_found"),
])
def test_bad_input_never_leaves_this_machine(client, site, data, code):
    client.post(f"{P}/consent")
    assert _send(client, **{"client_id": "c-1", **data}).json()["code"] == code
    assert site.requests == []
    assert client.get(f"{P}/state").json()["started"] is False


@pytest.mark.parametrize("with_image", [False, True])
def test_form_newlines_count_as_one_char(client, site, with_image):
    """瀏覽器用表單送出時會把 換行變成 CRLF，字數和送到官網的內容都要照使用者看到的算。"""
    client.post(f"{P}/consent")
    site.respond = lambda r: httpx.Response(200, json={"ok": True, "message": {}, "conversation": {}})
    lines = "\n".join(["字" * 39] * 100)  # 100 行、3999 字
    assert len(lines) == 3999
    files = {"attachment": ("a.png", _png(), "image/png")} if with_image else None
    res = client.post(
        f"{P}/messages", data={"body": lines.replace("\n", "\r\n"), "client_id": "c-1"}, files=files
    )
    assert res.status_code == 200, res.text
    sent = site.requests[0]
    if with_image:
        assert b'name="body"\r\n\r\n' + lines.encode() + b"\r\n--" in sent.content
    else:
        assert json.loads(sent.content)["body"] == lines
    # 真的超過的還是要擋
    over = (lines + "\n字").replace("\n", "\r\n")
    assert _send(client, "c-2", body=over).json()["code"] == "body_too_long"
    assert len(site.requests) == 1


# ── 代碼 ─────────────────────────────────────────────────────────


def test_token_is_created_once_and_never_returned(client, site, tmp_path):
    client.post(f"{P}/consent")
    first, second = _send(client), _send(client, "c-2")
    auth = {r.headers["authorization"] for r in site.requests}
    assert len(auth) == 1
    token = auth.pop().removeprefix("Bearer ")
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    assert json.loads((tmp_path / "support-chat.json").read_text("utf-8"))["token"] == token
    for res in (first, second, client.get(f"{P}/state"), client.get(f"{P}/unread")):
        assert token not in res.text


def test_unreadable_state_does_not_replace_the_token(client, site, tmp_path, monkeypatch):
    client.post(f"{P}/consent")
    _send(client)
    before = (tmp_path / "support-chat.json").read_bytes()
    real = Path.read_text

    def locked(self, *a, **kw):
        if self.name == "support-chat.json":
            raise PermissionError("locked")
        return real(self, *a, **kw)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", locked)
        assert _send(client, "c-2").json()["code"] == "state_unreadable"
    assert (tmp_path / "support-chat.json").read_bytes() == before


def test_token_file_stays_out_of_backup(client, site, tmp_path, monkeypatch):
    """就算使用者把 data_dir 設成 ~/.ainote 本身，匯出檔也不能有代碼。"""
    client.post(f"{P}/consent")
    _send(client)
    token = json.loads((tmp_path / "support-chat.json").read_text("utf-8"))["token"]
    db = sqlite3.connect(tmp_path / "ainote.db")
    db.execute("CREATE TABLE notes (id TEXT)")
    db.commit()
    db.close()
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "a.txt").write_text("hi")
    monkeypatch.setattr(backup, "get_paths", lambda: {"data_dir": tmp_path, "uploads_dir": uploads})
    with zipfile.ZipFile(backup._build_export_zip()) as zf:
        assert sorted(zf.namelist()) == ["ainote.db", "manifest.json", "uploads/a.txt"]
        assert all(token.encode() not in zf.read(n) for n in zf.namelist())


# ── 轉送 ─────────────────────────────────────────────────────────


def test_retry_uses_same_client_id_and_does_not_duplicate(client, site):
    client.post(f"{P}/consent")
    a, b = _send(client), _send(client)
    assert a.json()["message"]["id"] == b.json()["message"]["id"]
    assert len(site.saved) == 1
    sent = json.loads(site.requests[0].content)
    assert "conversation_id" not in sent  # 不帶＝開新工單
    assert sent["app"] == "sunji"


def test_urls_always_end_with_slash_on_the_fixed_host(client, site):
    client.post(f"{P}/consent")
    _send(client)
    client.get(f"{P}/unread")
    client.get(f"{P}/conversations")
    after = "2026-12-16T11:36:27.425123+00:00"
    client.get(f"{P}/messages", params={"conversation_id": CONV, "after": after})
    assert client.get(f"{P}/attachment/{CONV}/{FILE}").content == b"img"
    assert len(site.requests) == 5
    for r in site.requests:
        # Cloudflare 會擋 Python 工具的預設 User-Agent，每一支都要帶自己的
        assert re.fullmatch(r"Sunji/\d+\.\d+\.\d+", r.headers["user-agent"])
        assert (r.url.scheme, r.url.host) == ("https", "domyweb.org")
        assert r.url.path.startswith("/api/support/") and r.url.path.endswith("/")
    pulled = site.requests[3].url
    assert pulled.params["after"] == after  # 微秒原樣
    assert b"%2B00" in pulled.query  # + 有編碼


@pytest.mark.parametrize("conv,name", [
    (CONV, "x.png"), (CONV, FILE.replace(".png", ".svg")), (CONV, "..%2F..%2Funread"),
    ("..", FILE), (CONV.upper(), FILE),
])
def test_attachment_path_is_validated(client, site, conv, name):
    client.post(f"{P}/consent")
    _send(client)
    site.requests.clear()
    assert client.get(f"{P}/attachment/{conv}/{name}").status_code in (403, 404)
    assert site.requests == []


def test_dev_override_only_accepts_this_machine(monkeypatch):
    monkeypatch.setenv("SUNJI_SUPPORT_BASE_URL", "http://127.0.0.1:9000/")
    assert support_chat._base_url() == "http://127.0.0.1:9000"
    for bad in ("https://evil.example", "http://127.0.0.1.evil.example", "http://127.0.0.1@evil.example"):
        monkeypatch.setenv("SUNJI_SUPPORT_BASE_URL", bad)
        assert support_chat._base_url() == "https://domyweb.org"
    monkeypatch.setenv("SUNJI_SUPPORT_BASE_URL", "http://127.0.0.1:9000")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert support_chat._base_url() == "https://domyweb.org"


# ── 錯誤 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("reply,status,code", [
    (httpx.Response(429, text="<html>cloudflare</html>"), 429, "rate_limited"),
    (httpx.Response(429, json={"ok": False, "code": "rate_limited", "message": "今天開滿 5 張了"}), 429, "rate_limited"),
    (httpx.Response(502, text="bad gateway"), 503, "unavailable"),
    (httpx.Response(404, json={"ok": False, "code": "not_found", "message": "沒有這張"}), 404, "not_found"),
    (httpx.Response(200, text="<html>wifi login</html>"), 502, "bad_response"),
    (httpx.Response(302, headers={"location": "https://evil.example/"}), 502, "bad_response"),
])
def test_site_errors_become_readable(client, site, reply, status, code):
    client.post(f"{P}/consent")
    site.respond = lambda r: reply
    res = _send(client)
    assert (res.status_code, res.json()["code"]) == (status, code)
    assert re.search(r"[一-鿿]", res.json()["message"])
    assert "<html" not in res.json()["message"]
    assert len(site.requests) == 1  # 沒有跟著轉址走


def test_offline_and_timeout(client, site):
    client.post(f"{P}/consent")

    def boom(exc):
        def respond(request):
            raise exc
        return respond

    site.respond = boom(httpx.ConnectError("no dns"))
    assert _send(client).json()["code"] == "offline"
    site.respond = boom(httpx.ReadTimeout("slow"))
    assert _send(client).json()["code"] == "timed_out"


PROXY_VARS = ("ALL_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")


@pytest.fixture
def socks_proxy(client, monkeypatch):
    """本機的假 SOCKS 代理：記下收到的位元組，一律不放行，所以不會真的連到官網。"""
    monkeypatch.setattr(support_chat, "_transport", None)
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    server = socket.create_server(("127.0.0.1", 0))
    proxy = SimpleNamespace(port=server.getsockname()[1], got=[], speaks_socks5=True)

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                proxy.got.append(conn.recv(4096))
                if proxy.speaks_socks5:
                    conn.sendall(b"\x05\x00")
                    proxy.got.append(conn.recv(4096))
                    conn.sendall(b"\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00")  # 拒絕連線

    threading.Thread(target=serve, daemon=True).start()
    client.post(f"{P}/consent")
    yield proxy
    server.close()


def test_socks_proxy_is_used(client, socks_proxy, monkeypatch):
    monkeypatch.setenv("ALL_PROXY", f"socks5://127.0.0.1:{socks_proxy.port}")
    res = _send(client)
    assert (res.status_code, res.json()["code"]) == (502, "offline")
    assert b"domyweb.org" in socks_proxy.got[1]


def test_windows_socks_setting_is_used(client, socks_proxy, monkeypatch):
    """Windows 的代理設定只寫 socks=主機:埠，Python 會標成 socks4://，httpx 不收。"""
    found = f"socks4://127.0.0.1:{socks_proxy.port}"
    # 只換這支模組看到的 sys，CI 在 Linux 上跑也不會影響別的套件
    monkeypatch.setattr(support_chat, "sys", SimpleNamespace(platform="win32"))
    for mod in (urllib.request, httpx._utils):
        monkeypatch.setattr(mod, "getproxies", lambda: {"http": found, "https": found, "socks": found})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    assert _send(client).json()["code"] == "offline"
    assert b"domyweb.org" in socks_proxy.got[1]


@pytest.mark.parametrize("case", ["no_socksio", "socks4", "not_socks5", "bad_url"])
def test_unusable_proxy_reads_as_offline(client, socks_proxy, monkeypatch, case):
    url = f"socks5://127.0.0.1:{socks_proxy.port}"
    if case == "no_socksio":
        monkeypatch.setitem(sys.modules, "socksio", None)
    if case == "not_socks5":
        socks_proxy.speaks_socks5 = False
    monkeypatch.setenv("ALL_PROXY", {
        "socks4": url.replace("socks5", "socks4"), "bad_url": "http://127.0.0.1:port",
    }.get(case, url))
    res = _send(client)
    assert (res.status_code, res.json()["code"]) == (502, "offline")


# ── 來源檢查 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("headers", [
    {"X-Sunji-Support": ""},                                   # <img>、表單帶不了自訂標頭
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": "chrome-extension://" + "a" * 32},
    {"Origin": "http://127.0.0.1.evil.example"},
    {"Host": "evil.example:8710"},                             # DNS rebinding
])
def test_other_sites_cannot_use_these_endpoints(client, site, headers):
    client.post(f"{P}/consent")
    _send(client)
    site.requests.clear()
    assert client.get(f"{P}/messages", params={"conversation_id": CONV}, headers=headers).status_code == 403
    assert client.get(f"{P}/unread", headers=headers).status_code == 403
    assert client.post(f"{P}/consent", headers=headers).status_code == 403
    res = client.post(f"{P}/messages", data={"body": "冒名", "client_id": "x"}, headers=headers)
    assert res.status_code == 403
    assert site.requests == []


def test_real_app_registers_router_and_refuses_preflight_from_other_sites():
    from app.main import app

    c = TestClient(app, base_url="http://127.0.0.1:8710")
    assert c.get(f"{P}/state").status_code == 403
    ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-sunji-support"}
    assert c.options(f"{P}/messages", headers={"Origin": "https://evil.example", **ask}).status_code == 400
    assert c.options(f"{P}/messages", headers={"Origin": "http://localhost:3200", **ask}).status_code == 200


# ── 附圖與裝置資訊 ───────────────────────────────────────────────


def test_photo_loses_location_and_gets_smaller():
    exif = Image.Exif()
    exif[0x0112] = 6  # 轉 90 度
    exif[0x010F] = "SecretCam"
    exif[0x8825] = {1: "N", 2: (25.0, 2.0, 3.0)}  # GPS
    out = io.BytesIO()
    Image.new("RGB", (4000, 1000), "blue").save(out, "JPEG", exif=exif)
    assert b"SecretCam" in out.getvalue()
    with Image.open(io.BytesIO(out.getvalue())) as before:
        assert before.getexif().get_ifd(0x8825)[2] == (25.0, 2.0, 3.0)  # 原圖真的有 GPS

    content, name, mime = support_chat.prepare_image(out.getvalue())
    assert (name, mime) == ("screenshot.jpg", "image/jpeg")
    assert b"SecretCam" not in content and b"Exif" not in content
    with Image.open(io.BytesIO(content)) as im:
        assert im.size == (640, 2560)
        assert not dict(im.getexif()) and not dict(im.getexif().get_ifd(0x8825))


@pytest.mark.parametrize("fmt", ["PNG", "WEBP", "GIF", "JPEG"])
def test_supported_formats(fmt):
    out = io.BytesIO()
    Image.new("RGB", (50, 50), "green").save(out, fmt)
    content, _, _ = support_chat.prepare_image(out.getvalue())
    assert Image.open(io.BytesIO(content)).size == (50, 50)


def test_noisy_png_falls_under_the_limit():
    import os

    out = io.BytesIO()
    Image.frombytes("RGB", (2400, 2000), os.urandom(2400 * 2000 * 3)).save(out, "PNG")
    assert len(out.getvalue()) > support_chat.ATTACHMENT_MAX_BYTES
    content, _, mime = support_chat.prepare_image(out.getvalue())
    assert mime == "image/jpeg" and len(content) <= support_chat.ATTACHMENT_MAX_BYTES


def test_image_is_sent_as_multipart(client, site):
    client.post(f"{P}/consent")
    site.respond = lambda r: httpx.Response(200, json={"ok": True, "message": {}, "conversation": {}})
    res = client.post(
        f"{P}/messages", data={"client_id": "c-9"}, files={"attachment": ("我的檔名.png", _png(), "image/png")}
    )
    assert res.status_code == 200
    sent = site.requests[0]
    assert sent.headers["content-type"].startswith("multipart/form-data")
    assert b'name="attachment"; filename="screenshot.png"' in sent.content
    assert b'name="app"' in sent.content


def test_non_image_is_refused_before_token(client, site):
    client.post(f"{P}/consent")
    res = client.post(f"{P}/messages", data={"client_id": "c"}, files={"attachment": ("a.png", b"%PDF-1.7")})
    assert res.json()["code"] == "unsupported_attachment"
    assert site.requests == [] and client.get(f"{P}/state").json()["started"] is False


def test_device_info():
    assert support_chat._windows_label(26200) == "Windows 11 (26200)"
    assert support_chat._windows_label(22000) == "Windows 11 (22000)"
    assert support_chat._windows_label(19045) == "Windows 10 (19045)"
    conf = Path(__file__).resolve().parents[2] / "desktop" / "src-tauri" / "tauri.conf.json"
    support_chat.device_info.cache_clear()
    info = support_chat.device_info()
    assert info["app_version"] == json.loads(conf.read_text("utf-8"))["version"]
    assert set(info) <= {"app_version", "os_version", "device_model", "locale"}
    assert all(0 < len(v) <= 64 for v in info.values())


def test_windows_version_uses_the_real_build(monkeypatch):
    """platform_version 是 kernel32.dll 的檔案版本，功能更新後會停在舊的 build。"""
    for build, dll, label in (
        (26300, 26100, "Windows 11 (26300)"),
        (22000, 22000, "Windows 11 (22000)"),
        (19045, 19041, "Windows 10 (19045)"),
    ):
        info = SimpleNamespace(major=10, minor=0, build=build, platform_version=(10, 0, dll))
        fake = SimpleNamespace(platform="win32", getwindowsversion=lambda info=info: info)
        monkeypatch.setattr(support_chat, "sys", fake)
        assert support_chat._os_version() == label


def test_missing_device_info_is_left_out(monkeypatch):
    def boom():
        raise OSError

    monkeypatch.setattr(support_chat, "_os_version", boom)
    monkeypatch.setattr(support_chat, "_locale", lambda: None)
    support_chat.device_info.cache_clear()
    assert not {"os_version", "locale"} & set(support_chat.device_info())
    support_chat.device_info.cache_clear()
