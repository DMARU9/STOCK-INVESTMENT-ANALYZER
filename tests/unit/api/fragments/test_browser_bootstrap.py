"""共通 bootstrap (app.js) の JWT 付与 / aria-busy の Node 実行ベース契約テスト.

Story 1.4 / retro action 5。htmx:configRequest で /fragments/* にのみ
Authorization が付与され、再取得イベントで aria-busy が true に戻ることを
実際の JS 実行で検証する。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
APP_JS = PROJECT_ROOT / "app" / "static" / "js" / "app.js"
AUTH_JS = PROJECT_ROOT / "app" / "static" / "js" / "auth-token.js"

NODE_PROBE = r"""
const assert = require('assert');
const listeners = {};
const session = {access_token: 'session-token'};
const local = {};
function doc() {
  return {
    addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
    querySelector: () => grid,
  };
}
const grid = {
  attrs: {'aria-busy': 'false'},
  setAttribute(k, v) { this.attrs[k] = v; },
};
global.document = doc();
global.window = {
  sessionStorage: {getItem: k => k in session ? session[k] : null},
  localStorage: {getItem: k => k in local ? local[k] : null},
};
// A4: app.js は auth-token.js の共通 helper を参照する。ブラウザでは
// base.html が先に読み込むため、probe でも同じ順序を再現する。
require(AUTH_PATH);
global.window.siaAuthToken = globalThis.siaAuthToken;
require(APP_JS);
function fire(name, event) { (listeners[name] || []).forEach(fn => fn(event)); }

// /fragments/* には sessionStorage の access_token が付与される。
let e = {detail: {path: '/fragments/dashboard/valuation', headers: {}}};
fire('htmx:configRequest', e);
assert.strictEqual(e.detail.headers.Authorization, 'Bearer session-token');

// localStorage の accessToken への fallback。
delete session.access_token;
local.accessToken = 'local-token';
e = {detail: {path: '/fragments/dashboard/valuation', headers: {}}};
fire('htmx:configRequest', e);
assert.strictEqual(e.detail.headers.Authorization, 'Bearer local-token');

// /api/* や他パスには付けない。
e = {detail: {path: '/api/v1/portfolio', headers: {}}};
fire('htmx:configRequest', e);
assert.deepStrictEqual(e.detail.headers, {});

// トークン無しでは付与しない（サーバ 401 契約に委ねる）。
delete local.accessToken;
e = {detail: {path: '/fragments/dashboard/valuation', headers: {}}};
fire('htmx:configRequest', e);
assert.deepStrictEqual(e.detail.headers, {});

// resize で aria-busy が true に戻り、カウンタがリセットされる。
fire('sia:dashboard:resync');
assert.strictEqual(grid.attrs['aria-busy'], 'true');
let settle = {target: {closest: () => grid}};
for (let i = 0; i < 4; i++) fire('htmx:afterSettle', settle);
assert.strictEqual(grid.attrs['aria-busy'], 'false', '4 settles clear busy');

console.log('browser bootstrap node probe: PASS');
"""


def _probe_source() -> str:
    """Node 実行用ソースを組み立てる。"""
    return NODE_PROBE.replace("AUTH_PATH", json.dumps(str(AUTH_JS))).replace(
        "APP_JS", json.dumps(str(APP_JS))
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_bootstrap_node_contract():
    """JWT 付与と aria-busy 再設定を Node で実行検証する。"""
    result = subprocess.run(
        ["node", "-e", _probe_source()],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "browser bootstrap node probe: PASS" in result.stdout
