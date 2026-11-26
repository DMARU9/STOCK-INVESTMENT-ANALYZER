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


# Story 3.3: 保存条件 envelope / fingerprint / 型検証 / 書き込み失敗。
SAVED_PROBE = r"""
const api = require(process.argv[1]);
const out = {};
const cond = {roe_min: "8", per_min: "10"};
function winOf(raw) {
  const data = {};
  if (raw !== undefined) data[api.STORAGE_KEY] = raw;
  return {localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(data,k) ? data[k] : null; },
    setItem(k,v) { data[k] = v; },
  }};
}
out.fingerprint = api.conditionFingerprint(cond);
out.fingerprintReordered = api.conditionFingerprint({per_min: "10", roe_min: "8"});
out.fingerprintCanonical = api.conditionFingerprint({per_min: "10.0", roe_min: "8"});
out.invalidHex = api.normalizeState({version: 1, condition: {per_min: "0x10"}}).condition;
out.invalidDate = api.normalizeState({version: 1, condition: {period_from: "2024-99-99"}}).condition;
out.invalidCalendarDate = api.normalizeState({version: 1, condition: {period_from: "2024-02-30"}}).condition;
out.invalidLeapDate = api.normalizeState({version: 1, condition: {period_from: "2023-02-29"}}).condition;
out.badLabel = api.readSavedConditions(winOf(JSON.stringify({version: 1, payload: [
  {label: "改竄", condition: {roe_min: "8"}, fingerprint: api.conditionFingerprint({roe_min: "8"})},
]})));
out.mixedPayload = api.readSavedConditions(winOf(JSON.stringify({version: 1, payload: [
  {condition: {per_min: "10"}, fingerprint: api.conditionFingerprint({per_min: "10"})},
  {condition: {roe_min: "8"}, fingerprint: "bogus"},
  {condition: {pbr_min: "1"}, fingerprint: api.conditionFingerprint({pbr_min: "1"})},
]})));
out.label = api.conditionLabel(cond);
function fakeWin(raw, failWrite) {
  const data = {};
  if (raw !== undefined) data[api.STORAGE_KEY] = raw;
  return {
    localStorage: {
      getItem(k) { return Object.prototype.hasOwnProperty.call(data,k) ? data[k] : null; },
      setItem(k,v) {
        if (failWrite) { const e = new Error("QuotaExceededError"); e.name = "QuotaExceededError"; throw e; }
        data[k] = v;
      },
    },
  };
}
const payload = [{label: "ROE 8", condition: cond, fingerprint: api.conditionFingerprint(cond)}];
out.empty = api.readSavedConditions(fakeWin());
out.valid = api.readSavedConditions(fakeWin(JSON.stringify({version: 1, payload: payload})));
out.badVersion = api.readSavedConditions(fakeWin(JSON.stringify({version: 99, payload: payload})));
out.badPayload = api.readSavedConditions(fakeWin(JSON.stringify({version: 1, payload: "x"})));
out.badCondition = api.readSavedConditions(fakeWin(JSON.stringify({version: 1, payload: [
  {label: "x", condition: {per_min: "abc"}, fingerprint: api.conditionFingerprint({per_min: "abc"})},
]})));
out.brokenJson = api.readSavedConditions(fakeWin("{not json"));
out.duplicate = api.hasDuplicate(out.valid, cond);
out.noDuplicate = api.hasDuplicate(out.valid, {roe_min: "12"});
const writable = fakeWin();
out.writeOk = api.writeSavedConditions(writable, payload);
out.roundTrip = api.readSavedConditions(writable);
out.writeFail = api.writeSavedConditions(fakeWin(undefined, true), payload);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def saved_probe():
    """Node で保存条件 helper を検証する。"""
    result = subprocess.run(
        ["node", "-e", SAVED_PROBE, str(JS_PATH)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_saved_condition_fingerprint_and_label(saved_probe):
    """fingerprint は条件順・数値表記非依存、ラベルは条件から決定的。"""
    assert saved_probe["fingerprint"] == saved_probe["fingerprintReordered"]
    assert saved_probe["fingerprint"] == saved_probe["fingerprintCanonical"]
    assert "PER 下限 10" in saved_probe["label"]
    assert "ROE 下限 8" in saved_probe["label"]
    assert saved_probe["invalidHex"] == {}
    assert saved_probe["invalidDate"] == {}
    assert saved_probe["invalidCalendarDate"] == {}
    assert saved_probe["invalidLeapDate"] == {}
    assert saved_probe["badLabel"][0]["label"] == "ROE 下限 8"
    assert len(saved_probe["mixedPayload"]) == 2


def test_saved_condition_envelope_validation(saved_probe):
    """不正 envelope は空配列へ、正規 envelope は型検証後に復元。"""
    assert saved_probe["empty"] == []
    assert saved_probe["valid"] == [
        {
            "label": "PER 下限 10 / ROE 下限 8",
            "condition": {"per_min": "10", "roe_min": "8"},
            "fingerprint": saved_probe["fingerprint"],
        }
    ]
    assert saved_probe["badVersion"] == []
    assert saved_probe["badPayload"] == []
    assert saved_probe["badCondition"] == []
    assert saved_probe["brokenJson"] == []


def test_saved_condition_duplicate_and_write_failure(saved_probe):
    """重複判定と QuotaExceeded の graceful 化。"""
    assert saved_probe["duplicate"] is True
    assert saved_probe["noDuplicate"] is False
    assert saved_probe["writeOk"] is True
    assert saved_probe["roundTrip"][0]["condition"] == {"per_min": "10", "roe_min": "8"}
    assert saved_probe["writeFail"] is False


# Story 3.3: install() 上の save / reset / chip ハンドラを DOM スタブで動かす。
SAVED_RUNTIME_PROBE = r"""
const api = require(process.argv[1]);
const out = {triggers: []};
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
    get firstChild() { return this.children.length ? this.children[0] : null; },
    appendChild(node) { this.children.push(node); return node; },
    removeChild(node) {
      const i = this.children.indexOf(node);
      if (i !== -1) this.children.splice(i, 1);
    },
    focus() {},
  };
}
const perMin = el({}, ""); perMin.name = "per_min"; perMin.value = "";
const roeMin = el({}, ""); roeMin.name = "roe_min"; roeMin.value = "";
const chips = el({"data-screening-saved-chips": "1"}, "");
const saveButton = el({"data-screening-save": "1"}, "条件を保存");
const resetButton = el({"data-screening-reset": "1"}, "リセット");
const form = el({"data-screening-form": ""}, "");
form._qa = {"[data-filter-input]": [perMin, roeMin]};
form._q = {
  "[data-screening-apply]": el({"data-screening-apply": "1"}, "適用"),
  "[data-screening-save]": saveButton,
  "[data-screening-reset]": resetButton,
  "[data-screening-saved-chips]": chips,
};
const count = el({"data-screening-count": "1"}, "0 件");
const filterAnnouncement = el({"data-screening-announcement": "1"}, "");
const container = el({"data-screening-container": "1", "aria-busy": "false"}, "");
container._q = {
  "[data-screening-count]": count,
  "[data-screening-announcement]": filterAnnouncement,
};
container._qa = {"[data-sort-key]": []};
const savedAnnouncement = el(
  {"data-screening-saved-announcement": "1"}, "");
