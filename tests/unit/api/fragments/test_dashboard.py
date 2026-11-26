"""Story 1.4: ダッシュボード・フラグメントの契約テスト.

4フラグメントの HTML 契約、認証、保有0件、欠損価格の em dash、
部分失敗が他ウィジェットへ波及しないことを検証する。
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from lxml import html

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_portfolio_valuation_service
from app.main import app
from app.repositories.account.portfolio_repository import PortfolioPosition
from app.schemas.portfolio import PortfolioValuation, ValuationWarning
from app.services.portfolio import DashboardFreshnessStore

HX_HEADERS = {"HX-Request": "true"}
BASE = "/fragments/dashboard"


class StubValuationService:
    """Service の読み取り API を差し替えるスタブ."""

    def __init__(self, valuation, warning, positions):
        """返す値と SDK 呼び出し記録を初期化する."""
        self.valuation = valuation
        self.last_warning = warning
        self.positions = positions
        self.calculate_calls: list[int] = []
        self.list_calls: list[int] = []

    async def calculate(self, account_id):
        """評価額を返し、呼び出しを記録する."""
        self.calculate_calls.append(account_id)
        return self.valuation

    async def list_positions(self, account_id):
        """保有明細を返し、呼び出しを記録する."""
        self.list_calls.append(account_id)
        return self.positions


def make_valuation(total=1200, excluded=()):
    """テスト用の PortfolioValuation を組み立てる."""
    return PortfolioValuation(
        total_valuation=total,
        excluded_symbols=list(excluded),
        excluded_count=len(excluded),
        computed_at=datetime(2026, 1, 1, 9, 42, tzinfo=timezone.utc),
    )


@pytest.fixture
def freshness():
    """テスト専用の鮮度ストアを注入し、テスト後に片付ける."""
    from app.services.portfolio.dashboard_freshness import get_dashboard_freshness

    store = DashboardFreshnessStore()
    original = app.dependency_overrides.get(get_dashboard_freshness)
    app.dependency_overrides[get_dashboard_freshness] = lambda: store
    try:
        yield store
    finally:
        if original is None:
            app.dependency_overrides.pop(get_dashboard_freshness, None)
        else:
            app.dependency_overrides[get_dashboard_freshness] = original


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント. 既存契約と同じく override を必ず restore する."""
    original = app.dependency_overrides.get(get_current_active_user)

    def _fake_user():
        return SimpleNamespace(id=1, is_active=True, email="x@y.com")

    app.dependency_overrides[get_current_active_user] = _fake_user
    try:
        yield client
    finally:
        if original is None:
            app.dependency_overrides.pop(get_current_active_user, None)
        else:
            app.dependency_overrides[get_current_active_user] = original


@contextmanager
def _install_service(stub):
    original = app.dependency_overrides.get(get_portfolio_valuation_service)
    app.dependency_overrides[get_portfolio_valuation_service] = lambda: stub
    try:
        yield
    finally:
        if original is None:
            app.dependency_overrides.pop(get_portfolio_valuation_service, None)
        else:
            app.dependency_overrides[get_portfolio_valuation_service] = original


def test_valuation_fragment_returns_html_with_integer_yen(auth_client, freshness):
    """評価額フラグメントが整数円と算出時刻を 200 HTML で返す."""
    stub = StubValuationService(
        make_valuation(1234567),
        None,
        [PortfolioPosition(symbol="7203.T", quantity=1, price=Decimal("1234567"))],
    )
    with _install_service(stub):
        res = auth_client.get(f"{BASE}/valuation", headers=HX_HEADERS)

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    assert "1,234,567" in doc.text_content()
    assert doc.xpath("//*[contains(@class,'metric')]")[0].get("class")
    assert stub.calculate_calls == [1]
    assert freshness.last_success is not None
    assert freshness.last_failed is False


def test_holdings_fragment_renders_positions_via_service(auth_client, freshness):
    """保有明細フラグメントが Service の DTO を描画する（Repo 直呼びなし）."""
    positions = [
        PortfolioPosition(symbol="7203.T", quantity=100, price=Decimal("2650.5")),
        PortfolioPosition(symbol="6758.T", quantity=50, price=Decimal("3200")),
    ]
    stub = StubValuationService(make_valuation(), None, positions)
    with _install_service(stub):
        res = auth_client.get(f"{BASE}/holdings", headers=HX_HEADERS)

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    assert [r.text_content().strip()[:6] for r in doc.xpath("//tbody/tr/th")] == [
        "7203.T",
        "6758.T",
    ]
    assert stub.list_calls == [1]


