"""Story 3.1: screening.js の Node probe テスト.

JS の EnvelopeStore / Enter / aria-sort 仕様を Node 上で直接検証する。
"""

import json
import subprocess
from pathlib import Path

import pytest

JS_PATH = Path(__file__).resolve().parents[4] / "app" / "static" / "js" / "screening.js"
PROBE = r"""
const api = require(process.argv[1]);
const out = {};
const state = api.createStore();
out.default = state.read();
const next = api.normalizeState({
    version: 1,
    condition: { per_min: "10", roe_min: "", bad: "x" },
    sort: { key: "per", direction: "desc" },
    offset: 20,
});
out.next = next;
out.query = api.buildQuery(next);
out.queryObject = api.buildQueryObject(next);
out.badVersion = api.normalizeState({ version: 99 }).version;
out.sortToggled = api.toggleSort(next, "per");
out.sortNewKey = api.toggleSort(next, "pbr");
out.fromUrl = api.stateFromQuery("?per_min=8&roe_min=8&sort_by=pbr&sort_dir=desc&offset=50");
out.urlRoundTrip = api.stateToQuery(out.fromUrl);
out.badUrl = api.stateFromQuery("?sort_by=drop_table&sort_dir=sideways&offset=x");
out.defaultUrl = api.stateToQuery(api.defaultState());
out.fractionalOffset = api.stateFromQuery("?offset=1.5").offset;
out.badConditionUrl = api.stateFromQuery("?per_min=abc&period_from=not-a-date&roe_min=8");
// SWAP_FOCUS: 差し替え後に件数要素へフォーカスが戻ることを DOM スタブで検証する。
const focused = [];
const count = { focus: () => focused.push("count") };
const stubContainer = {
  dataset: {screeningFocusPending: "1"},
  querySelector: () => count,
};
global.document = { querySelector: () => stubContainer };
api.focusScreeningCount();
out.focusAfterSwap = focused.slice();
out.pendingCleared = stubContainer.dataset.screeningFocusPending === "";
focused.length = 0;
stubContainer.dataset.screeningFocusPending = "";
api.focusScreeningCount();
out.focusWithoutPending = focused.slice();
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def probe():
    """Node で screening.js を読み込み、JSON を返す。"""
    result = subprocess.run(
        ["node", "-e", PROBE, str(JS_PATH)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_versioned_envelope_store(probe):
    """既定 state と versioned envelope の正規化を検証する。"""
    assert probe["default"]["version"] == 1
    assert probe["default"]["condition"] == {}
    assert probe["next"]["condition"] == {"per_min": "10"}
    assert probe["badVersion"] == 1


def test_query_serialization_uses_offset_and_limits_page(probe):
    """limit=100 / offset が必須で、空条件はクエリに現れない。"""
    query = probe["query"]
    assert "limit=100" in query
    assert "offset=20" in query
    assert "per_min=10" in query
    assert "roe_min" not in query
    assert "sort_by=per" in query
    assert "sort_dir=desc" in query


def test_htmx_vals_receives_object_not_query_string(probe):
    """hx-vals=js に渡す値はオブジェクト（URL クエリ文字列ではない）。"""
    obj = probe["queryObject"]
    assert isinstance(obj, dict)
    assert obj == {
        "per_min": "10",
        "limit": 100,
        "offset": 20,
        "sort_by": "per",
        "sort_dir": "desc",
    }


def test_ime_flag_exposed():
    """IME 判定用の rules がコード内に存在する（keyCode 229 / isComposing）。"""
    source = JS_PATH.read_text(encoding="utf-8")
    assert "isComposing" in source
    assert "keyCode === 229" in source
    assert "compositionstart" in source


def test_sort_toggle_uses_aria_directions(probe):
    """同じキーは昇降を反転、別キーは昇順。"""
    assert probe["sortToggled"]["sort"] == {"key": "per", "direction": "asc"}
    assert probe["sortNewKey"]["sort"] == {"key": "pbr", "direction": "asc"}
    source = JS_PATH.read_text(encoding="utf-8")
    assert "aria-sort" in source
    assert "▲" in source and "▼" in source


def test_url_state_roundtrip(probe):
    """URL -> state -> URL で条件・sort・offset が保持される。"""
    state = probe["fromUrl"]
    assert state["condition"] == {"per_min": "8", "roe_min": "8"}
    assert state["sort"] == {"key": "pbr", "direction": "desc"}
    assert state["offset"] == 50
    query = probe["urlRoundTrip"]
    assert "sort_by=pbr" in query and "sort_dir=desc" in query
    assert "offset=50" in query and "limit=100" in query
    assert "per_min=8" in query and "roe_min=8" in query


def test_url_state_rejects_invalid_offset_and_conditions(probe):
    """小数 offset と不正条件値は状態へ載らず既定へフォールバックする。"""
    assert probe["fractionalOffset"] == 0
    assert probe["badConditionUrl"]["condition"] == {"roe_min": "8"}


def test_focus_restored_after_fragment_swap(probe):
    """差し替え後は件数要素へフォーカスが戻り、フラグが消費される（SWAP_FOCUS）。"""
    assert probe["focusAfterSwap"] == ["count"]
    assert probe["pendingCleared"] is True
    assert probe["focusWithoutPending"] == []


def test_invalid_url_sort_falls_back_to_defaults(probe):
    """不正な sort / offset は既定値へフォールバックする。"""
    bad = probe["badUrl"]
    assert bad["sort"] == {"key": "symbol", "direction": "asc"}
    assert bad["offset"] == 0
    assert "sort_by" not in probe["defaultUrl"]


# Story 3.2 review: install() を実 DOM スタブ上で動かし、URL 復元・popstate・
# 行 Enter・ページャ・aria-busy の配線を検証する（pure helper だけでは届かない）。
RUNTIME_PROBE = r"""
const api = require(process.argv[1]);
const out = {listeners: {}, triggered: [], navigated: [], busy: [], announced: []};
function el(attrs, text) {
  return {
    attrs: attrs || {}, textContent: text || "", dataset: {}, children: [],
    getAttribute(k) {
      return Object.prototype.hasOwnProperty.call(this.attrs,k) ? this.attrs[k] : null;
    },
    setAttribute(k,v) { this.attrs[k] = v; },
    hasAttribute(k) { return this.getAttribute(k) !== null; },
    addEventListener(n,f) { (this.events = this.events || {})[n] = f; },
    querySelector(sel) { return this._q && this._q[sel] || null; },
    querySelectorAll(sel) { return this._qa && this._qa[sel] || []; },
    closest(sel) { return sel === "[data-screening-container]" ? container : null; },
    get parentNode() { return this._parent || null; },
    focus() { out.navigated.push("focus:" + this.getAttribute("data-screening-count")); },
  };
}
const sortButtons = [
  el({"data-sort-key": "roe", "data-sort-label": "ROE", "aria-label": "ROE で並び替え"}, "ROE"),
  el({"data-sort-key": "per", "data-sort-label": "PER", "aria-label": "PER で並び替え"}, "PER"),
];
sortButtons.forEach(b => { b._parent = el({"scope": "col"}); b._parent.tagName = "TH"; });
const link = el({"data-screening-row-link": "1", "href": "/stocks/7203?q=a%3D1"}, "7203");
const row = el({"data-screening-row": "7203", "tabindex": "0"}, "");
row._q = {"[data-screening-row-link]": link};
const pager = el({"data-pager-next": "1", "data-offset": "100"}, "次へ");
const count = el({"data-screening-count": "1", "tabindex": "-1"}, "42 件");
const announcement = el(
  {"data-screening-announcement": "1", "role": "status", "aria-live": "polite"}, "");
