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
    assert freshness.last_failed is True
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
    assert value == {"time": "09:42", "failed": True, "has_data": True}

    doc = html.fromstring(client.get("/").text)
    assert (
        doc.xpath("//*[contains(@class,'header-meta')]")[0]
        .text_content()
        .strip()
        .endswith("09:42 最終成功")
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
