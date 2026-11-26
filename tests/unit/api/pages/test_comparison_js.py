"""Story 2.4: comparison.js の Node 実行ベース契約テスト.

localStorage envelope / キー操作 / 他タブ同期を実際の JS 実行で検証する。
外部依存なし（Node の `assert` のみ）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
COMPARISON_JS = PROJECT_ROOT / "app" / "static" / "js" / "comparison.js"
STORAGE_KEY = "sia:v1:stock_detail:comparison"

NODE_PROBE = r"""
const assert = require('assert');
const store = Object.create(null);
let failWrites = false;

global.window = {
  localStorage: {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => {
      if (failWrites) throw new Error('QuotaExceeded');
      store[k] = v;
    },
  },
  dispatchEvent: ev => { events.push(ev); },
  addEventListener: (type, fn) => { listeners[type] = fn; },
};
const events = [];
const listeners = Object.create(null);
global.CustomEvent = class {
  constructor(type, init) { this.type = type; this.detail = init.detail; }
};
// htmx の from:body と同じ購読側要素。window 発行はここへ届かない。
const bodyEvents = [];
global.document = {
  body: {
    dispatchEvent: ev => { bodyEvents.push(ev); },
  },
  addEventListener: (type, fn) => { listeners['doc:' + type] = fn; },
};
const registered = Object.create(null);
global.Alpine = window.Alpine = {
  data: (name, fn) => { registered[name] = fn; },
};

const mod = require(JS_PATH);
assert.strictEqual(mod.STORAGE_KEY, 'sia:v1:stock_detail:comparison');
assert.strictEqual(mod.MAX_SYMBOLS, 100);

// ---- EnvelopeStore: version / 型検証 / フォールバック ----
let env = { version: 1, payload: ['7203', '6758'] };
store[mod.STORAGE_KEY] = JSON.stringify(env);
let local = new mod.EnvelopeStore();
assert.deepStrictEqual(local.read(), ['7203', '6758']);

// 不正 envelope は既定値へ
for (const bad of [
  null,
  {},
  { version: 99, payload: [] },
  { version: 1, payload: 'nope' },
  { version: 1, payload: ['7203.T', '7203.T'] },
  { version: 1, payload: ['bad-symbol'] },
  { version: 1, payload: [123] },
]) {
  store[mod.STORAGE_KEY] = JSON.stringify(bad);
  assert.deepStrictEqual(new mod.EnvelopeStore().read(), []);
}

// 保存失敗でも last-known-good から読める
local = new mod.EnvelopeStore();
assert.strictEqual(local.write(['7203']), true);
failWrites = true;
assert.strictEqual(local.write(['6758']), false);
assert.deepStrictEqual(local.read(), ['7203']);
failWrites = false;

// ---- Alpine component: 追加 / 除去 / keyboard chord ----
const component = mod.comparisonApp();
component.init();
assert.strictEqual(registered['comparisonApp'] !== undefined, true);

component.draft = ' 7203.t ';
component.add();
assert.deepStrictEqual(component.symbols, ['7203']);
assert.deepStrictEqual(JSON.parse(store[mod.STORAGE_KEY]).payload, ['7203']);

// 重複は追加されない
component.draft = '7203.T';
component.add();
assert.deepStrictEqual(component.symbols, ['7203']);

component.draft = '6758.T';
component.add();
assert.deepStrictEqual(component.symbols, ['7203', '6758']);

// Space → ArrowUp → Enter で並び替えが永続化される
let ev = keyEvent(' ');
component.onKeydown(1, ev);
assert.strictEqual(component.grabbed, 1);
ev = keyEvent('ArrowUp');
component.onKeydown(1, ev);
assert.deepStrictEqual(component.symbols, ['6758', '7203']);
assert.strictEqual(component.grabbed, 0);
// 未確定の間は localStorage を更新しない
assert.deepStrictEqual(JSON.parse(store[mod.STORAGE_KEY]).payload, ['7203', '6758']);
ev = keyEvent('Enter');
component.onKeydown(0, ev);
assert.deepStrictEqual(JSON.parse(store[mod.STORAGE_KEY]).payload, ['6758', '7203']);

// Escape は last-known-good へ戻す
ev = keyEvent(' ');
component.onKeydown(1, ev);
ev = keyEvent('ArrowUp');
component.onKeydown(1, ev);
assert.deepStrictEqual(component.symbols, ['7203', '6758']);
ev = keyEvent('Escape');
component.onKeydown(0, ev);
assert.deepStrictEqual(component.symbols, ['6758', '7203']);
assert.strictEqual(component.grabbed, null);

// Delete はフォーカス中の要素を比較から除去し、入力へフォーカスを戻す
let focused = false;
component.$root = { querySelector: sel => {
  assert.strictEqual(sel, '[data-fundamentals-input]');
  return { focus: () => { focused = true; } };
} };
ev = keyEvent('Delete');
component.onKeydown(1, ev);
assert.deepStrictEqual(component.symbols, ['6758']);
assert.strictEqual(focused, true);

// IME 合成中の Enter は追加しない（2.1 検索と同じ契約）
let imeEnter = keyEvent('Enter');
imeEnter.isComposing = true;
imeEnter.keyCode = 229;
component.draft = '9984.T';
component.onInputKeydown(imeEnter);
assert.deepStrictEqual(component.symbols, ['6758']);
assert.strictEqual(imeEnter.prevented, false);

// 変更イベントが htmx の購読側 (body) へ届き、htmx 用の現在値が更新される
component.draft = '9984.T';
component.add();
assert.strictEqual(bodyEvents.some(e => e.type === 'comparison:changed'), true);
assert.strictEqual(events.some(e => e.type === 'comparison:changed'), false);
assert.strictEqual(window.comparisonSymbols(), '6758,9984');

// 他タブ同期
store[mod.STORAGE_KEY] = JSON.stringify({ version: 1, payload: ['6758'] });
listeners['storage']({ key: mod.STORAGE_KEY, newValue: store[mod.STORAGE_KEY] });
assert.deepStrictEqual(component.symbols, ['6758']);

// 他タブがキーを削除した場合は既定値へ戻す
listeners['storage']({ key: mod.STORAGE_KEY, newValue: null });
assert.deepStrictEqual(component.symbols, []);

// 保存失敗時は状態をロールバックし、成功を告知しない
component.symbols = ['6758'];
store[mod.STORAGE_KEY] = JSON.stringify({ version: 1, payload: ['6758'] });
let failedMessage = null;
component.announce = msg => { failedMessage = msg; };
component.draft = '7203.T';
failWrites = true;
component.add();
assert.deepStrictEqual(component.symbols, ['6758']);
assert.strictEqual(failedMessage, '保存に失敗しました。');
component.onKeydown(0, keyEvent('Delete'));
assert.deepStrictEqual(component.symbols, ['6758']);
failWrites = false;

function keyEvent(key) {
  let prevented = false;
  return {
    key,
    preventDefault: () => { prevented = true; },
    get prevented() { return prevented; },
  };
}

console.log('comparison node probe: PASS');
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_comparison_node_probe():
    """comparison.js を Node で実行し状態遷移を検証する."""
    probe = NODE_PROBE.replace("JS_PATH", json.dumps(str(COMPARISON_JS)))
    result = subprocess.run(["node", "-e", probe], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "comparison node probe: PASS" in result.stdout
