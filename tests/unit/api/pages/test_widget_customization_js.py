"""Story 1.6: localStorage envelope / キー操作の Node 実行ベース契約テスト.

JS の文字列アサーションではなく、Node で dashboard.js を実際に読み込み
Alpine component のメソッドを呼び出して状態遷移を検証する。外部依存なし。
DOM は最小スタブだが appendChild / querySelectorAll / hx-get / focus を
実装し、実 DOM 移動（CSS order 不使用）とフォーカス維持を検証する。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DASHBOARD_JS = PROJECT_ROOT / "app" / "static" / "js" / "dashboard.js"
STORAGE_KEY = "sia:v1:dashboard:widgets"
WIDGET_IDS = ["valuation", "holdings", "indices", "news", "trigger"]

NODE_PROBE = r"""
const assert = require('assert');
const store = Object.create(null);
let failWrites = false;

// ---------------------------------------------------------------------
// 最小 DOM スタブ: appendChild で実ノードを移動し、子順を配列で表現する。
// ---------------------------------------------------------------------
class El {
  constructor(widgetId) {
    this.widgetId = widgetId;
    this.children = [];
    this.attrs = {};
    this.focused = false;
    if (widgetId) this.attrs['data-widget-id'] = widgetId;
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  appendChild(child) {
    // 同一ノードを別位置へ移す（新規生成しない）。
    const at = this.children.indexOf(child);
    if (at !== -1) this.children.splice(at, 1);
    this.children.push(child);
    child.parent = this;
    return child;
  }
  querySelectorAll(sel) {
    assert.strictEqual(sel, '[data-widget-id]');
    return this.children.filter(c => c.getAttribute('data-widget-id') !== null);
  }
  querySelector(sel) {
    assert.strictEqual(sel, '[data-widget-visible]');
    return this.children.length ? this.children[0] : null;
  }
  focus() {
    if (global.document.activeElement) global.document.activeElement.focused = false;
    global.document.activeElement = this;
    this.focused = true;
  }
}
function childOrder(container) {
  return container.children.map(c => c.getAttribute('data-widget-id'));
}
function buildDom() {
  const container = new El(null);
  container.attrs['data-widget-container'] = '';
  const els = Object.create(null);
  for (const id of ['valuation','holdings','indices','news','trigger']) {
    const el = new El(id);
    if (id !== 'trigger') el.attrs['hx-get'] = '/fragments/dashboard/' + id;
    container.appendChild(el);
    els[id] = el;
  }
  const listeners = {};
  global.document = {
    activeElement: null,
    addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
    dispatchEvent: e => { (listeners[e.type] || []).forEach(fn => fn(e)); },
    contains: el => el === container || container.children.indexOf(el) !== -1,
    querySelector: sel => {
      if (sel === '[data-widget-container]') return container;
      if (sel === '[data-dashboard]') return container;
      return null;
    },
    createElement: () => new El(null),
  };
  return {container, els};
}

// ---------------------------------------------------------------------
// グローバル準備（dashboard.js の読み込みより前）。
// ---------------------------------------------------------------------
let dom = buildDom();
const windowListeners = {};
global.window = {
  addEventListener: (name, fn) => {
    (windowListeners[name] = windowListeners[name] || []).push(fn);
  },
  localStorage: {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => {
      if (failWrites) throw new Error('QuotaExceeded');
      store[k] = v;
    },
  },
};
const mod = require(JS_PATH);
const noop = () => ({ preventDefault() {} });
const comp = () => mod.dashboardWidgets();
function press(c, id, key, target) {
  c.onKeydown(id, { key, target, preventDefault() {} });
}
// テスト内で DOM を作り直した後は内部キャッシュもリセットする。
function fresh() {
  dom = buildDom();
  return {c: comp(), ...dom};
}

// 初期: 5要素 / 全表示 / キーを書かない / DOM 順＝既定順
assert.strictEqual(Object.keys(store).length, 0);
let {c, container, els} = fresh();
assert.strictEqual(c.widgets.length, 5);
assert.deepStrictEqual(c.widgets.map(w => w.id), WIDGET_IDS);
assert.ok(c.widgets.every(w => w.visible && Number.isInteger(w.order)));
assert.strictEqual(Object.keys(store).length, 0);
assert.deepStrictEqual(childOrder(container), WIDGET_IDS);

// Space -> ArrowDown: 即時に実 DOM が並び替わる（CSS order 文字列ではない）
press(c, 'valuation', ' ');
assert.strictEqual(c.grabbed, 'valuation');
press(c, 'valuation', 'ArrowDown');
assert.strictEqual(c.announcement, '');  // 確定前は無告知
assert.deepStrictEqual(childOrder(container),
  ['holdings','valuation','indices','news','trigger']);
assert.strictEqual(c.ordered().map(w => w.id)[1], 'valuation');

// Enter: 1回だけ告知・保存。ノードは作り直さず hx-get も維持。
const sameNode = els.valuation;
press(c, 'valuation', 'Enter');
assert.strictEqual(c.grabbed, null);
assert.strictEqual(c.announcement, '評価額を2番目に移動しました');
assert.strictEqual(mod.widgetElement('valuation'), sameNode);
assert.strictEqual(sameNode.getAttribute('hx-get'), '/fragments/dashboard/valuation');
const envelope = JSON.parse(store[KEY]);
assert.strictEqual(envelope.version, 1);
assert.strictEqual(envelope.payload.length, 5);

// 再訪: 保存済み order が初期 DOM 順に反映される（DOM 再生成なし）
let revisited = comp();
assert.deepStrictEqual(childOrder(container),
  ['holdings','valuation','indices','news','trigger']);
assert.strictEqual(revisited.announcement, '');

// フォーカス維持: 移動中にフォーカスされたノードは移動後もフォーカスされる
els.holdings.focus();
press(revisited, 'holdings', ' ');
press(revisited, 'holdings', 'ArrowDown');
assert.strictEqual(global.document.activeElement, els.holdings);
assert.deepStrictEqual(childOrder(container),
  ['valuation','holdings','indices','news','trigger']);

// Esc: 直前状態へ戻し、告知なし（DOM 順も戻る）
const saved = store[KEY];
press(revisited, 'holdings', 'Escape');
assert.strictEqual(store[KEY], saved);
assert.strictEqual(revisited.announcement, '');
assert.strictEqual(revisited.grabbed, null);
assert.deepStrictEqual(childOrder(container),
  ['holdings','valuation','indices','news','trigger']);

// マウス代替: 上下ボタンも同じ状態遷移・告知・DOM 移動
delete store[KEY];
let mouse;
({c: mouse, container, els} = fresh());
mouse.moveDown('news');
assert.strictEqual(mouse.announcement, 'ニュースを5番目に移動しました');
assert.ok(JSON.parse(store[KEY]).payload.some(w => w.id === 'news' && w.order === 4));
assert.deepStrictEqual(childOrder(container),
  ['valuation','holdings','indices','trigger','news']);

// 表示切替: 即保存、共有ストア反映、polite は更新しない
delete store[KEY];
({c: toggler, container, els} = fresh());
const before = toggler.announcement;
toggler.toggleVisible('trigger', noop());
assert.strictEqual(toggler.isHidden('trigger'), true);
assert.strictEqual(mod.isWidgetVisible('trigger'), false);
assert.strictEqual(toggler.announcement, before);
assert.ok(JSON.parse(store[KEY]).payload.some(w => w.id === 'trigger' && !w.visible));

// 最後の1件は非表示にしない（クリーンな状態から）
delete store[KEY];
({c: last, container, els} = fresh());
for (const id of ['valuation','holdings','indices','news']) last.toggleVisible(id, noop());
assert.strictEqual(last.visibleCount(), 1);
last.toggleVisible('trigger', noop());
assert.strictEqual(last.visibleCount(), 1);
assert.strictEqual(last.isHidden('trigger'), false);

// Enter が子ボタンからバブルして commit() が発火しないこと。
delete store[KEY];
({c: bubble, container, els} = fresh());
bubble.toggleGrab('valuation', noop());
const childBtn = { hasAttribute: () => false, getAttribute: () => null };
bubble.onKeydown('valuation', {key: 'Enter', target: childBtn, preventDefault() {}});
// 子ボタン由来の Enter では grabbed が維持され、書き込みもされない。
assert.strictEqual(bubble.grabbed, 'valuation');
assert.strictEqual(Object.keys(store).length, 0);

// 不正 envelope: version:2 / 未知 id / 重複 order / 壊れた JSON -> 既定値
const bad = [
  JSON.stringify({version: 2, payload: comp().widgets}),
  JSON.stringify({version: 1, payload: [{id: 'unknown', visible: true, order: 0}]}),
  JSON.stringify({version: 1, payload: [
    {id: 'valuation', visible: true, order: 0},
    {id: 'holdings', visible: true, order: 0},
  ]}),
  '{broken',
];
for (const value of bad) {
  store[KEY] = value;
  ({c: restored, container, els} = fresh());
  assert.deepStrictEqual(restored.widgets.map(w => w.id), WIDGET_IDS);
  const expected = comp().widgets;
  assert.ok(restored.widgets.every(w => w.visible &&
    w.order === expected.find(x => x.id === w.id).order));
  // 既定値が適用され、DOM も既定順に戻る。
  assert.deepStrictEqual(childOrder(container), WIDGET_IDS);
}

// 再訪で visible:false が復元され、共有状態・data-widget-hidden も反映される。
delete store[KEY];
store[KEY] = JSON.stringify({version: 1, payload: comp().widgets.map(w =>
  w.id === 'holdings' ? {...w, visible: false} : w)});
({c: hiddenOnRevisit, container, els} = fresh());
assert.strictEqual(hiddenOnRevisit.isHidden('holdings'), true);
assert.strictEqual(mod.isWidgetVisible('holdings'), false);
assert.strictEqual(hiddenOnRevisit.announcement, '');
assert.ok(JSON.parse(store[KEY]).payload.find(w => w.id === 'holdings').visible === false);

// 妥当な 5件payload で、未知 id / 重複 order / 不正 visible / 不正 order / 0 visible を弾く。
const validPayload = () => comp().widgets.map(w => ({id: w.id, visible: true, order: w.order}));
const invalidPayloads = [
  p => { p[0].id = 'unknown'; },
  p => { p[1].order = p[0].order; },
  p => { p[2].visible = 'yes'; },
  p => { p[3].order = 99; },
  p => { p.forEach(w => { w.visible = false; }); },
];
for (const mutate of invalidPayloads) {
  const payload = validPayload();
  mutate(payload);
  store[KEY] = JSON.stringify({version: 1, payload});
  ({c: restored, container, els} = fresh());
  assert.deepStrictEqual(restored.widgets.map(w => w.id), WIDGET_IDS);
  assert.ok(restored.widgets.every(w => w.visible));
  assert.deepStrictEqual(childOrder(container), WIDGET_IDS);
}

// appendChild がフォーカスを外した場合も明示的に復元する。
delete store[KEY];
({c: blurRestore, container, els} = fresh());
els.valuation.focus();
const blurred = new El(null);
blurred.focus = function () {
  global.document.activeElement = this;
};
// stub の appendChild で blur を simulate し、復元 branch を通す。
const originalAppend = container.appendChild.bind(container);
container.appendChild = function (child) {
  originalAppend(child);
  global.document.activeElement = null;
  return child;
};
press(blurRestore, 'valuation', ' ');
press(blurRestore, 'valuation', 'ArrowDown');
assert.strictEqual(global.document.activeElement, els.valuation);
container.appendChild = originalAppend;

// 書込失敗: 画面は継続、last-known-good を維持、告知なし
store[KEY] = JSON.stringify({version: 1, payload: comp().widgets});
failWrites = true;
({c: writeFail, container, els} = fresh());
const goodBefore = store[KEY];
const silent = writeFail.announcement;
press(writeFail, 'valuation', ' ');
press(writeFail, 'valuation', 'ArrowDown');
press(writeFail, 'valuation', 'Enter');
assert.strictEqual(store[KEY], goodBefore);
assert.strictEqual(writeFail.announcement, silent);
assert.deepStrictEqual(JSON.parse(store[KEY]).payload, JSON.parse(goodBefore).payload);
assert.deepStrictEqual(writeFail.widgets, JSON.parse(goodBefore).payload);
assert.deepStrictEqual(childOrder(container), WIDGET_IDS);
// 自分を非表示にすると focused 要素が body へ落ちるため、
// 直後の可視 widget の表示ボタンへ focus を退避させる。
delete store[KEY];
failWrites = false;
({c: hideFocus, container, els} = fresh());
const visibleBtn = new El(null);
els.holdings.appendChild(visibleBtn);
global.document.activeElement = els.valuation;
hideFocus.toggleVisible('valuation', noop());
assert.strictEqual(hideFocus.isHidden('valuation'), true);
assert.strictEqual(global.document.activeElement, visibleBtn);

// 未確定の移動は表示切替の保存へ混ざらない（Esc と同じく戻る）。
delete store[KEY];
failWrites = false;
({c: pending, container, els} = fresh());
press(pending, 'valuation', ' ');
press(pending, 'valuation', 'ArrowDown');
pending.toggleVisible('holdings', noop());
assert.deepStrictEqual(childOrder(container), WIDGET_IDS);
assert.ok(JSON.parse(store[KEY]).payload.find(w => w.id === 'valuation').order === 0);
assert.strictEqual(pending.announcement, '');

// 掴み直しも未確定移動を取り消してから開始する。
delete store[KEY];
({c: regrab, container, els} = fresh());
press(regrab, 'valuation', ' ');
press(regrab, 'valuation', 'ArrowDown');
press(regrab, 'news', ' ');
assert.strictEqual(regrab.grabbed, 'news');
assert.deepStrictEqual(childOrder(container), WIDGET_IDS);

// 同じ文言の連続移動でも最終的な告知が残る。
delete store[KEY];
({c: repeat, container, els} = fresh());
for (const key of [' ', 'ArrowDown', 'Enter']) press(repeat, 'valuation', key);
for (const key of [' ', 'ArrowUp', 'Enter']) press(repeat, 'valuation', key);
press(repeat, 'valuation', ' ');
press(repeat, 'valuation', 'ArrowDown');
press(repeat, 'valuation', 'Enter');
assert.strictEqual(repeat.announcement, '評価額を2番目に移動しました');

// 掴んだだけで移動していない場合は告知しない（保存もしない）。
delete store[KEY];
({c: noMove, container, els} = fresh());
press(noMove, 'valuation', ' ');
press(noMove, 'valuation', 'Enter');
assert.strictEqual(noMove.announcement, '');
assert.strictEqual(Object.keys(store).length, 0);

// 非表示 widget を飛ばして、可視 widget 間で1回の移動が完結する。
delete store[KEY];
({c: hiddenMove, container, els} = fresh());
hiddenMove.toggleVisible('valuation', noop());
press(hiddenMove, 'holdings', ' ');
press(hiddenMove, 'holdings', 'ArrowUp');
assert.ok(childOrder(container).indexOf('holdings') < childOrder(container).indexOf('indices'),
  '可視順で holdings が indices より前へ移動すること');

// 非表示 widget がある場合、告知位置は可視順（視覚順＝Tab 順）で数える。
delete store[KEY];
({c: rank, container, els} = fresh());
rank.toggleVisible('valuation', noop());
press(rank, 'holdings', ' ');
press(rank, 'holdings', 'ArrowDown');
press(rank, 'holdings', 'Enter');
assert.strictEqual(rank.announcement, '保有明細を2番目に移動しました');

// header の Trigger 表示状態も保存値から初期化される。
store[KEY] = JSON.stringify({version: 1, payload: comp().widgets.map(w =>
  w.id === 'trigger' ? {...w, visible: false} : w)});
comp();
assert.strictEqual(mod.isWidgetVisible('trigger'), false);
delete store[KEY];
comp();
assert.strictEqual(mod.isWidgetVisible('trigger'), true);

// キーパス操作は Tab 到達可能な grip ボタンから開始できる。
delete store[KEY];
failWrites = false;
({c: grip, container, els} = fresh());
const gripTarget = { hasAttribute: name => name === 'data-widget-grip',
  getAttribute: name => name === 'data-widget-grip' ? 'valuation' : null };
press(grip, 'valuation', ' ', gripTarget);
press(grip, 'valuation', 'ArrowDown', gripTarget);
press(grip, 'valuation', 'Enter', gripTarget);
assert.deepStrictEqual(childOrder(container), ['holdings','valuation','indices','news','trigger']);
assert.strictEqual(JSON.parse(store[KEY]).payload.find(w => w.id === 'valuation').order, 1);

// コミット後の未確定移動を Esc で戻しても、確定済み state は壊れない。
press(grip, 'valuation', ' ', gripTarget);
press(grip, 'valuation', 'ArrowDown', gripTarget);
press(grip, 'valuation', 'Escape', gripTarget);
assert.deepStrictEqual(childOrder(container), ['holdings','valuation','indices','news','trigger']);
assert.strictEqual(JSON.parse(store[KEY]).payload.find(w => w.id === 'valuation').order, 1);

// 書き込み失敗時も DOM は最後に確定した状態へ戻る。
delete store[KEY];
store[KEY] = JSON.stringify({version: 1, payload: comp().widgets});
failWrites = true;
({c: failBack, container, els} = fresh());
press(failBack, 'valuation', ' ', gripTarget);
press(failBack, 'valuation', 'ArrowDown', gripTarget);
press(failBack, 'valuation', 'Enter', gripTarget);
assert.deepStrictEqual(childOrder(container), WIDGET_IDS);
failWrites = false;

// 他タブの storage イベント: 保存済み envelope を再読込し DOM/共有状態へ反映する。
delete store[KEY];
let synced;
({c: synced, container, els} = fresh());
const otherTab = {
  version: 1,
  payload: WIDGET_IDS.map((id, i) => ({id, visible: true, order: 4 - i})),
};
(windowListeners.storage || []).forEach(fn => fn({key: KEY, newValue: JSON.stringify(otherTab)}));
const reverseOrder = ['trigger','news','indices','holdings','valuation'];
assert.deepStrictEqual(synced.ordered().map(w => w.id), reverseOrder);
assert.deepStrictEqual(childOrder(container), reverseOrder);
assert.strictEqual(synced.grabbed, null);
assert.strictEqual(synced.announcement, '');
assert.strictEqual(mod.isWidgetVisible('trigger'), true);
// 壊れた値が来ても前回の状態を維持し、DOM は崩れない。
(windowListeners.storage || []).forEach(fn => fn({key: KEY, newValue: '{bad json'}));
assert.deepStrictEqual(childOrder(container), reverseOrder);
// parseable だが契約違反（全 non-visible）の envelope も捨てる。
// これを validate() の既定値フォールバックに通すと利用者の設定が失われる。
const allHidden = {
  version: 1,
  payload: WIDGET_IDS.map((id, i) => ({id, visible: false, order: i})),
};
(windowListeners.storage || []).forEach(fn => fn({key: KEY, newValue: JSON.stringify(allHidden)}));
assert.deepStrictEqual(childOrder(container), reverseOrder);
// 未知 id を含む envelope も同様に捨てる。
const unknownId = {
  version: 1,
  payload: WIDGET_IDS.map((id, i) => ({id: i === 0 ? 'ghost' : id, visible: true, order: i})),
};
(windowListeners.storage || []).forEach(fn => fn({key: KEY, newValue: JSON.stringify(unknownId)}));
assert.deepStrictEqual(childOrder(container), reverseOrder);
// 別キーのイベント／削除（newValue=null）では何もしない。
(windowListeners.storage || []).forEach(fn => fn({key: 'other-key', newValue: null}));
(windowListeners.storage || []).forEach(fn => fn({key: KEY, newValue: null}));
assert.deepStrictEqual(childOrder(container), reverseOrder);

console.log('widget customization node probe: PASS');
"""


def _probe_source() -> str:
    probe = NODE_PROBE.replace("JS_PATH", json.dumps(str(DASHBOARD_JS)))
    probe = probe.replace("KEY", json.dumps(STORAGE_KEY))
    probe = probe.replace("WIDGET_IDS", json.dumps(WIDGET_IDS))
    return probe


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_widget_customization_js_contract():
    """Node で dashboard.js のキー／マウス／保存／DOM 移動契約を実行検証する。"""
    result = subprocess.run(
        ["node", "-e", _probe_source()],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "widget customization node probe: PASS" in result.stdout
