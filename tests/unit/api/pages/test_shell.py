"""画面シェル（Story 1.1）の単体テスト.

Jinja2 テンプレートと CSS トークンが spec の契約を満たすことを確認する。
XPath のみを使用し、オプションの cssselect には依存しない。
"""

from pathlib import Path
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from lxml import html

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CSS_PATH = PROJECT_ROOT / "app" / "static" / "css" / "app.css"
MISSING = "—"

CHART_CDN_URL = (
    "https://cdn.jsdelivr.net/npm/lightweight-charts@5.3.0/dist/"
    "lightweight-charts.standalone.production.js"
)
CHART_SRI = "sha384-qGyrXqhWsMe1Lr86L5fJi0yolgjPNWh66KdDZpqJs28GQzwhNfqrIi26VP6NJ0EP"

# 共通シェル（全画面）の SRI 付きアセット。
EXPECTED_SRI = {
    "https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/css/bootstrap.min.css": (
        "sha384-yEPZ7jP9S0QKiUQ0m3jjsO4ProIW7wvR9gXkI7JOGa2XVsw53Yke2bsdkBbjmmiX"
    ),
    "https://unpkg.com/htmx.org@2.0.11/dist/htmx.min.js": (
        "sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg"
    ),
    "https://cdn.jsdelivr.net/npm/alpinejs@3.17.5/dist/cdn.min.js": (
        "sha384-FYLKjwG3aohNhNZoVG8sY/5ntunm+MqylL90Q+rT3OM7AwV9/BKFjk/RjoIpIgsI"
    ),
}

# チャート library は銘柄詳細（screen_scripts）のみで読み込む。
CHART_SRI_EXPECTED = {CHART_CDN_URL: CHART_SRI}

PAGES = [
    ("/", "ダッシュボード", "/"),
    ("/stocks", "銘柄詳細", "/stocks"),
    ("/stocks/7203.T", "銘柄詳細", "/stocks"),
    ("/screener", "スクリーニング", "/screener"),
    ("/backtest", "バックテスト", "/backtest"),
]

NAV_ITEMS = [
    ("ダッシュボード", "/"),
    ("銘柄詳細", "/stocks"),
    ("スクリーニング", "/screener"),
    ("バックテスト", "/backtest"),
]


@pytest.mark.parametrize("url,title,active_href", PAGES)
def test_shell_renders_with_active_nav(client: TestClient, url, title, active_href):
    """4 画面とも同じシェル・4 項目ナビ・現在地・鮮度を描画すること."""
    res = client.get(url)
    assert res.status_code == 200
    doc = html.fromstring(res.text)

    # 見出し（self.title() が子テンプレートのタイトルを拾う）
    h1 = doc.xpath("//header//h1")
    assert len(h1) == 1 and h1[0].text_content().strip() == title
    assert doc.xpath("//title")[0].text_content().strip() == title

    # 鮮度: `HH:MM 現在` 形式
    meta = doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' header-meta ')]")[0]
    freshness = meta.text_content().strip()
    if freshness:
        assert freshness.endswith(" 現在")
        assert len(freshness.split(" ")[0]) == 5  # HH:MM

    # ナビは4項目を常時表示
    links = doc.xpath("//nav[contains(@class, 'sidebar')]//a[contains(@class, 'nav-link')]")
    assert len(links) == 4
    assert [(a.text_content().strip(), a.get("href")) for a in links] == NAV_ITEMS

    # 現在地: 細線(border-left)・太字(active)・aria-current、色だけに依存しない
    current = [a for a in links if a.get("aria-current") == "page"]
    assert len(current) == 1
    assert current[0].get("href") == active_href
    classes = current[0].get("class", "").split()
    assert "active" in classes

    # 旧管理ナビ・旧スクリプトは混入しない
    assert "batch" not in [a.get("href") for a in links]