def test_missing_price_shows_em_dash_with_structured_warning(auth_client, freshness):
    """価格未取得銘柄は `—` で表示し、200 と警告契約を保つ."""
    warning = ValuationWarning(
        code="PRICE_UNAVAILABLE",
        message="価格を取得できませんでした",
        affected=["7203.T"],
    )
    positions = [PortfolioPosition(symbol="7203.T", quantity=10, price=None)]
    stub = StubValuationService(make_valuation(excluded=["7203.T"]), warning, positions)
    with _install_service(stub):
        val_res = auth_client.get(f"{BASE}/valuation", headers=HX_HEADERS)
        hold_res = auth_client.get(f"{BASE}/holdings", headers=HX_HEADERS)

    assert val_res.status_code == 200
    assert hold_res.status_code == 200
    val_doc = html.fromstring(val_res.text)
    assert val_doc.xpath("//*[@role='status']")
    assert "7203.T" in val_doc.text_content()

    hold_doc = html.fromstring(hold_res.text)
    missing = hold_doc.xpath("//*[@data-missing='true']")
    assert missing and all(c.text_content().strip() == "—" for c in missing)


def test_empty_portfolio_shows_empty_state_without_zero_yen(auth_client, freshness):
    """保有0件は空状態文言を出し、`0円` で埋めない."""
    stub = StubValuationService(make_valuation(0), None, [])
    with _install_service(stub):
        val_res = auth_client.get(f"{BASE}/valuation", headers=HX_HEADERS)
        hold_res = auth_client.get(f"{BASE}/holdings", headers=HX_HEADERS)

    val_doc = html.fromstring(val_res.text)
    assert "銘柄を追加するとここに評価額が表示されます。" in val_doc.text_content()
    assert "0円" not in val_doc.text_content()
    hold_doc = html.fromstring(hold_res.text)
    assert "保有は0件です。" in hold_doc.text_content()


@pytest.mark.parametrize("part", ["indices", "news"])
def test_unavailable_fragments_use_shared_error_contract(auth_client, freshness, part):
    """指数／ニュースは共有エラー契約で失敗し、鮮度は失敗を記録する."""
    res = auth_client.get(f"{BASE}/{part}", headers=HX_HEADERS)

    assert res.status_code == 503
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    banner = doc.xpath("//*[@role='alert']")[0]
    assert banner.get("data-error-code") == "DASHBOARD_DATA_UNAVAILABLE"
    assert banner.get("data-request-id", "").startswith("req-")
    assert len(doc.xpath("//button[contains(@class,'error-fragment__retry')]")) == 1
    # v1 未接続シグナルは「失敗」ではなく「データなし」として扱い、鮮度を汚染しない。
    assert freshness.last_failed is False
    assert freshness.last_success is None


def test_indices_failure_does_not_break_valuation_fragment(auth_client, freshness):
    """部分失敗は評価額フラグメントの描画へ波及しない."""
    stub = StubValuationService(
        make_valuation(777),
        None,
        [PortfolioPosition(symbol="7203.T", quantity=1, price=Decimal("777"))],
    )

    failed = auth_client.get(f"{BASE}/indices", headers=HX_HEADERS)
    with _install_service(stub):
        ok = auth_client.get(f"{BASE}/valuation", headers=HX_HEADERS)

    assert failed.status_code == 503
    assert ok.status_code == 200
    assert "777" in html.fromstring(ok.text).text_content()
    assert freshness.last_failed is False
    assert freshness.last_success is not None


def test_unauthenticated_fragment_returns_401(client: TestClient, freshness):
    """JWT なしのフラグメント要求は既存ハンドラが 401 を返す."""
    res = client.get(f"{BASE}/valuation", headers=HX_HEADERS)

    assert res.status_code == 401
    assert res.headers["content-type"].startswith("text/html")
    assert html.fromstring(res.text).xpath("//*[@role='alert']")


def test_freshness_is_last_success_not_now(client: TestClient, freshness):
    """失敗中は最後の成功時刻を「最終成功」として表示する."""
    from app.api.pages import _freshness

    freshness.mark_success(datetime(2026, 1, 1, 9, 42, tzinfo=timezone.utc))
    freshness.mark_failure()
    value = _freshness(freshness)
    # UTC 09:42 は JST 18:42 として表示する。
    assert value == {"time": "18:42", "failed": True, "has_data": True}

    doc = html.fromstring(client.get("/").text)
    assert (
        doc.xpath("//*[contains(@class,'header-meta')]")[0]
        .text_content()
        .strip()
        .endswith("18:42 最終成功")
    )