const doc = el({}, "");
doc.body = el({}, "");
doc.createElement = (tag) => el({}, "");
doc._q = {
  "[data-screening-form]": form,
  "[data-screening-container]": container,
  "[data-screening-saved-announcement]": savedAnnouncement,
};
const store = {};
const win = {
  location: {search: "", pathname: "/screener", hash: ""},
  history: {state: null, replaceState(s,t,u) { this.last = u; }},
  localStorage: {
    getItem(k) { return store[k] === undefined ? null : store[k]; },
    setItem(k,v) { store[k] = v; },
  },
  addEventListener(n,f) { (this.events = this.events || {})[n] = f; },
  htmx: {trigger(t,n) { out.triggers.push(n); }},
};
const click = (button) => button.events.click({target: button, preventDefault() {}});
api.install(doc, win);
out.initialChips = chips.children.length;
perMin.value = ""; roeMin.value = "";
click(saveButton);
out.emptyAnnouncement = savedAnnouncement.textContent;
out.emptyStorage = api.readSavedConditions(win).length;
perMin.value = "8"; roeMin.value = "12";
click(saveButton);
out.savedAfterFirst = api.readSavedConditions(win).length;
out.envelopeKey = Object.keys(store).join(",");
out.announceAfterFirst = savedAnnouncement.textContent;
out.chipsAfterFirst = chips.children.length;
click(saveButton);
out.savedAfterDuplicate = api.readSavedConditions(win).length;
out.announceAfterDuplicate = savedAnnouncement.textContent;
out.chipsAfterDuplicate = chips.children.length;
click(resetButton);
out.inputsAfterReset = [perMin.value, roeMin.value];
out.announceAfterReset = savedAnnouncement.textContent;
out.urlAfterReset = win.history.last;
click(chips.children[0]);
out.inputsAfterChip = [perMin.value, roeMin.value];
out.urlAfterChip = win.history.last;
out.announceAfterChip = savedAnnouncement.textContent;
out.filterAnnounceAfterChip = filterAnnouncement.textContent;
out.chipType = chips.children[0].type;
out.chipAriaLabel = chips.children[0].getAttribute("aria-label");
store[api.STORAGE_KEY] = JSON.stringify({version: 1, payload: [
  {condition: {per_min: "5"}, fingerprint: api.conditionFingerprint({per_min: "5"})},
]});
(win.events.storage || (() => {}))({key: api.STORAGE_KEY});
out.chipsAfterStorage = chips.children.map((b) => b.getAttribute("data-saved-chip"));
out.triggerCount = out.triggers.length;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def saved_runtime_probe():
    """install() を DOM スタブ上で実行し、保存・再利用の結果を返す。"""
    result = subprocess.run(
        ["node", "-e", SAVED_RUNTIME_PROBE, str(JS_PATH)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_save_and_duplicate_announcement(saved_runtime_probe):
    """新規保存は1件、重複は件数不変で告知1回。"""
    assert saved_runtime_probe["savedAfterFirst"] == 1
    assert saved_runtime_probe["envelopeKey"] == "sia:v1:screening:conditions"
    assert saved_runtime_probe["announceAfterFirst"] == "保存しました。"
    assert saved_runtime_probe["chipsAfterFirst"] == 1
    assert saved_runtime_probe["savedAfterDuplicate"] == 1
    assert saved_runtime_probe["announceAfterDuplicate"] == "同じ条件が保存されています。"
    assert saved_runtime_probe["chipsAfterDuplicate"] == 1


def test_save_empty_and_initial_render(saved_runtime_probe):
    """空条件は保存せず、初期チップは localStorage から描画される。"""
    assert saved_runtime_probe["initialChips"] == 0
    assert saved_runtime_probe["emptyAnnouncement"] == "条件を入力してください。"
    assert saved_runtime_probe["emptyStorage"] == 0


def test_reset_and_chip_reapply(saved_runtime_probe):
    """リセットは初期状態、チップは条件と URL を復元する。"""
    assert saved_runtime_probe["inputsAfterReset"] == ["", ""]
    assert saved_runtime_probe["announceAfterReset"] == "条件をリセットしました。"
    assert "per_min" not in saved_runtime_probe["urlAfterReset"]
    assert saved_runtime_probe["inputsAfterChip"] == ["8", "12"]
    assert "per_min=8" in saved_runtime_probe["urlAfterChip"]
    assert "roe_min=12" in saved_runtime_probe["urlAfterChip"]
    # チップ適用の告知は結果側 live region（取得中）へ集約し、
    # 固定侧の保存通知領域は書き換えない（2領域の同時更新を避ける）。
    assert "per desc" not in saved_runtime_probe["filterAnnounceAfterChip"]
    assert "取得中" in saved_runtime_probe["filterAnnounceAfterChip"]
    assert saved_runtime_probe["chipType"] == "button"
    assert "適用" in saved_runtime_probe["chipAriaLabel"]
    assert saved_runtime_probe["chipsAfterStorage"] == ["per_min=5"]
    # 保存自体は再取得しない。リセットとチップ適用で2回の再取得。
    assert saved_runtime_probe["triggerCount"] == 2