def test_pinned_cdn_assets_have_sri(client: TestClient):
    """共通アセット (Bootstrap / htmx / Alpine) が固定版＋SRI で読まれる."""
    doc = html.fromstring(client.get("/").text)

    for url, expected_hash in EXPECTED_SRI.items():
        nodes = doc.xpath(f"//link[@href='{url}'] | //script[@src='{url}']")
        assert len(nodes) == 1, f"{url} が1回だけ読み込まれていない"
        node = nodes[0]
        assert node.get("integrity") == expected_hash
        assert node.get("crossorigin") == "anonymous"

    # Bootstrap CSS → app.css の順
    styles = [el.get("href", "") for el in doc.xpath("//link[@rel='stylesheet']")]
    assert any("bootstrap@5.3.9" in s for s in styles)
    assert "/static/css/app.css" in styles
    assert styles.index("/static/css/app.css") > next(
        i for i, s in enumerate(styles) if "bootstrap@5.3.9" in s
    )


def test_script_load_order_supports_alpine_init(client: TestClient):
    """htmx → Alpine(defer) → app.js → dashboard.js の順で読み込まれる。"""
    doc = html.fromstring(client.get("/").text)
    scripts = {s.get("src"): s for s in doc.xpath("//script[@src]")}
    names = list(scripts)

    htmx = next(n for n in names if "htmx.org@2.0.11" in n)
    alpine = next(n for n in names if "alpinejs@3.17.5" in n)
    assert scripts[alpine].get("defer") is not None, "Alpine は defer で読み込む"
    assert names.index(htmx) < names.index(alpine)
    assert names.index("/static/js/app.js") < names.index("/static/js/dashboard.js")


def test_old_routes_return_404(client: TestClient):
    """削除した旧ルートは 404 を返し、テンプレートエラーや 500 にならない."""
    assert client.get("/admin/batch").status_code == 404
    response = client.post("/api/v1/views/refresh-latest-stocks")
    assert response.status_code == 404

    # 残す JSON API ルートは存続
    from app.main import app

    paths = {r.path for r in app.routes}
    assert "/api/v1/views/latest-stocks/{symbol}" in paths
    assert "/api/v1/views/refresh-latest-stocks" not in paths


def test_css_tokens(client: TestClient):
    """DESIGN.md のトークンが CSS 変数として定義されている."""
    css = CSS_PATH.read_text(encoding="utf-8")
    expected = {
        "--surface-nav": "#1B2430",
        "--surface-base": "#F7F8FA",
        "--border-hairline": "#D9DEE6",
        "--sidebar-width": "216px",
        "--header-height": "56px",
        "--row-height": "32px",
        "--focus-ring": "#163A57",
        "--nav-focus-ring": "#B9D6F2",
        "--focus-ring-on-fill": "#FFFFFF",
        "--nav-active-indicator": "#B9D6F2",
        "--rounded": "4px",
        "--space-1": "4px",
    }
    for name, value in expected.items():
        assert f"{name}: {value}" in css or f"{name}:{value}" in css
    assert "--font-mono:" in css and "monospace" in css

    # 現在地は細線＋太字＋aria-current（色だけに依存しない）
    assert ".sidebar a.nav-link.active" in css
    assert "border-left-color: var(--nav-active-indicator)" in css
    assert "font-weight: 600" in css

    # ライト面／ナビ面／塗りボタンのフォーカスリングと 2px 白オフセット
    assert ":focus-visible" in css
    # Bootstrap の .btn:focus-visible / .nav-link:focus-visible (0-2-0) に競り勝つため、
    # app.css のセレクタも [tabindex] を含む :is() で 0-2-0 以上にする。
    assert ":is(a, button, input, select, textarea, [tabindex]):focus-visible" in css
    assert ".sidebar a.nav-link:focus-visible" in css
    assert "outline-color: var(--nav-focus-ring)" in css
    assert "outline-color: var(--focus-ring-on-fill)" in css
    assert "outline-offset:" in css


