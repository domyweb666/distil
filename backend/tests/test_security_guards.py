"""
Smoke test：安全防護（純邏輯，不需 DB / 不需真 LLM）。

驗證兩道 2026-07-11 加的縱深防護：
1. 跨站 drive-by：改狀態的請求帶非白名單 Origin → 403（main 的 _block_cross_site_writes）
2. SSRF：伺服器端會抓取的 URL 指向內網/loopback → 400（uploads._reject_ssrf_url）
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException


# ── 1. Origin 白名單 ────────────────────────────────────────
def test_allowed_origin_regex():
    from app.main import _ALLOWED_ORIGIN_RE as R
    assert R.match("http://localhost:3200")
    assert R.match("http://127.0.0.1:8000")
    assert R.match("chrome-extension://" + "a" * 32)
    # 惡意來源與奇形怪狀的 extension id 不放行
    assert not R.match("http://evil.com")
    assert not R.match("https://localhost:3200")  # https 非本機開發來源
    assert not R.match("chrome-extension://short")


# ── 2. SSRF 內網封鎖 ────────────────────────────────────────
@pytest.mark.parametrize("bad", [
    "http://127.0.0.1:8000/x",
    "http://localhost/admin",
    "http://192.168.1.1/",
    "http://10.0.0.5/",
    "http://169.254.169.254/latest/meta-data/",  # 雲端 metadata
    "ftp://example.com/x",                        # 非 http/https
])
def test_ssrf_url_rejected(bad):
    from app.api.v1.uploads import _reject_ssrf_url
    with pytest.raises(HTTPException):
        _reject_ssrf_url(bad)


def test_ssrf_public_url_allowed():
    from app.api.v1.uploads import _reject_ssrf_url
    # 公開網域解析到公網 IP，不應被擋（若離線 DNS 失敗會 raise，跳過以免誤判）
    try:
        _reject_ssrf_url("https://www.youtube.com/watch?v=x")
    except HTTPException as exc:
        if "無法解析主機" in str(exc.detail):
            pytest.skip("離線環境無法解析 DNS")
        raise
