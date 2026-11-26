"""``GET /api/v1/chart/{symbol}/{timeframe}`` の契約テスト.

既存の ``test_latest_stocks.py`` / ``test_stock_master.py`` に倣い、
``response_model`` ・HTTP envelope・上限・昇順を検証する。
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_stock_price_service
from app.api.v1 import chart as chart_module
from app.main import app
from app.schemas.chart import OHLCVResponse

CHART_PATH = "/api/v1/chart/7203.T/1d"


class FakeService:
    """``get_ohlcv_for_chart`` を模倣する最小のフェイク."""

    def __init__(self, response=None, *, record_limit=None):
        """Initialize with a stub response and optional captured limit."""
        self.response = response
        self.record_limit = record_limit
        self.called_with = None

    async def get_ohlcv_for_chart(self, **kwargs):
        """Return the stub response, recording the received keyword arguments."""
        self.called_with = kwargs
        return self.response


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント（v1 JSON API の認証依存を上書き）."""

    async def _fake_user():
        return SimpleNamespace(is_active=True, id=1)

    app.dependency_overrides[get_current_active_user] = _fake_user
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)


@pytest.fixture(autouse=True)
def _clear_service_override():
    yield
    app.dependency_overrides.pop(get_stock_price_service, None)


def test_router_registration_contract():
    """chart ルートが response_model 付きで登録されていること."""
    routes = [
        r
        for r in chart_module.router.routes
        if getattr(r, "path", None) == "/chart/{symbol}/{timeframe}"
    ]
    assert len(routes) == 1
    route = routes[0]
    assert "GET" in route.methods
    assert route.response_model is OHLCVResponse

    # アプリ全体に /api/v1 付きで登録されていること
    assert "/api/v1/chart/{symbol}/{timeframe}" in {r.path for r in app.routes}


def test_get_chart_ohlcv_envelope(auth_client: TestClient):
    """JST 日付・昇順・重複なしの envelope が JSON 契約どおり返ること."""
    response = OHLCVResponse(
        items=[
            {
                "time": "2024-01-01T23:30:00Z",
                "open": 100,
                "high": 110,
                "low": 95,
                "close": 101,
                "volume": 1000,
            },
            {"time": "2024-01-03", "open": 101, "high": 111, "low": 96, "close": 102},
        ],
        total=2,
        limit=100,
        offset=0,
    )
    service = FakeService(response=response)
    app.dependency_overrides[get_stock_price_service] = lambda: service

    res = auth_client.get(CHART_PATH)

    assert res.status_code == 200
    assert res.json() == {
        "items": [
            {
                "time": "2024-01-02",
                "open": 100.0,
                "high": 110.0,
                "low": 95.0,
                "close": 101.0,
                "volume": 1000,
            },
            {
                "time": "2024-01-03",
                "open": 101.0,
                "high": 111.0,
                "low": 96.0,
                "close": 102.0,
                "volume": None,
            },
        ],
        "total": 2,
        "limit": 100,
        "offset": 0,
        "next_cursor": None,
    }


def test_limit_is_capped_at_100(auth_client: TestClient):
    """limit=10000 でもサービスには上限100が渡り envelope も100を超えないこと."""
    service = FakeService(response=OHLCVResponse(total=200))
    app.dependency_overrides[get_stock_price_service] = lambda: service

    res = auth_client.get(CHART_PATH, params={"limit": 10000, "offset": 5})

    assert res.status_code == 200
    assert service.called_with["limit"] == 100
    assert service.called_with["offset"] == 5
    assert res.json()["limit"] == 100
    assert len(res.json()["items"]) <= 100


def test_invalid_timeframe_returns_400(auth_client: TestClient):
    """許可されない timeframe はルートの pattern で 400 になること."""
    res = auth_client.get("/api/v1/chart/7203.T/2m")
    assert res.status_code == 400


def test_unauthenticated_returns_401(client: TestClient):
    """認証なしでは 401 になること."""
    res = client.get(CHART_PATH)
    assert res.status_code == 401


class RaisingService:
    """``get_ohlcv_for_chart`` が指定例外を投げるフェイク."""

    def __init__(self, exc):
        """Initialize with the exception to raise."""
        self.exc = exc

    async def get_ohlcv_for_chart(self, **kwargs):
        """常に設定された例外を投げる."""
        raise self.exc


def test_service_raised_field_validation_error_returns_400(auth_client: TestClient):
    """サービス内の FieldValidationError が 500 に化けず 400 envelope になること."""
    from app.exceptions.validation import FieldValidationError

    service = RaisingService(FieldValidationError(message="Invalid timeframe: 2m"))
    app.dependency_overrides[get_stock_price_service] = lambda: service

    res = auth_client.get(CHART_PATH)

    assert res.status_code == 400
    body = res.json()
    assert body["error"]["code"] == "FIELD_VALIDATION_ERROR"
    assert body["error"]["message"] == "Invalid timeframe: 2m"
    assert "meta" in body
    assert "request_id" in body["meta"]


def _real_service_with_rows(monkeypatch, rows, timeframe):
    """実 StockPriceService をリポジトリだけ差し替えて生成する."""
    import app.services.data_synchronization.market_data.stock_price.service as svc_mod
    from app.services.data_synchronization.market_data.stock_price.service import StockPriceService

    class FakeRepo:
        def __init__(self, session=None):
            self._session = session

        async def count_by_symbol_for_chart(self, symbol):
            return len(rows)

        async def get_by_symbol_asc(self, *, symbol, limit, offset):
            return rows

    monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, timeframe, FakeRepo)
    return StockPriceService(
        fetcher=SimpleNamespace(),
        saver=SimpleNamespace(),
        converter=SimpleNamespace(),
        validator=SimpleNamespace(),
    )


def _row(timestamp):
    return SimpleNamespace(
        timestamp=timestamp,
        open=10,
        high=11,
        low=9,
        close=10.5,
        adj_close=None,
        volume=100,
    )


@pytest.mark.parametrize(
    ("timeframe", "timestamps", "expected_times"),
    [
        (
            "1d",
            [
                datetime(2024, 1, 3, 9, 0),
                datetime(2024, 1, 1, 23, 30, tzinfo=timezone.utc),
            ],
            ["2024-01-02", "2024-01-03"],
        ),
        (
            "1m",
            [
                datetime(2024, 1, 1, 9, 0),
                datetime(2024, 1, 1, 9, 30, 12),
            ],
            ["2024-01-01T09:00", "2024-01-01T09:30"],
        ),
    ],
)
def test_http_body_has_real_jst_conversion(
    auth_client: TestClient, monkeypatch, timeframe, timestamps, expected_times
):
    """実サービス経由の JST 変換結果が HTTP JSON body に現れること."""
    service = _real_service_with_rows(monkeypatch, [_row(t) for t in timestamps], timeframe)
    app.dependency_overrides[get_stock_price_service] = lambda: service

    res = auth_client.get(f"/api/v1/chart/7203.T/{timeframe}")

    assert res.status_code == 200
    times = [item["time"] for item in res.json()["items"]]
    assert times == expected_times