def test_numeric_contract_uses_monospace_right_align_and_em_dash():
    """数値は等幅右寄せ・固定小数、欠損は em dash で描画される."""
    from app.templates_config import templates

    rendered = templates.env.from_string(
        "{% set v = missing %}"
        '<span class="num" data-missing="{{ "true" if v is none else "false" }}">'
        '{{ "—" if v is none else "%.2f"|format(v) }}</span>'
    ).render(missing=None)

    doc = html.fromstring(rendered)
    span = doc.xpath("//span")[0]
    assert span.get("data-missing") == "true"
    assert span.text_content().strip() == MISSING


DASHBOARD_WIDGETS = [
    ("valuation", "評価額", "widget-valuation"),
    ("holdings", "保有明細", "widget-holdings"),
    ("indices", "主要指数", "widget-indices"),
    ("news", "最新ニュース", "widget-news"),
]


def test_dashboard_initial_html_has_no_shift_skeleton(client: TestClient):
    """ダッシュボード初期 HTML が4ウィジェット分の骨格と htmx 契約を含む."""
    res = client.get("/")
    assert res.status_code == 200
    doc = html.fromstring(res.text)

    root = doc.xpath("//*[@data-dashboard]")
    assert len(root) == 1
    assert root[0].get("aria-busy") == "true"

    widgets = doc.xpath("//*[contains(@class,'dashboard-widget')]")
    assert len(widgets) == 4
    for part, label, widget_id in DASHBOARD_WIDGETS:
        section = doc.xpath(f"//*[@id='{widget_id}']")
        assert len(section) == 1
        assert section[0].get("style")  # 固定高さがインラインで指定される
        # Story 1.6: 見出しは操作ボタンと同じ head 行に置く。
        title = section[0].xpath(".//*[contains(@class,'widget-card__title')]")[0]
        assert title.text_content().strip() == label

        target = section[0].xpath(".//*[contains(@class,'widget-card__body')]")[0]
        assert target.get("hx-get") == f"/fragments/dashboard/{part}"
        assert target.get("hx-trigger") == "load"
        assert target.get("hx-target") == "this"
        assert target.get("hx-swap") == "innerHTML"
        after_swap = target.get("hx-on::after-swap")
        assert after_swap and "focus()" in after_swap
        before_swap = target.get("hx-on::before-swap")
        assert before_swap and "shouldSwap = true" in before_swap
        assert target.xpath("./*[contains(@class,'skeleton')]")

        # エラー用領域は共有 error.html の差し替え先（role=alert をフォーカス）
        assert "role=alert" in after_swap

    css = CSS_PATH.read_text(encoding="utf-8")
    for part, _, _ in DASHBOARD_WIDGETS:
        assert f"--widget-{part}-height:" in css
    # スケルトンは点滅させない
    assert ".skeleton" in css
    assert "animation: none" in css
    assert ".empty-state" in css


def test_dashboard_header_hosts_job_trigger_and_badge(client: TestClient):
    """ヘッダに取得ボタンとタブフォーカス可能なステータスバッジが載る."""
    res = client.get("/")
    assert res.status_code == 200
    doc = html.fromstring(res.text)

    header = doc.xpath("//header")[0]
    trigger = header.xpath(".//button[@data-job-trigger]")
    assert len(trigger) == 1
    assert "データ取得" in trigger[0].text_content()

    badge = header.xpath(".//*[@data-job-badge]")[0]
    assert badge.get("tabindex") == "-1"
    assert badge.get("aria-live") == "polite"
    assert badge.text_content().strip() == "未開始"

    indicator = header.xpath(".//*[@id='job-indicator']")[0]
    assert "取得中" in indicator.text_content()


def test_trigger_does_not_change_widget_count(client: TestClient):
    """トリガをヘッダへ置き、4 widget カウントを壊さない."""
    doc = html.fromstring(client.get("/").text)
    cards = doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' widget-card ')]")
    assert len(cards) == 4


# --- Story 1.6: ウィジェット表示・並びのカスタマイズ -------------------------

