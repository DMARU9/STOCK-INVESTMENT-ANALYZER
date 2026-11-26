"""Story 2.3: チャートアダプタの Node 実行ベース契約テスト.

JS の文字列アサーションではなく、Node で chart.js を実際に読み込み、
8 タイムフレームの API 呼出・4h 集約・crosshair・ツールチップ/
aria-label 更新・no-data を検証する。外部依存なし。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CHART_JS = PROJECT_ROOT / "app" / "static" / "js" / "chart.js"
AUTH_JS = PROJECT_ROOT / "app" / "static" / "js" / "auth-token.js"

NODE_PROBE = r"""
const assert = require('assert');
// 共通トークン helper を Node でもロードし、app.js と同じキー列挙を共有する。
global.sessionStorage = { getItem: k => k === 'access_token' ? 'session-token' : null };
global.localStorage = { getItem: k => k === 'token' ? 'local-token' : null };
require(AUTH_PATH);
const adapter = require(JS_PATH);

// ---- 8 タイムフレームと 4h のクライアント側集約 -----------------------
assert.deepStrictEqual(adapter.TIMEFRAMES,
  ['1m','5m','15m','30m','1h','4h','1d','1wk']);
assert.strictEqual(adapter.apiTimeframe('4h'), '1h');
assert.strictEqual(adapter.endpoint('7203.T','4h'), '/api/v1/chart/7203.T/1h');
assert.strictEqual(adapter.endpoint('7203.T','1h'), '/api/v1/chart/7203.T/1h');

const bars = [
  {time:'2026-01-05T09:00', open:100, high:110, low:95,  close:108, volume:10},
  {time:'2026-01-05T10:00', open:108, high:120, low:105, close:115, volume:20},
  {time:'2026-01-05T11:00', open:115, high:118, low:110, close:112, volume:30},
  {time:'2026-01-05T12:00', open:112, high:114, low:100, close:101, volume:40},
  {time:'2026-01-05T13:00', open:101, high:105, low:99,  close:104, volume:50},
];
const aggregated = adapter.preparePoints('4h', bars);
assert.strictEqual(aggregated.length, 1, '端数の 1 本は partial bar として除外する');
assert.deepStrictEqual(aggregated[0], {
  time:'2026-01-05T09:00', open:100, high:120, low:95, close:101, volume:100});
assert.strictEqual(adapter.preparePoints('1h', bars).length, bars.length);
// crosshair / aria のテスト用に 8 本（= 2 グループ）揃えた系列を作る。
const fullBars = bars.concat([
  {time:'2026-01-05T14:00', open:104, high:106, low:103, close:105, volume:60},
  {time:'2026-01-05T15:00', open:105, high:109, low:104, close:108, volume:70},
  {time:'2026-01-05T16:00', open:108, high:112, low:105, close:110, volume:80},
]);
const fullAggregated = adapter.preparePoints('4h', fullBars);
assert.strictEqual(fullAggregated.length, 2);

// ---- createChart が唯一の入口で LightweightCharts を通す ---------------
let createCalls = [];
let seriesSets = [];
const fakeLib = {
  CandlestickSeries: 'candlestick',
  createChart(host, config) {
    createCalls.push({host, config});
    return {
      addSeries(type) {
        assert.strictEqual(type, 'candlestick');
        return { setData(data) { seriesSets.push(data); } };
      },
      timeScale() { return { fitContent() {} }; },
      setCrosshairPosition() {},
    };
  },
};
const host = { clientWidth: 640 };
const built = adapter.createChart(host, fullAggregated, { global: {LightweightCharts: fakeLib} });
assert.strictEqual(createCalls.length, 1);
assert.strictEqual(createCalls[0].config.height, adapter.CHART_HEIGHT);
assert.strictEqual(seriesSets.length, 1);
assert.strictEqual(seriesSets[0].length, 2);
assert.ok(built.chart && built.series);

