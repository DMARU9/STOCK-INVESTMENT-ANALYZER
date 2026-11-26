"""Story 1.5: job 状態機械 / before-swap / Alpine proxy の Node 実行ベース検証.

文字列アサーションでは検証できない実行時挙動を、最小 DOM / htmx / Alpine スタブ
上で dashboard.js を実際に読み込んで検証する。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DASHBOARD_JS = PROJECT_ROOT / "app" / "static" / "js" / "dashboard.js"
APP_JS = PROJECT_ROOT / "app" / "static" / "js" / "app.js"

NODE_PROBE = r"""
const assert = require('assert');

// --- Minimal DOM -------------------------------------------------------
class El {
  constructor(id, tag) {
    this.id = id || '';
    this.tag = tag || 'div';
    this.attrs = {};
    this.children = [];
    this.textContent = '';
    this.disabled = false;
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  closest(sel) {
    if (sel === '[data-job-status]' && this.attrs['data-job-status'] !== undefined) return this;
    return this.parent ? this.parent.closest(sel) : null;
  }
  matches(sel) {
    if (sel === '[data-job-trigger]') return this.attrs['data-job-trigger'] !== undefined;
    if (sel === "[tabindex='-1']") return this.attrs['tabindex'] === '-1';
    return false;
  }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  querySelector(sel) {
    if (sel === '#job-status-fragment') {
      return this.children.find(c => c.id === 'job-status-fragment') || null;
    }
    return this.children.find(c => c._matches(sel)) || null;
  }
  querySelectorAll(sel) { return this.children.filter(c => c._matches(sel)); }
  _matches(sel) {
    if (sel === '[data-widget-id]') return this.attrs['data-widget-id'] !== undefined;
    if (sel === '[data-widget-visible]') return this.attrs['data-widget-visible'] !== undefined;
    if (sel === '[data-job-badge]') return this.attrs['data-job-badge'] !== undefined;
    if (sel === '[data-job-trigger]') return this.attrs['data-job-trigger'] !== undefined;
    if (sel === '.widget-card__body[hx-get]' || sel === '[hx-get]') {
      return this.attrs['hx-get'] !== undefined;
    }
    return false;
  }
  focus() { global.document.activeElement = this; }
}
function mountDom() {
  const header = new El(null);
  header.attrs['data-job-status'] = '';
  const frag = new El('job-status-fragment');
  frag.attrs['data-job-state'] = 'not_started';
  const badge = new El(null, 'span');
  badge.attrs['data-job-badge'] = '';
  badge.attrs['data-status-label'] = '未開始';
  badge.textContent = '未開始';
  const trigger = new El(null, 'button');
  trigger.attrs['data-job-trigger'] = '';
  frag.appendChild(badge);
  frag.appendChild(trigger);
  header.appendChild(frag);
  const body = new El(null);
  body.attrs['hx-get'] = '/fragments/dashboard/valuation';
  const container = new El(null);
  container.attrs['data-widget-container'] = '';
  for (const id of ['valuation','holdings','indices','news','trigger']) {
    const w = new El(null);
    w.attrs['data-widget-id'] = id;
    w.attrs['data-widget-visible'] = '';
    container.appendChild(w);
  }
  const grid = new El(null);
  grid.attrs['data-dashboard'] = '';
  body.attrs['hx-get'] = '/fragments/dashboard/valuation';
  grid.appendChild(body);
  const listeners = {};
  global.document = {
    activeElement: null,
    addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
    dispatchEvent: e => { (listeners[e.type] || []).forEach(fn => fn(e)); },
    contains: el => el === header || el === frag || el === badge || el === trigger,
    querySelector: sel => sel === '[data-job-status]' ? header
      : sel === '[data-dashboard]' ? grid
      : sel === '[data-widget-container]' ? container
      : sel === '#job-status-fragment' ? frag : null,
    createElement: () => new El(null),
  };
  return {header, frag, badge, trigger, body, grid, container, listeners};
}

let ajaxCalls = [];
global.CustomEvent = class CustomEvent { constructor(type) { this.type = type; } };
let alpineStore = null;
global.window = {
  addEventListener: () => {},
  localStorage: { getItem: () => null, setItem: () => {} },
  htmx: {
    process: () => {},
    ajax: (method, url, opts) => { ajaxCalls.push({method, url, opts}); },
  },
  Alpine: {
    data: () => {},
    store: (key, value) => {
      if (value !== undefined) alpineStore = value;
      return alpineStore;
    },
    nextTick: fn => fn(),
  },
};

let dom = mountDom();
const mod = require(JS_PATH);
// alpine:init を明示発火して store プロキシを確立する。
global.document.dispatchEvent({ type: 'alpine:init' });
const h = mod.jobHelpers;
function fire(name, detail) {
  global.document.dispatchEvent({ type: name, detail: detail || {} });
}

// --- job state machine -------------------------------------------------
// beforeRequest でポーリング開始＋多重押下防止。
fire('htmx:beforeRequest', {elt: dom.trigger});
assert.strictEqual(h.state.polling, true, 'startPolling on beforeRequest');
assert.strictEqual(dom.trigger.disabled, true, 'disable trigger on beforeRequest');
assert.strictEqual(dom.frag.getAttribute('hx-trigger'), 'every 30s');

// running tick はポーリング継続、announce は同じラベルなら no-op。
dom.frag.attrs['data-job-state'] = 'running';
dom.badge.attrs['data-status-label'] = '取得中…';
fire('htmx:afterSwap', {target: dom.frag});
assert.strictEqual(h.state.polling, true);
assert.strictEqual(h.isTerminal(h.currentState()), false);

// success tick で stopPolling + refreshWidgets(4widget 分の ajax)。
dom.frag.attrs['data-job-state'] = 'success';
dom.badge.attrs['data-status-label'] = '取得完了 15:42';
ajaxCalls = [];
fire('htmx:afterSwap', {target: dom.frag});
assert.strictEqual(h.state.terminalReached, true);
assert.strictEqual(h.state.polling, false, 'stopPolling on success');
assert.strictEqual(ajaxCalls.length, 1, 'refreshWidgets issues hx ajax per body');
assert.strictEqual(ajaxCalls[0].url, '/fragments/dashboard/valuation');

// failed tick も terminal。
dom.frag.attrs['data-job-state'] = 'failed';
dom.badge.attrs['data-status-label'] = '取得失敗';
fire('htmx:afterSwap', {target: dom.frag});
assert.strictEqual(h.isTerminal('failed'), true);

// --- Alpine proxy bookkeeping -----------------------------------------
assert.ok(alpineStore, 'Alpine store registered on alpine:init');
assert.strictEqual(typeof alpineStore.visible, 'function');
assert.strictEqual(typeof alpineStore.jobAnnouncementActive, 'function');
// currentState() が store の jobState を更新する。
dom.frag.attrs['data-job-state'] = 'success';
h.currentState();
assert.strictEqual(alpineStore.state.jobState, 'success');
assert.strictEqual(alpineStore.jobAnnouncementActive(), true);
dom.frag.attrs['data-job-state'] = 'not_started';
h.currentState();
assert.strictEqual(alpineStore.jobAnnouncementActive(), false);

// --- before-swap 503 は swap target 側で shouldSwap=true になる ----------
function extractBeforeSwap(text) {
  const m = text.match(/hx-on::before-swap="([^"]+)"/);
  assert.ok(m, 'hx-on::before-swap attribute present');
  // Jinja の条件式部分は除去済みの描画後 HTML を想定。
  return m[1].replace(/&quot;/g, '"').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}