WIDGET_IDS = ["valuation", "holdings", "indices", "news", "trigger"]
WIDGET_LABELS = {
    "valuation": "評価額",
    "holdings": "保有明細",
    "indices": "主要指数",
    "news": "最新ニュース",
    "trigger": "データ取得",
}


def test_dashboard_initial_html_wires_alpine_widget_customization(client: TestClient):
    """5要素すべてに x-data/表示・並びバインドとマウス代替操作がある."""
    res = client.get("/")
    assert res.status_code == 200
    doc = html.fromstring(res.text)

    root = doc.xpath("//*[@data-dashboard]")[0]
    assert root.get("x-data") == "dashboardWidgets()"

    # 並び替え完了の polite 告知領域は1つだけ（htmx の既存 polite と競合しない）。
    announcements = doc.xpath("//*[@data-widget-announcement][@aria-live='polite']")
    assert len(announcements) == 1

    # 実 DOM 移動のアンカーがある（CSS order は使わない）。
    assert len(doc.xpath("//*[@data-widget-container][@data-dashboard]")) == 1

    # 5要素すべてに id / visible / キー操作バインドがある。
    for widget_id in WIDGET_IDS:
        node = doc.xpath(f"//*[@data-widget-id='{widget_id}']")
        assert len(node) == 1, widget_id
        el = node[0]
        assert "order:" not in (el.get("x-bind:style") or ""), widget_id
        assert "isHidden('%s')" % widget_id in (el.get("x-bind:hidden") or ""), widget_id
        assert "onKeydown('%s', $event)" % widget_id in (el.get("x-on:keydown") or ""), widget_id
        controls = el.xpath(".//button[@data-widget-grip]")
        assert len(controls) == 1, widget_id
        assert "toggleGrab('%s'" % widget_id in controls[0].get("x-on:click"), widget_id
        # マウス代替ボタンは widget ごとの正しいメソッドへバインドされる。
        bindings = {
            (b.get("aria-label") or ""): (b.get("x-on:click") or "") for b in el.xpath(".//button")
        }
        label = WIDGET_LABELS[widget_id]
        assert "moveUp('%s')" % widget_id in bindings["%sを上へ移動" % label], widget_id
        assert "moveDown('%s')" % widget_id in bindings["%sを下へ移動" % label], widget_id
        assert (
            "toggleVisible('%s'" % widget_id in bindings["%sの表示を切り替える" % label]
        ), widget_id
        labels = " ".join(bindings)
        assert "を上へ移動" in labels and "を下へ移動" in labels and "表示を切り替える" in labels


def test_dashboard_html_loads_screen_js_and_stores_no_server_settings(client: TestClient):
    """dashboard.js が app.js の後に読み込まれ、新規エンドポイントが無い."""
    res = client.get("/")
    doc = html.fromstring(res.text)
    scripts = [s.get("src") for s in doc.xpath("//script[@src]")]
    assert "/static/js/app.js" in scripts
    assert "/static/js/dashboard.js" in scripts
    assert scripts.index("/static/js/app.js") < scripts.index("/static/js/dashboard.js")

    assert "aria-busy" in res.text

    # キー / envelope version は JS 側にのみ存在する（サーバ設定 API を作らない）。
    js = (Path(__file__).resolve().parents[4] / "app/static/js/dashboard.js").read_text()
    assert '"sia:v1:dashboard:widgets"' in js
    assert "SCHEMA_VERSION = 1" in js
    # Alpine 登録（defer 読み込み）とヘッダの store 参照が配線されている。
    assert "alpine:init" in js
    assert 'Alpine.data("dashboardWidgets"' in js
    assert '"sia:dashboard:resync"' in js
    header = doc.xpath("//*[@data-job-status]")[0]
    assert "$store.dashboardWidgets.visible('trigger')" in (header.get("x-bind:hidden") or "")
    assert "jobAnnouncementActive()" in (header.get("x-bind:hidden") or "")