def test_holdings_fragment_renders_fixed_decimal(auth_client, freshness):
    """実テンプレートが固定小数・num クラス・data-missing を描画する."""
    positions = [
        PortfolioPosition(symbol="7203.T", quantity=2, price=Decimal("2650.5")),
        PortfolioPosition(symbol="9984.T", quantity=1, price=None),
    ]
    stub = StubValuationService(make_valuation(6201), None, positions)
    with _install_service(stub):
        res = auth_client.get(f"{BASE}/holdings", headers=HX_HEADERS)

    doc = html.fromstring(res.text)
    numbers = doc.xpath("//td[contains(@class,'num')]")
    assert any("2,650.50" in cell.text_content() for cell in numbers)
    assert any(cell.get("data-missing") == "true" for cell in numbers)


def test_freshness_without_success_has_no_clock(client: TestClient, freshness):
    """成功時刻が無い場合は現在時刻を流用せず、鮮度を空にする."""
    from app.api.pages import _freshness

    freshness.mark_failure()
    assert _freshness(freshness) == {"time": None, "failed": True, "has_data": False}
    doc = html.fromstring(client.get("/").text)
    assert doc.xpath("//*[contains(@class,'header-meta')]")[0].text_content().strip() == ""


def test_browser_bootstrap_wires_auth_and_busy_release():
    """app.js がフラグメント認証と aria-busy 解除を配線している."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[4] / "app/static/js/app.js").read_text()
    assert "htmx:configRequest" in js
    assert "Authorization" in js
    assert "fragments\\/" in js
    assert "htmx:afterSettle" in js
    assert 'aria-busy", "false"' in js


# ---------------------------------------------------------------------------
# Story 1.5: 手動データ取得とクライアント側ジョブ状態
# ---------------------------------------------------------------------------

JOB_STATUS_BASE = "/fragments/dashboard/job-status"
TRIGGER_URL = "/fragments/dashboard/trigger"


class StubRefreshService:
    """DB-only refresh サービスのスタブ（外部 I/O は行わない）."""

    def __init__(self, error=None):
        """スタブの例外と呼び出し回数を初期化する."""
        self.error = error
        self.calls = 0

    async def run_refresh(self):
        """refresh を記録し、設定されていれば例外を送出する."""
        self.calls += 1
        if self.error is not None:
            raise self.error


@contextmanager
def _install_refresh_service(stub):
    from app.api.dependencies.services import get_latest_stocks_refresh_service

    original = app.dependency_overrides.get(get_latest_stocks_refresh_service)
    app.dependency_overrides[get_latest_stocks_refresh_service] = lambda: stub
    try:
        yield
    finally:
        if original is None:
            app.dependency_overrides.pop(get_latest_stocks_refresh_service, None)
        else:
            app.dependency_overrides[get_latest_stocks_refresh_service] = original


@pytest.mark.parametrize(
    "state,label",
    [
        ("not_started", "未開始"),
        ("running", "取得中…"),
        ("success", "取得完了 "),
        ("failed", "取得失敗"),
    ],
)
def test_job_status_renders_four_states(auth_client, state, label):
    """4状態すべてを HTML フラグメントとして描画する."""
    query = f"?state={state}" + ("&completed_at=15:42" if state == "success" else "")
    res = auth_client.get(f"{JOB_STATUS_BASE}{query}", headers=HX_HEADERS)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")

    doc = html.fromstring(res.text)
    frag = doc.xpath("//*[@data-job-state]")[0]
    assert frag.get("data-job-state") == state
    badge = doc.xpath("//*[@data-job-badge]")[0]
    assert badge.get("tabindex") == "-1"
    assert badge.get("aria-live") == "polite"
    assert badge.text_content().strip().startswith(label)


def test_job_status_unknown_state_falls_back(auth_client):
    """未知の状態は not_started に戻す."""
    res = auth_client.get(f"{JOB_STATUS_BASE}?state=weird", headers=HX_HEADERS)
    assert res.status_code == 200
    doc = html.fromstring(res.text)
    assert doc.xpath("//*[@data-job-state]")[0].get("data-job-state") == "not_started"


def test_trigger_success_returns_badge_and_calls_db_only_service(auth_client):
    """成功時は JST 完了時刻のバッジを返し、DB-only refresh を1回呼ぶ."""
    stub = StubRefreshService()
    with _install_refresh_service(stub):
        res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert stub.calls == 1

    doc = html.fromstring(res.text)
    assert doc.get("data-job-state") == "success"
    label = doc.xpath("//*[@data-job-badge]")[0].text_content().strip()
    assert label.startswith("取得完了 ")
    clock = label.split(" ", 1)[1]
    assert len(clock) == 5 and clock[2] == ":"


def test_trigger_failure_uses_shared_error_fragment(auth_client):
    """失敗時は共有エラー契約（role/code/request_id）と再試行1つを返す."""
    error = RuntimeError("boom")
    stub = StubRefreshService(error=error)
    with _install_refresh_service(stub):
        res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)

    assert res.status_code == 503
    doc = html.fromstring(res.text)
    alert = doc.xpath("//*[@role='alert']")[0]
    assert alert.get("data-error-code") == "DATA_REFRESH_FAILED"
    assert alert.get("data-request-id")
    assert alert.get("data-job-state") == "failed"
    assert doc.xpath("//*[contains(@class,'error-fragment__message')]")[0].text_content()
    retry = doc.xpath("//button[contains(@class,'error-fragment__retry')]")
    assert len(retry) == 1 and "再試行" in retry[0].text_content()
    assert retry[0].get("hx-post") == TRIGGER_URL


def test_trigger_failure_preserves_app_exception_code(auth_client):
    """AppException の code/message を共有エラー契約へ引き継ぐ."""
    from app.exceptions.business import ServiceError

    error = ServiceError(message="同期に失敗", error_code="SYNC_FAILED")
    stub = StubRefreshService(error=error)
    with _install_refresh_service(stub):
        res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)

    doc = html.fromstring(res.text)
    assert doc.xpath("//*[@role='alert']")[0].get("data-error-code") == "SYNC_FAILED"
    assert (
        "同期に失敗"
        in doc.xpath("//*[contains(@class,'error-fragment__message')]")[0].text_content()
    )


@pytest.mark.parametrize("method,url", [("post", TRIGGER_URL), ("get", JOB_STATUS_BASE)])
def test_job_routes_require_jwt(client, method, url):
    """JWT なしの trigger / job-status はルーター既定の 401 を返す."""
    res = getattr(client, method)(url, headers=HX_HEADERS)
    assert res.status_code == 401


def test_browser_bootstrap_polls_and_stops_on_terminal():
    """dashboard.js が 30秒ポーリング・停止・フォーカス復元を配線している (AD-11)."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[4] / "app/static/js/dashboard.js").read_text()
    assert "every 30s" in js
    assert "/fragments/dashboard/job-status?state=running" in js
    assert "TERMINAL_STATES" in js
    assert "htmx:afterSwap" in js
    assert "focus()" in js
    assert "disabled" in js or "disableTrigger" in js
    assert "refreshWidgets" in js