const container = el({"data-screening-container": "1", "aria-busy": "false"}, "");
container._q = {"[data-screening-count]": count, "[data-screening-announcement]": announcement};
container._qa = {"[data-sort-key]": sortButtons};
container.addEventListener = function(n,f){ (this.events = this.events || {})[n] = f; };
const formInput = el({"data-filter-input": "1"}, "");
formInput.name = "per_min";
formInput.value = "";
const form = el({"data-screening-form": ""}, "");
form._qa = {"[data-filter-input]": [formInput]};
form._q = {"[data-screening-apply]": el({"data-screening-apply": "1"}, "適用")};
const doc = el({}, "");
doc._q = {"[data-screening-form]": form, "[data-screening-container]": container};
doc.addEventListener = (n,f) => { out.listeners[n] = f; };
doc.body = el({}, "");
const history = {state: null, replaceState(s,t,u){ this.last = u; }};
const win = {
  location: {
    search: "?per_min=8&sort_by=roe&sort_dir=desc&offset=50",
    pathname: "/screener",
    hash: "",
  },
  history: history,
  addEventListener(n,f){ (this.events = this.events || {})[n] = f; },
  htmx: {trigger(t,n){ out.triggered.push(n); }},
};
api.install(doc, win);
out.restoredForm = formInput.value;
out.restoredIndicators = sortButtons.map(b => [
  b.getAttribute("data-sort-key"), b.parentNode.getAttribute("aria-sort"),
  b.textContent, b.getAttribute("aria-label"),
]);
out.initialUrl = history.last;
// 行 Enter（フォーカスは tr）
out.navigated.length = 0;
win.location.href = "";
container.events.keydown({target: row, key: "Enter", isComposing: false, preventDefault(){}});
out.rowEnterHref = win.location.href;
// ページャ
out.triggered.length = 0;
container.events.click({target: pager});
out.pagerOffset = win.screeningStore.read().offset;
out.pagerUrl = history.last;
out.pagerTriggered = out.triggered.slice();
out.busyAfterPublish = container.getAttribute("aria-busy");
out.announced = announcement.textContent;
out.countAfterPublish = count.textContent;
// popstate: ブラウザ Back で URL -> state
win.location.search = "?roe_min=8&sort_by=pbr&sort_dir=asc&offset=0";
win.events.popstate();
out.afterPop = win.screeningStore.read();
out.afterPopUrl = history.last;
// afterSettle: busy 解除 + 告知
out.listeners["htmx:afterSettle"]({target: container});
out.busyAfterSettle = container.getAttribute("aria-busy");
out.announcedAfterSettle = announcement.textContent;
out.countAfterSettle = count.textContent;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def runtime_probe():
    """install() を DOM スタブ上で実行した結果を返す。"""
    result = subprocess.run(
        ["node", "-e", RUNTIME_PROBE, str(JS_PATH)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_install_restores_url_state_and_dom(runtime_probe):
    """初期化時に URL から条件・sort・offset を復元し DOM へ反映する。"""
    assert runtime_probe["restoredForm"] == "8"
    indicators = runtime_probe["restoredIndicators"]
    assert indicators[0][0] == "roe"
    assert indicators[0][1] == "descending"
    assert indicators[0][2].endswith("▼")
    assert indicators[1][1] == "none"
    assert "per_min=8" in runtime_probe["initialUrl"]
    assert "sort_by=roe&sort_dir=desc" in runtime_probe["initialUrl"]


def test_install_row_enter_navigates_to_detail(runtime_probe):
    """行にフォーカスして Enter で詳細リンクへ遷移する（ROW_ENTER）。"""
    assert runtime_probe["rowEnterHref"].startswith("/stocks/7203?")


def test_install_pager_and_busy_and_announce(runtime_probe):
    """ページャ・aria-busy・告知・popstate 復元が配線されている。"""
    assert runtime_probe["pagerOffset"] == 100
    assert runtime_probe["pagerTriggered"] == ["screening:filter"]
    assert runtime_probe["busyAfterPublish"] == "true"
    assert "roe desc" in runtime_probe["announced"]
    assert runtime_probe["countAfterPublish"] == "42 件"
    assert "offset=100" in runtime_probe["pagerUrl"]
    assert runtime_probe["afterPop"]["sort"] == {"key": "pbr", "direction": "asc"}
    assert runtime_probe["afterPop"]["condition"] == {"roe_min": "8"}
    assert runtime_probe["busyAfterSettle"] == "false"
    assert "pbr asc" in runtime_probe["announcedAfterSettle"]
    assert runtime_probe["countAfterSettle"] == "42 件"