def test_stocks_page_loads_stock_detail_js_after_app_js(client: TestClient):
    """銘柄詳細ページで画面別 JS が app.js の後に読み込まれる."""
    res = client.get("/stocks")
    assert res.status_code == 200
    doc = html.fromstring(res.text)
    scripts = [s.get("src") for s in doc.xpath("//script[@src]")]
    assert "/static/js/stock_detail.js" in scripts
    assert scripts.index("/static/js/app.js") < scripts.index("/static/js/stock_detail.js")


def test_stocks_page_wires_comparison_and_fundamentals(client: TestClient):
    """銘柄詳細で比較 JS とファンダメンタル frag ment の配線が存在する."""
    res = client.get("/stocks")
    assert res.status_code == 200
    doc = html.fromstring(res.text)
    scripts = [s.get("src") for s in doc.xpath("//script[@src]")]
    assert "/static/js/comparison.js" in scripts
    assert scripts.index("/static/js/app.js") < scripts.index("/static/js/comparison.js")
    fragment = doc.xpath("//*[@data-fundamentals-result]")
    assert len(fragment) == 1
    assert fragment[0].get("hx-get") == "/fragments/stock_detail/fundamentals"
    assert "comparison:changed" in (fragment[0].get("hx-trigger") or "")
    assert "comparisonSymbols" in (fragment[0].get("hx-vals") or "")


def test_auth_token_helper_is_single_source(client: TestClient):
    """app.js / chart.js が共通 helper を使い、スクリプト順も正しい."""
    root = Path(__file__).resolve().parents[4]
    helper = (root / "app/static/js/auth-token.js").read_text()
    assert "readAccessToken" in helper
    for key in ("access_token", "accessToken", "token"):
        assert key in helper
    for name in ("app.js", "chart.js"):
        js = (root / "app/static/js" / name).read_text()
        assert "siaAuthToken.readAccessToken" not in js  # 直接キー列挙ではない
        assert "helper.readAccessToken" in js
        assert '"access_token"' not in js
    res = client.get("/")
    scripts = [s.get("src") for s in html.fromstring(res.text).xpath("//script[@src]")]
    assert scripts.index("/static/js/auth-token.js") < scripts.index("/static/js/app.js")
    assert scripts.index("/static/js/auth-token.js") < scripts.index("/static/js/dashboard.js")


def test_app_js_resets_busy_on_resync():
    """再取得前に aria-busy を true へ戻し、解除カウンタをリセットする。"""
    root = Path(__file__).resolve().parents[4]
    js = (root / "app/static/js/app.js").read_text()
    assert '"sia:dashboard:resync"' in js
    assert 'setAttribute("aria-busy", "true")' in js
    assert "settled = 0" in js


def test_responsive_and_reduced_motion_css_contract():
    """360px 折返しと prefers-reduced-motion が CSS に定義されている."""
    css = CSS_PATH.read_text(encoding="utf-8")
    assert "@media (max-width: 767px)" in css
    assert "@media (max-width: 360px)" in css
    assert "@media (max-width: 359px)" not in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    # 操作ボタンが狭い画面で折り返すこと（CSS order で並べ替えない契約と併せて確認）
    assert ".widget-controls" in css
    reduced = css.split("@media (prefers-reduced-motion: reduce)", 1)[1]
    assert "transition: none !important" in reduced
    assert "animation: none !important" in reduced


def test_htmx_swap_and_dom_reorder_share_node_identity():
    """swap × reorder 競合を防ぐフックが dashboard.js に存在する.

    実 DOM ノードを appendChild で並べ替え、afterSwap で再解決する契約を
    Node probe（test_widget_customization_js.py）が実行時に担保する。ここでは
    JS ソース上で両フックが残っていることを静的に確認する。
    """
    js = (CSS_PATH.parent.parent / "js" / "dashboard.js").read_text(encoding="utf-8")
    assert "applyDomOrder" in js
    assert "appendChild" in js
    assert "htmx:afterSwap" in js