def test_trigger_markup_wires_indicator_and_no_double_submit(auth_client):
    """取得ボタンが hx-indicator と同じ位置の再試行を持つことを確認する."""
    res = auth_client.get(JOB_STATUS_BASE + "?state=not_started", headers=HX_HEADERS)
    doc = html.fromstring(res.text)
    button = doc.xpath("//button[@data-job-trigger]")[0]
    assert button.get("hx-post") == TRIGGER_URL
    assert button.get("hx-indicator") == "#job-indicator"
    assert "データ取得" in button.text_content()

    res = auth_client.get(JOB_STATUS_BASE + "?state=failed", headers=HX_HEADERS)
    doc = html.fromstring(res.text)
    retry = doc.xpath("//button[@data-job-trigger]")[0]
    assert retry.get("hx-post") == TRIGGER_URL
    assert "再試行" in retry.text_content()


def test_job_status_success_has_retrigger_button(auth_client):
    """成功状態でも再取得ボタンが同じ場所に残る。"""
    res = auth_client.get(JOB_STATUS_BASE + "?state=success&completed_at=15:42", headers=HX_HEADERS)
    doc = html.fromstring(res.text)
    trigger = doc.xpath("//button[@data-job-trigger]")
    assert len(trigger) == 1
    assert "再取得" in trigger[0].text_content()
    assert trigger[0].get("hx-post") == TRIGGER_URL
    assert doc.xpath("//*[@data-job-state]")[0].get("data-job-state") == "success"