// ---- hover / focus 共通のツールチップと aria-label ---------------
const label = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const tooltip = {textContent:''};
adapter.updateAccessible(label, tooltip, aggregated[0]);
assert.ok(label.attrs['aria-label'].includes('終値 101'));
assert.ok(label.attrs['aria-label'].includes('出来高 100'));
assert.ok(tooltip.textContent.includes('終値 101'));
assert.ok(tooltip.textContent.includes('出来高 100'));

// ---- ArrowLeft/Right で crosshair が 1 点だけ移動 ----------------
const state = adapter.controller();
state.points = fullAggregated;
state.chart = built;
let crosshairMoves = [];
built.chart.setCrosshairPosition = function(price, time) {
  crosshairMoves.push({price, time});
};
const press = (key) => ({key, prevented:false, preventDefault(){this.prevented = true;}});
let ev = press('ArrowRight');
assert.strictEqual(adapter.onKeydown(state, ev), true);
assert.strictEqual(ev.prevented, true);
assert.strictEqual(state.selected, 1);
assert.strictEqual(crosshairMoves.length, 1);
assert.strictEqual(crosshairMoves[0].time, fullAggregated[1].time);
assert.strictEqual(adapter.onKeydown(state, press('ArrowRight')), true);
assert.strictEqual(state.selected, 1, '末尾を超えない');
assert.strictEqual(adapter.onKeydown(state, press('ArrowLeft')), true);
assert.strictEqual(state.selected, 0);
adapter.onKeydown(state, press('ArrowLeft'));
assert.strictEqual(state.selected, 0, '先頭より前へ行かない');
assert.strictEqual(adapter.onKeydown(state, press('a')), false);
assert.strictEqual(adapter.onKeydown(state, {key:'ArrowLeft', isComposing:true}), false);

// ---- crosshair は series の変換後時刻を使う（生文字列と不一致しない） ----
const state3 = adapter.controller();
state3.points = fullAggregated;
state3.times = adapter.toSeriesData(fullAggregated).map(p => p.time);
state3.chart = built;
let convertedMoves = [];
built.chart.setCrosshairPosition = function(price, time) { convertedMoves.push(time); };
adapter.onKeydown(state3, press('ArrowRight'));
assert.strictEqual(convertedMoves.length, 1);
assert.strictEqual(typeof convertedMoves[0], 'number',
  'intraday は UNIX 秒で crosshair を動かす');

// ---- parseTime: 日足 business day / intraday JST -> UTC ----------------
assert.deepStrictEqual(adapter.parseTime('2026-01-05'), {year:2026, month:1, day:5});
assert.strictEqual(adapter.parseTime('2026-01-05T09:00'),
  Math.floor(Date.UTC(2026,0,5,0,0)/1000), '09:00 JST を UTC 00:00 に変換');
assert.strictEqual(adapter.parseTime('other'), 'other');

// ---- 旧チャートを remove してから描き直す（コンテナの積み上がり防止） ----
let removed = 0;
const removable = {
  chart:{remove(){removed++;}, setCrosshairPosition(){}},
  series:{}, points:fullAggregated, times:[],
};
const state4 = adapter.controller();
state4.chart = removable;
adapter.disposeChart(state4);
assert.strictEqual(removed, 1);
assert.strictEqual(state4.chart, null);
assert.deepStrictEqual(state4.times, []);

// ---- hover とキーボードが同じ point を参照する -------------------------
const state5 = adapter.controller();
state5.points = fullAggregated;
state5.times = [fullAggregated[0].time, fullAggregated[1].time];
const hoverLabel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const hoverTooltip = {textContent:''};
let hoverFn = null;
state5.chart = {chart:{subscribeCrosshairMove(fn){hoverFn = fn;}}, series:{}};
adapter.subscribeHover(state5, {label:hoverLabel, tooltip:hoverTooltip});
assert.ok(hoverFn, 'hover 購読が登録される');
hoverFn({time:fullAggregated[1].time});
assert.strictEqual(state5.selected, 1);
assert.ok(hoverLabel.attrs['aria-label'].includes('終値 ' + fullAggregated[1].close),
  'hover は選択した point の終値を伝える');