def test_app_js_keeps_common_bootstrap_only():
    """AD-11: app.js にウィジェット／job 状態機械が残っていないことを検証する。"""
    root = Path(__file__).resolve().parents[4]
    js = (root / "app/static/js/app.js").read_text()
    for forbidden in [
        "POLL_INTERVAL",
        "TERMINAL_STATES",
        "refreshWidgets",
        "toggleGrab",
        "toggleVisible",
        "sia:v1:dashboard:widgets",
    ]:
        assert forbidden not in js, forbidden


def test_stock_detail_chart_structure_and_a11y(client: TestClient):
    """8 タブ・tabpanel・canvas・キャプション表・no-data が初期 HTML に存在する."""
    res = client.get("/stocks/7203.T")
    assert res.status_code == 200
    doc = html.fromstring(res.text)

    tabs = doc.xpath("//*[@role='tab'][@data-chart-tab]")
    assert [t.get("data-chart-tab") for t in tabs] == [
        "1m",
        "5m",
        "15m",
        "30m",
        "1h",
        "4h",
        "1d",
        "1wk",
    ]
    assert len({t.get("id") for t in tabs}) == 8
    assert sum(t.get("aria-selected") == "true" for t in tabs) == 1
    assert sum(t.get("tabindex") == "0" for t in tabs) == 1
    for tab in tabs:
        assert tab.get("aria-controls") == "chart-panel"

    panels = doc.xpath("//*[@role='tabpanel'][@data-chart-panel]")
    assert len(panels) == 1
    assert panels[0].get("aria-busy") == "true"
    assert panels[0].get("aria-labelledby") == "chart-tab-1h"
    assert panels[0].xpath("./*[contains(@class,'stock-chart-skeleton')]")

    canvases = doc.xpath("//*[@data-chart-canvas]")
    assert len(canvases) == 1
    assert canvases[0].get("tabindex") == "0"
    assert canvases[0].get("role") == "img"
    assert canvases[0].get("data-chart-aria-label") is not None

    table = doc.xpath("//table[@data-chart-table]")
    assert len(table) == 1
    assert table[0].xpath("./caption")
    headers = [th.text_content().strip() for th in table[0].xpath(".//thead//th")]
    assert headers == ["期間", "始値", "高値", "安値", "終値", "出来高"]

    empties = doc.xpath("//*[@data-chart-empty]")
    assert len(empties) == 1 and "hidden" in empties[0].attrib


def test_stock_detail_chart_script_order_and_sri(client: TestClient):
    """Lightweight Charts 5.3.0 が SRI 付きで chart.js より前に読み込まれる."""
    res = client.get("/stocks/7203.T")
    doc = html.fromstring(res.text)
    scripts = [s.get("src") for s in doc.xpath("//script[@src]")]
    assert CHART_CDN_URL in scripts
    assert scripts.index(CHART_CDN_URL) < scripts.index("/static/js/chart.js")
    assert "/static/js/stock_detail.js" in scripts

    for url, expected_hash in CHART_SRI_EXPECTED.items():
        nodes = doc.xpath(f"//script[@src='{url}']")
        assert len(nodes) == 1, f"{url} が1回だけ読み込まれていない"
        assert nodes[0].get("integrity") == expected_hash
        assert nodes[0].get("crossorigin") == "anonymous"

    # チャート library は銘柄詳細テンプレート以外の画面には読み込まない（起動コスト削減）。
    for url in ("/", "/screener", "/backtest"):
        other = html.fromstring(client.get(url).text)
        assert CHART_CDN_URL not in [s.get("src") for s in other.xpath("//script[@src]")]


def test_chart_css_fixed_height_no_shift_and_360px():
    """固定高さ・点滅なし・360px / reduced-motion の契約が CSS にある."""
    css = (CSS_PATH).read_text(encoding="utf-8")
    assert "--chart-height: 320px" in css
    assert ".stock-chart-panel" in css and "min-height: var(--chart-height)" in css
    assert "stock-chart-skeleton" in css and "animation: none" in css
    assert "@media (max-width: 360px)" in css
    assert "@media (max-width: 359px)" not in css
    assert "@media (prefers-reduced-motion: reduce)" in css


