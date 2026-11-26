"""Story 2.1: 銘柄検索キーボード操作の Node 実行ベース契約テスト.

JS の文字列アサーションではなく、Node で stock_detail.js を実際に読み込み
keydown ハンドラを呼んで、ArrowDown/ArrowUp/Enter の遷移を検証する。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
STOCK_DETAIL_JS = PROJECT_ROOT / "app" / "static" / "js" / "stock_detail.js"

NODE_PROBE = r"""
const assert = require('assert');
let listeners = [];
const input = {
  id: 'input',
  focus() { document.activeElement = this; },
};
const items = ['7203','6758','9202'].map(code => {
  const attrs = {};
  return {
    id: code,
    attrs,
    setAttribute(k, v) { attrs[k] = v; },
    getAttribute(k) { return attrs[k]; },
    querySelector: () => ({ href: '/stocks/' + code }),
    focus() { document.activeElement = this; },
  };
});
const results = { querySelectorAll: sel => sel === '[data-stock-candidate]' ? items : [] };
const document = {
  activeElement: input,
  querySelector: sel => sel === '[data-stock-search-results-container]' ? results
                      : sel === '[data-stock-search-input]' ? input : null,
  addEventListener: (name, fn) => { if (name === 'keydown') listeners.push(fn); },
};
const navigations = [];
global.document = document;
global.window = { location: { assign: url => navigations.push(url) } };
require(JS_PATH);
assert.strictEqual(listeners.length, 1);
const press = (key, extra = {}) => {
  const base = { key, prevented: false, preventDefault() { this.prevented = true; } };
  const event = Object.assign(base, extra);
  listeners[0](event);
  return event;
};

// IME 変換中はキーを横取りしない。
document.activeElement = input;
let event = press('ArrowDown', { isComposing: true });
assert.strictEqual(event.prevented, false);
assert.strictEqual(document.activeElement, input);
event = press('ArrowDown', { keyCode: 229 });
assert.strictEqual(event.prevented, false);
assert.strictEqual(document.activeElement, input);

// 入力欄で ArrowDown -> 先頭候補へフォーカス（DOM 順は Nova で変えない）。
event = press('ArrowDown');
assert.strictEqual(event.prevented, true);
assert.strictEqual(document.activeElement, items[0]);
assert.deepStrictEqual(items.map(it => it.getAttribute('aria-selected')),
  ['true', 'false', 'false']);

// 候補間を ArrowDown / ArrowUp で移動する。
press('ArrowDown');
assert.strictEqual(document.activeElement, items[1]);
assert.deepStrictEqual(items.map(it => it.getAttribute('aria-selected')),
  ['false', 'true', 'false']);
press('ArrowUp');
assert.strictEqual(document.activeElement, items[0]);

// 先頭で ArrowUp -> 入力欄へ戻る。
press('ArrowUp');
assert.strictEqual(document.activeElement, input);

// 候補を選んで Enter -> /stocks/{code} へ遷移。
press('ArrowDown');
press('ArrowDown');
document.activeElement = items[2];
event = press('Enter');
assert.strictEqual(event.prevented, true);
assert.deepStrictEqual(navigations, ['/stocks/9202']);

// 候補が無いときはキー操作が何も壊さない。
items.length = 0;
const before = document.activeElement;
event = press('ArrowDown');
assert.strictEqual(event.prevented, false);
assert.strictEqual(document.activeElement, before);
console.log('stock detail keyboard node probe: PASS');
"""


def _probe_source() -> str:
    return NODE_PROBE.replace("JS_PATH", json.dumps(str(STOCK_DETAIL_JS)))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_stock_detail_keyboard_js_contract():
    """Node で ArrowDown/ArrowUp/Enter のキーボード契約を実行検証する。"""
    result = subprocess.run(
        ["node", "-e", _probe_source()],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "stock detail keyboard node probe: PASS" in result.stdout