def test_job_status_success_without_time_has_no_none(auth_client):
    """completed_at が無い success でも `None` を表示しない."""
    res = auth_client.get(JOB_STATUS_BASE + "?state=success", headers=HX_HEADERS)
    doc = html.fromstring(res.text)
    label = doc.xpath("//*[@data-job-badge]")[0].get("data-status-label")
    assert label == "取得完了"


def test_trigger_success_uses_jst_clock(auth_client):
    """完了時刻が Asia/Tokyo の現在時刻であることを検証する."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    before = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%H:%M")
    res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)
    after = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%H:%M")
    clock = html.fromstring(res.text).xpath("//*[@data-job-badge]")[0].get("data-status-label")
    assert clock in (f"取得完了 {before}", f"取得完了 {after}")


def test_trigger_completed_at_is_read_after_refresh(auth_client, monkeypatch):
    """完了時刻が refresh 完了後に取得される（開始時刻を流用しない）."""
    from datetime import datetime

    from app.api.dependencies.services import get_latest_stocks_refresh_service
    import sys

    fragments_router = sys.modules["app.api.fragments.router"]
    real_datetime = datetime

    class StepClock:
        """呼び出しごとに異なる HH:MM を返す時計。"""

        def __init__(self):
            self.calls = 0

        def now(self, tz):
            self.calls += 1
            # refresh 後に1度だけ呼ばれ、開始時刻(09:00)と異なる値を返す。
            return real_datetime(2026, 1, 1, 10, 30, tzinfo=tz)

    class RefreshWithClock:
        async def run_refresh(self):
            # router が refresh 前に時計を呼ばないことを検証する。
            assert clock.calls == 0

    clock = StepClock()
    monkeypatch.setattr(fragments_router, "datetime", SimpleNamespace(now=clock.now))
    app.dependency_overrides[get_latest_stocks_refresh_service] = lambda: RefreshWithClock()
    try:
        res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)
    finally:
        app.dependency_overrides.pop(get_latest_stocks_refresh_service, None)

    label = html.fromstring(res.text).xpath("//*[@data-job-badge]")[0].get("data-status-label")
    assert label.startswith("取得完了 ")
    assert label.split(" ", 1)[1] == "10:30"
    assert clock.calls == 1


def test_trigger_error_retry_swaps_and_guards_double_submit(auth_client):
    """失敗フラグメントの再試行が 5xx スワップと二重押下防止を持つ."""
    from app.api.dependencies.services import get_latest_stocks_refresh_service

    class Failing:
        async def run_refresh(self):
            raise RuntimeError("boom")

    app.dependency_overrides[get_latest_stocks_refresh_service] = lambda: Failing()
    try:
        res = auth_client.post(TRIGGER_URL, headers=HX_HEADERS)
    finally:
        app.dependency_overrides.pop(get_latest_stocks_refresh_service, None)

    doc = html.fromstring(res.text)
    # htmx は htmx:beforeSwap をスワップ対象要素へ dispatch する。
    target = doc.xpath("//*[@id='job-status-fragment']")[0]
    assert "shouldSwap = true" in (target.get("hx-on::before-swap") or "")
    retry = doc.xpath("//button[@data-job-trigger]")[0]
    assert retry.get("hx-post") == TRIGGER_URL
    assert retry.get("hx-indicator") == "#job-indicator"


def test_freshness_store_isolates_accounts():
    """あるアカウントの成否が別アカウントの鮮度を汚染しない。"""
    from app.services.portfolio import DashboardFreshnessStore

    store = DashboardFreshnessStore()
    store.mark_success(datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc), account_id=1)
    store.mark_failure(account_id=2)

    assert store.snapshot(1) == ("18:00", False)
    assert store.snapshot(2) == (None, True)
    assert store.snapshot(1) != store.snapshot(2)


def test_mark_unavailable_does_not_set_failure():
    """v1 未接続シグナルは失敗扱いにならず、最終成功も維持する。"""
    from app.services.portfolio import DashboardFreshnessStore

    store = DashboardFreshnessStore()
    store.mark_success(datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc), account_id=1)
    store.mark_unavailable(account_id=1)

    assert store.snapshot(1) == ("18:00", False)


def test_non_dashboard_pages_have_no_freshness_clock(client: TestClient):
    """/stocks 等は時刻を出さず、ダッシュボード由来の鮮度も流用しない。"""
    for path in ("/stocks", "/screener", "/backtest"):
        doc = html.fromstring(client.get(path).text)
        meta = doc.xpath("//*[contains(@class,'header-meta')]")
        assert meta and meta[0].text_content().strip() == "", path