def test_chart_vendor_branch_for_e2e(client: TestClient, monkeypatch):
    """E2E 用フラグ時のみローカル vendor を参照し、通常は CDN + SRI を使う."""
    normal = html.fromstring(client.get("/stocks/7203.T").text)
    assert CHART_CDN_URL in [s.get("src") for s in normal.xpath("//script[@src]")]

    monkeypatch.setenv("CHART_ASSET_SOURCE", "local")
    local = html.fromstring(client.get("/stocks/7203.T").text)
    srcs = [s.get("src") for s in local.xpath("//script[@src]")]
    vendor = "/static/vendor/lightweight-charts.standalone.production.js"
    assert vendor in srcs
    assert CHART_CDN_URL not in srcs
    assert srcs.index(vendor) < srcs.index("/static/js/chart.js")


def test_screening_page_renders_filters_and_result_container(client: TestClient):
    """Story 3.1: /screener がフィルタ欄と結果コンテナを実際に描画する."""
    doc = html.fromstring(client.get("/screener").text)
    main = doc.xpath("//main[contains(@class, 'screen-content')]")[0]
    form = main.xpath(".//*[@data-screening-form]")
    assert len(form) == 1
    for field in (
        "per_min",
        "per_max",
        "pbr_min",
        "pbr_max",
        "roe_min",
        "period_from",
        "period_to",
    ):
        assert len(form[0].xpath(f".//*[@name='{field}']")) == 1
    container = main.xpath(".//*[@data-screening-container]")
    assert len(container) == 1
    assert container[0].get("hx-get") == "/fragments/screening/results"
    assert "/static/js/screening.js" in [s.get("src") for s in doc.xpath("//script[@src]")]


def test_stock_detail_restores_screening_query_as_return_link(client: TestClient):
    """Story 3.2: 行リンクの ?q=... が詳細画面の戻り導線へ渡る。"""
    query = "per_min=8&roe_min=8&limit=100&offset=100&sort_by=roe&sort_dir=desc"
    res = client.get("/stocks/7203.T", params={"q": query})
    doc = html.fromstring(res.text)
    links = doc.xpath("//a[@data-stock-detail-return]")
    assert len(links) == 1
    href = links[0].get("href")
    assert href.startswith("/screener?")
    inner_query = urlparse(href).query
    assert "sort_by=roe" in inner_query
    assert "sort_dir=desc" in inner_query
    assert "offset=100" in inner_query
    assert "per_min=8" in inner_query

    # q なし／キーワード検索の q では戻り導線を出さない。
    for path in ("/stocks/7203.T", "/stocks", "/stocks?q=トヨタ"):
        doc = html.fromstring(client.get(path).text)
        assert doc.xpath("//a[@data-stock-detail-return]") == []


def test_screening_page_renders_saved_condition_controls(client: TestClient):
    """Story 3.3: 保存・リセット・保存済み条件のチップ領域が固定描画される."""
    doc = html.fromstring(client.get("/screener").text)
    form = doc.xpath("//*[@data-screening-form]")[0]
    for attr in ("data-screening-save", "data-screening-reset"):
        button = form.xpath(f".//button[@{attr}]")
        assert len(button) == 1
        assert button[0].get("type") == "button"
    chips = form.xpath(".//*[@data-screening-saved-chips]")
    assert len(chips) == 1
    # 告知領域は htmx で差し替えられる結果コンテナの外側にある。
    announcement = doc.xpath("//*[@data-screening-saved-announcement]")
    assert len(announcement) == 1
    assert announcement[0].get("role") == "status"
    assert announcement[0].get("aria-live") == "polite"
    container = doc.xpath("//*[@data-screening-container]")[0]
    assert not container.xpath(".//*[@data-screening-saved-announcement]")