assert.ok(hoverTooltip.textContent.includes('出来高 ' + fullAggregated[1].volume));
hoverFn({time:'unknown-time'});
assert.strictEqual(state5.selected, 1, '未知時刻では選択を変えない');

// ---- no-data: 固定メッセージ + aria-busy 解除 --------------------
const panel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const empty = {textContent:'', attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
adapter.showNoData(panel, empty);
assert.strictEqual(panel.attrs['aria-busy'], 'false');
assert.strictEqual(empty.textContent, adapter.NO_DATA_MESSAGE);
assert.strictEqual(empty.textContent, 'この時間足のデータはありません。');

// ---- fetch options: Bearer トークンを sessionStorage/localStorage から付与 -------
global.sessionStorage = { getItem: k => k === 'access_token' ? 'session-token' : null };
global.localStorage = { getItem: k => k === 'token' ? 'local-token' : null };

// ---- 古いレスポンスが後から来ても現在のタブを上書きしない ------------
(async () => {
  const st = adapter.controller();
  const nodes2 = {root:{getAttribute:() => '7203.T'}, tabs:[], panel:panel,
                  canvas:null, label:null, tooltip:null, table:null, empty:empty};
  let resolveOld;
  const deferred = new Promise(r => { resolveOld = r; });
  const pending = adapter.selectTimeframe(st, nodes2, '1h', () => deferred);
  adapter.selectTimeframe(st, nodes2, '1d', () => Promise.resolve({items:bars}));
  await Promise.resolve(); await Promise.resolve();
  resolveOld({items:[]});
  await pending;
  assert.strictEqual(st.timeframe, '1d');
  assert.strictEqual(st.points.length, bars.length, '古い no-data が最新を消さない');
  console.log('stale-response probe: PASS');
})().catch(err => { console.error(err); process.exit(1); });

// ---- 全 8 タイムフレームで selectTimeframe が adapter を通る ------
const attrs = {};
const root = { getAttribute:k => k === 'data-symbol' ? '7203.T' : null };
const tabs = adapter.TIMEFRAMES.map(tf => ({
  attrs:{}, getAttribute:k => k === 'data-chart-tab' ? tf : null,
  setAttribute(k,v){this.attrs[k]=v;}, focus(){}, addEventListener(){},
}));
const nodes = {
  root, tabs, panel, canvas:null, label, tooltip,
  table:null, empty,
};
let fetched = [];
const fetchJson = (url, options) => {
  fetched.push({url, options});
  return Promise.resolve({items: bars});
};
(async () => {
  const state2 = adapter.controller();
  for (const tf of adapter.TIMEFRAMES) {
    await adapter.selectTimeframe(state2, nodes, tf, fetchJson);
    const tab = tabs.find(t => t.getAttribute('data-chart-tab') === tf);
    assert.strictEqual(tab.attrs['aria-selected'], 'true');
    assert.strictEqual(state2.points.length,
      adapter.preparePoints(tf, bars).length, tf + ' の点数が集約結果と一致');
  }
  assert.strictEqual(fetched.length, 8);
  assert.deepStrictEqual(fetched.map(c => c.url),
    adapter.TIMEFRAMES.map(tf => adapter.endpoint('7203.T', tf)));
  // data-symbol から URL が組み立てられ、Bearer が付与される。
  fetched.forEach(c => {
    assert.ok(c.url.startsWith('/api/v1/chart/7203.T/'), c.url);
    assert.strictEqual(c.options.headers.Authorization, 'Bearer session-token');
  });
  // 単一パネルの aria-labelledby が選択タブへ追従する。
  assert.strictEqual(panel.attrs['aria-labelledby'], 'chart-tab-1wk');
  console.log('chart node probe: PASS');

  // data-symbol が空のときは `/chart//<tf>` を叩かず no-data を表示する
  const blankPanel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
  const blankEmpty = {textContent:'', attrs:{}, setAttribute(k,v){this.attrs[k]=v;},
    removeAttribute(k){delete this.attrs[k];}};
  const blankNodes = {
    root: {getAttribute: () => ''}, tabs, panel: blankPanel, canvas: null, label, tooltip,
    table: null, empty: blankEmpty,
  };
  const before = fetched.length;
  const blankState = adapter.controller();
  await adapter.selectTimeframe(blankState, blankNodes, '1m', fetchJson);
  assert.strictEqual(fetched.length, before);
  assert.strictEqual(blankPanel.attrs['aria-busy'], 'false');
  assert.strictEqual(blankEmpty.textContent, adapter.NO_DATA_MESSAGE);
})().catch(err => { console.error(err); process.exit(1); });

// ---- タブ矢印キーで selectTimeframe が走り、パネル参照も更新される -------
const keydownTabs = adapter.TIMEFRAMES.slice(0, 3).map(tf => ({
  attrs:{}, id:'chart-tab-' + tf,
  getAttribute:k => k === 'data-chart-tab' ? tf : (k === 'id' ? this.id : null),
  setAttribute(k,v){this.attrs[k]=v;}, focus(){this.focused = true;},
  listeners:{}, addEventListener(type, fn){this.listeners[type] = fn;},
}));
const keyboardNodes = {
  root:{getAttribute:k => k === 'data-symbol' ? '6501.T' : null,
        querySelector:sel => sel === '[data-chart-panel]' ? keyboardNodes.panel : null,
        querySelectorAll:sel => sel === '[data-chart-tab]' ? keydownTabs : []},
  tabs:keydownTabs, panel:{attrs:{}, setAttribute(k,v){this.attrs[k]=v;}},
  canvas:null, label:null, tooltip:null, table:null, empty:null,
};
let keyboardCalls = [];
const keyboardFetch = (url, options) => {
  keyboardCalls.push(url);
  return Promise.resolve({items: []});
};
adapter.mount(keyboardNodes.root, keyboardFetch);
keydownTabs[0].listeners.keydown({key:'ArrowRight', preventDefault(){}, isComposing:false});
assert.deepStrictEqual(keyboardCalls,
  [adapter.endpoint('6501.T','1m'), adapter.endpoint('6501.T','5m')],
  '矢印キーでも selectTimeframe が呼ばれる');
assert.strictEqual(keydownTabs[0].attrs['aria-selected'], 'false');
assert.strictEqual(keydownTabs[1].attrs['aria-selected'], 'true');
assert.strictEqual(keyboardNodes.panel.attrs['aria-labelledby'], 'chart-tab-5m');
assert.strictEqual(keydownTabs[1].focused, true);
keydownTabs[1].listeners.keydown({key:'ArrowLeft', preventDefault(){}, keyCode:229});
assert.strictEqual(keyboardCalls.length, 2, 'IME 変換中は矢印キーを無視する');

// ---- 障害は no-data と区別され、alert + 別メッセージになる --------------
const errorPanel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const errorEmpty = {textContent:'', attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const errorLabel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const errorTooltip = {textContent:'old tooltip'};
const errorNodes = {root:{getAttribute:() => '7203.T'}, tabs:[], panel:errorPanel,
                    canvas:null, label:errorLabel, tooltip:errorTooltip,
                    table:null, empty:errorEmpty};
(async () => {
  const st = adapter.controller();
  st.points = bars;
  await adapter.selectTimeframe(st, errorNodes, '1h', () => Promise.reject(new Error('network')));
  assert.strictEqual(errorEmpty.textContent, adapter.ERROR_MESSAGE);
  assert.strictEqual(errorEmpty.textContent, 'データ取得に失敗しました。');
  assert.strictEqual(errorEmpty.attrs.role, 'alert');
  assert.strictEqual(errorPanel.attrs['aria-busy'], 'false');
  assert.strictEqual(errorLabel.attrs['aria-label'], adapter.ERROR_MESSAGE);
  assert.strictEqual(errorTooltip.textContent, '');
  console.log('chart error probe: PASS');
})().catch(err => { console.error(err); process.exit(1); });

// ---- clientWidth 0 でもフォールバック幅で createChart が走る -------------
let zeroWidthCalls = [];
const zeroLib = {CandlestickSeries:'candlestick', createChart(host, config) {
  zeroWidthCalls.push({host, config});
  return {addSeries(){return {setData(){}};}, timeScale(){return {fitContent(){}};}};
}};
const widthBuilt = adapter.createChart(
  {clientWidth:0}, aggregated, {global:{LightweightCharts:zeroLib}});
assert.strictEqual(zeroWidthCalls.length, 1);
assert.strictEqual(zeroWidthCalls[0].config.width, 360);
assert.ok(widthBuilt.chart);

// ---- 端数グループの除外と volume の null 保持 ------------------------
const partialBars = bars.concat([
  {time:'2026-01-05T14:00', open:104, high:106, low:103, close:105, volume:60},
  {time:'2026-01-05T15:00', open:105, high:109, low:104, close:108, volume:null},
]);
const partial = adapter.preparePoints('4h', partialBars);
assert.strictEqual(partial.length, 1, '4 本揃わない末尾は除外する');
const nullVolume = adapter.preparePoints('4h', [
  {time:'a', open:1, high:2, low:0, close:1, volume:null},
  {time:'b', open:1, high:2, low:0, close:1, volume:undefined},
  {time:'c', open:1, high:2, low:0, close:1},
  {time:'d', open:1, high:2, low:0, close:1, volume:null},
]);
assert.strictEqual(nullVolume.length, 1);
assert.strictEqual(nullVolume[0].volume, null, '全件欠損の出来高は 0 にしない');

// ---- no-data 後に canvas focus / mousemove しても aria-label は保持 ----
const focusLabel = {attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const focusTooltip = {textContent:'stale'};
const focusEmpty = {textContent:'', attrs:{}, setAttribute(k,v){this.attrs[k]=v;}};
const focusNodes = {root:{getAttribute:() => '7203.T'}, tabs:[],
  panel:{attrs:{}, setAttribute(k,v){this.attrs[k]=v;}},
  canvas:{addEventListener(t,fn){this[t]=fn;}},
  label:focusLabel, tooltip:focusTooltip, table:null, empty:focusEmpty};
const focusTab = {getAttribute:k => k === 'data-chart-tab' ? '1m' : null,
                  setAttribute(){}, addEventListener(){}};
const focusState = adapter.mount({
  getAttribute: () => '7203.T',
  querySelector: sel => sel === '[data-chart]' ? focusNodes.root :
    (sel === '[data-chart-canvas]' ? focusNodes.canvas :
     sel === '[data-chart-aria-label]' ? focusLabel :
     sel === '[data-chart-tooltip]' ? focusTooltip :
     sel === '[data-chart-empty]' ? focusEmpty : null),
  querySelectorAll: () => [focusTab],
}, () => Promise.resolve({items: []}));
(async () => {
  await Promise.resolve(); await Promise.resolve();
  focusNodes.canvas.focus();
  focusNodes.canvas.mousemove();
  assert.strictEqual(focusLabel.attrs['aria-label'], adapter.NO_DATA_MESSAGE);
  assert.strictEqual(focusTooltip.textContent, '', 'no-data のツールチップを空に保つ');
  console.log('chart no-data focus probe: PASS');
})().catch(err => { console.error(err); process.exit(1); });
"""


def _probe_source() -> str:
    return NODE_PROBE.replace("AUTH_PATH", json.dumps(str(AUTH_JS))).replace(
        "JS_PATH", json.dumps(str(CHART_JS))
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_chart_js_contract():
    """Node で 8 タイムフレーム・crosshair・no-data の契約を実行検証する。"""
    result = subprocess.run(
        ["node", "-e", _probe_source()],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "chart node probe: PASS" in result.stdout
    assert "stale-response probe: PASS" in result.stdout
