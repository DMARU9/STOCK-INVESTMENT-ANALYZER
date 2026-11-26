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


def test_htmx_vals_receives_object_not_query_string(probe):
    """hx-vals=js に渡す値はオブジェクト（URL クエリ文字列ではない）。"""
    obj = probe["queryObject"]
    assert isinstance(obj, dict)
    assert obj == {"per_min": "10", "limit": 100, "offset": 20}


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