for (const [name, text] of Object.entries(TEMPLATES)) {
  const handler = extractBeforeSwap(text);
  const event = {detail: {xhr: {status: 503}, shouldSwap: false}};
  // htmx は属性値を関数本体として評価する（event がスコープに存在）。
  new Function('event', handler)(event);
  assert.strictEqual(event.detail.shouldSwap, true, name + ' swaps on 503');
  const okEvent = {detail: {xhr: {status: 200}, shouldSwap: false}};
  new Function('event', handler)(okEvent);
  assert.strictEqual(okEvent.detail.shouldSwap, false, name + ' leaves 2xx to htmx default');
}

// --- Alpine proxy visibility 書き込み（widget → header store） ----------
const widgetComp = mod.dashboardWidgets();
widgetComp.toggleVisible('trigger', {preventDefault() {}});
assert.strictEqual(alpineStore.state.trigger, false);
assert.strictEqual(alpineStore.visible('trigger'), false);
assert.strictEqual(widgetComp.isHidden('trigger'), true);

console.log('job state machine node probe: PASS');
"""


def _probe_source() -> str:
    """Node 実行用のソースを組み立てる。"""
    probe = NODE_PROBE.replace("JS_PATH", json.dumps(str(DASHBOARD_JS)))
    templates = {}
    for name, path in (
        ("error", PROJECT_ROOT / "app/templates/partials/error.html"),
        ("job_status", PROJECT_ROOT / "app/templates/partials/dashboard/job_status.html"),
        ("dashboard", PROJECT_ROOT / "app/templates/dashboard.html"),
    ):
        templates[name] = path.read_text()
    probe = probe.replace("TEMPLATES", json.dumps(templates))
    return probe


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_job_state_machine_js_contract():
    """Node で job 状態機械／ポーリング／store 同期を実行検証する。"""
    result = subprocess.run(
        ["node", "-e", _probe_source()],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "job state machine node probe: PASS" in result.stdout
