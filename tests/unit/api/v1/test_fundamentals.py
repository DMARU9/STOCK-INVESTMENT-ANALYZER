"""Story 2.4: ファンダメンタル JSON API の契約テスト.

`response_model`、欠損 (null) 保持、上限、順序を検証する。
`FinancialQueryService` は一切経由しない（None→0 は Story 2.4 違反）。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_fundamental_view_service
from app.api.v1 import fundamentals as fundamentals_module
from app.main import app
from app.schemas.fundamentals import FundamentalComparison, FundamentalPoint

GET_PATH = "/api/v1/fundamentals/7203.T"
COMPARE_PATH = "/api/v1/fundamentals/compare"


class FakeService:
    """`FundamentalViewService` の最小フェイク."""

    def __init__(self, response=None):
        """返す envelope 設定と呼び出し記録を初期化する."""
        self.response = response
        self.seen = None

    async def get_one(self, symbol):
        """単一銘柄取得を記録して envelope を返す."""
        self.seen = ("one", symbol)
        return self.response

    async def get_comparison(self, symbols, *, limit=100, offset=0):
        """比較取得を記録して envelope を返す."""
        self.seen = ("compare", symbols, limit, offset)
        return self.response


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント."""

    async def _fake_user():
        return SimpleNamespace(is_active=True, id=1)

    app.dependency_overrides[get_current_active_user] = _fake_user
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_fundamental_view_service, None)
    app.dependency_overrides.pop(get_current_active_user, None)


def test_router_registration_contract():
    """両ルートが response_model 付きで登録されていること."""
    paths = {r.path: r for r in fundamentals_module.router.routes}
    assert set(paths) == {"/fundamentals/{symbol}", "/fundamentals/compare"}
    for route in paths.values():
        assert route.response_model is FundamentalComparison


def test_missing_values_stay_null(auth_client: TestClient):
    """欠損は 0 ではなく null で返ること."""
    service = FakeService(
        FundamentalComparison(
            items=[FundamentalPoint(symbol="7203.T", eps=None, roe=None)], total=1
        )
    )
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.get(GET_PATH)
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["eps"] is None
    assert item["roe"] is None
    assert item["net_income"] is None
    assert set(item) >= {
        "symbol",
        "eps",
        "bps",
        "net_sales",
        "operating_income",
        "net_income",
        "roe",
        "equity_ratio",
        "period_end_date",
    }


def test_compare_envelope_contract(auth_client: TestClient):
    """比較 API が limit/offset を Service へ渡し envelope を返すこと."""
    service = FakeService(
        FundamentalComparison(
            items=[FundamentalPoint(symbol="7203.T"), FundamentalPoint(symbol="6758.T")],
            total=2,
            limit=100,
            offset=0,
        )
    )
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.post(COMPARE_PATH, json={"symbols": ["7203.T", "6758.T"]})
    assert response.status_code == 200
    body = response.json()
    assert [item["symbol"] for item in body["items"]] == ["7203.T", "6758.T"]
    assert body["total"] == 2
    assert body["next_cursor"] is None
    assert service.seen == ("compare", ["7203.T", "6758.T"], 100, 0)


def test_compare_rejects_too_many_symbols(auth_client: TestClient):
    """上限100件を超えるリクエストは共有エラー契約（400）になること."""
    service = FakeService(FundamentalComparison())
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.post(COMPARE_PATH, json={"symbols": [f"{i:04d}.T" for i in range(101)]})
    assert response.status_code == 400


def test_service_error_is_not_swallowed(auth_client: TestClient):
    """予期しない Service 失敗は共有 500 envelope へ変換されること."""

    class ExplodingService(FakeService):
        async def get_one(self, symbol):
            raise RuntimeError("boom")

    app.dependency_overrides[get_fundamental_view_service] = lambda: ExplodingService()
    response = auth_client.get(GET_PATH)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "SERVICE_ERROR"
