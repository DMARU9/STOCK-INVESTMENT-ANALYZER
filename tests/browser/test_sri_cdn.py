"""実ブラウザで指定 CDN の SRI が実バイトと一致するか検証する.

既定はスキップ。`RUN_SRI_CHECK=1` を付けたときだけネットワークアクセスを行う。
依存追加なしで Playwright が利用可能な環境（``PYTHONPATH`` 等）で実行する。
"""

from __future__ import annotations

import base64
import hashlib
import os
import urllib.request
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = (
    PROJECT_ROOT / "app" / "templates" / "base.html",
    PROJECT_ROOT / "app" / "templates" / "stock_detail.html",
)
CDN_SOURCES = (
    "https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/css/bootstrap.min.css",
    "https://unpkg.com/htmx.org@2.0.11/dist/htmx.min.js",
    "https://cdn.jsdelivr.net/npm/alpinejs@3.17.5/dist/cdn.min.js",
    "https://cdn.jsdelivr.net/npm/lightweight-charts@5.3.0/dist/"
    "lightweight-charts.standalone.production.js",
)


def _sri(url: str) -> str:
    with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310 - fixed CDN URLs
        digest = hashlib.sha384(response.read()).digest()
    return "sha384-" + base64.b64encode(digest).decode()


@pytest.mark.skipif(os.getenv("RUN_SRI_CHECK") != "1", reason="set RUN_SRI_CHECK=1 to enable")
def test_cdn_sri_matches_live_bytes():
    """固定 CDN の SRI がテンプレートの固定値と一致する."""
    html = "\n".join(path.read_text(encoding="utf-8") for path in TEMPLATES)
    for url in CDN_SOURCES:
        assert url in html
        marker = f'="{url}"'
        pos = html.index(marker)
        segment = html[pos : pos + 500]
        assert "sha384-" in segment, f"SRI missing for {url}"
        expected = segment.split("sha384-", 1)[1].split('"', 1)[0]
        assert _sri(url) == "sha384-" + expected
