"""GET /api/v1/portfolio の API 契約テスト."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.repositories import get_portfolio_repository
from app.api.dependencies.services import get_portfolio_valuation_service
from app.main import app
from app.models.account import AccountPortfolios
from app.repositories.account.portfolio_repository import PortfolioPosition
from app.schemas.portfolio import PortfolioValuation, ValuationWarning
from app.services.portfolio import PortfolioValuationService


class StubService:
    """Service の振る舞いを差し替えるスタブ."""

    def __init__(self, valuation, warning=None):
        """返す評価額と警告を設定する."""
        self.valuation = valuation
        self.last_warning = warning
        self.called_with = None

    async def calculate(self, account_id):
        """アカウント ID を記録して評価額を返す."""
        self.called_with = account_id
        return self.valuation


def make_valuation(
    total_valuation=1200,
    excluded_symbols=None,
    excluded_count=0,
):
    """テスト用の PortfolioValuation を組み立てる."""
    return PortfolioValuation(
        total_valuation=total_valuation,
        excluded_symbols=excluded_symbols or [],
        excluded_count=excluded_count,
        computed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def override_auth(client):
    """認証依存を id=1 / is_active=True のフェイクで上書きする."""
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


@pytest.fixture
def auth_client(client):
    """認証済みの TestClient を返す."""
    yield from override_auth(client)


@pytest.mark.parametrize("path", ["/api/v1/portfolio", "/api/v1/portfolio/"])
def test_portfolio_returns_schema_shape(auth_client, path):
    """200 と PortfolioValuationResponse のキー形状を検証する（両方の URL で）."""
    service = StubService(make_valuation())
    app.dependency_overrides[get_portfolio_valuation_service] = lambda: service
    try:
        response = auth_client.get(path)
    finally:
        app.dependency_overrides.pop(get_portfolio_valuation_service, None)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"valuation", "warning"}
    assert set(body["valuation"]) == {
        "total_valuation",
        "excluded_symbols",
        "excluded_count",
        "computed_at",
    }
    assert body["valuation"]["total_valuation"] == 1200
    assert body["warning"] is None
    assert service.called_with == 1


def test_portfolio_warning_contract(auth_client):
    """警告が code/message/affected を含むことを検証する."""
    warning = ValuationWarning(
        code="PRICE_UNAVAILABLE",
        message="一部の銘柄の価格が取得できないため除外しました。",
        affected=["7203.T"],
    )
    service = StubService(make_valuation(excluded_symbols=["7203.T"], excluded_count=1), warning)
    app.dependency_overrides[get_portfolio_valuation_service] = lambda: service
    try:
        response = auth_client.get("/api/v1/portfolio/")
    finally:
        app.dependency_overrides.pop(get_portfolio_valuation_service, None)

    assert response.status_code == 200
    warning_body = response.json()["warning"]
    assert set(warning_body) == {"code", "message", "affected"}
    assert warning_body["code"] == "PRICE_UNAVAILABLE"
    assert warning_body["affected"] == ["7203.T"]


def test_portfolio_no_orm_leak(auth_client):
    """実際の ORM インスタンスが渡っても内部フィールドが漏れないことを検証する."""
    # 実際の ORM インスタンスにスキーマ必須フィールドを載せても、
    # response_model が 4 フィールドだけを抽出し _sa_instance_state は落とす。
    orm = AccountPortfolios(account_id=1, symbol="7203.T", quantity=1)
    orm.total_valuation = 101
    orm.excluded_symbols = []
    orm.excluded_count = 0
    orm.computed_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    service = StubService(orm)

    app.dependency_overrides[get_portfolio_valuation_service] = lambda: service
    try:
        response = auth_client.get("/api/v1/portfolio/")
    finally:
        app.dependency_overrides.pop(get_portfolio_valuation_service, None)

    assert response.status_code == 200
    assert "_sa_instance_state" not in response.text
    assert set(response.json()["valuation"]) == {
        "total_valuation",
        "excluded_symbols",
        "excluded_count",
        "computed_at",
    }


def test_portfolio_requires_auth(client):
    """認証なしでは 401 になることを検証する."""
    response = client.get("/api/v1/portfolio/")
    assert response.status_code == 401


def test_service_is_request_scoped():
    """DI factory が呼ぶたびに新しい Service インスタンスが生成されることを検証する."""
    from app.api.dependencies.services import get_portfolio_valuation_service

    repo = object()
    s1 = get_portfolio_valuation_service(portfolio_repo=repo)
    s2 = get_portfolio_valuation_service(portfolio_repo=repo)
    assert isinstance(s1, PortfolioValuationService)
    assert s1 is not s2


def test_real_service_wiring_through_api(auth_client):
    """API から実 Service までの DI 配線が 1 セッションで動くことを検証する."""
    positions = [PortfolioPosition(symbol="7203.T", quantity=2, price=Decimal("1000"))]

    class Repo:
        def __init__(self):
            self.session = None

        async def list_by_account(self, account_id):
            assert account_id == 1
            return positions

    repo = Repo()
    app.dependency_overrides[get_portfolio_repository] = lambda: repo
    try:
        response = auth_client.get("/api/v1/portfolio/")
    finally:
        app.dependency_overrides.pop(get_portfolio_repository, None)

    assert response.status_code == 200
    assert response.json()["valuation"]["total_valuation"] == 2000
