"""Unit tests for stock master API v1 endpoints."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_stock_master_service
from app.api.v1 import stock_master as stock_master_module
from app.exceptions.business import ServiceError
from app.exceptions.database import RecordNotFoundError
from app.main import app
from app.schemas.stock_master import StockSearchCandidate, StockSearchResponse

SEARCH_PATH = "/api/v1/stock-master/symbols/search"


class FakeService:
    """A fake service implementing the minimal methods used by the tests."""

    def __init__(
        self,
        *,
        fetch_and_store_result=0,
        symbols=None,
        market_symbols=None,
        reset_result=0,
        raise_on=None
    ):
        """Initialize FakeService with configurable behaviors for tests."""
        self._fetch_and_store_result = fetch_and_store_result
        self._symbols = symbols or ["7203", "6758"]
        self._market_symbols = market_symbols
        self._reset_result = reset_result
        self._raise_on = raise_on or set()

    async def fetch_and_store(self, batch_size: int = 500):
        """Simulate fetching and storing; may raise if configured."""
        if "fetch_and_store" in self._raise_on:
            raise RuntimeError("fetch failed")
        return {
            "stock_master": {"updated_count": self._fetch_and_store_result},
            "nikkei225": {"success": True, "count": 0, "error": None},
        }

    async def fetch_and_save(self, *args, **kwargs):
        """Alias for `fetch_and_store` to maintain compatibility."""
        return await self.fetch_and_store(*args, **kwargs)

    async def refresh_stock_master(self, batch_size: int = 500):
        """Simulate refresh operation; may raise if configured."""
        if "refresh_stock_master" in self._raise_on or "fetch_and_store" in self._raise_on:
            raise RuntimeError("refresh failed")
        return self._fetch_and_store_result

    async def get_all_active_symbols(self):
        """Return configured list of active symbols or raise if configured."""
        if "get_all_active_symbols" in self._raise_on:
            raise RuntimeError("symbols fail")
        return self._symbols

    async def get_symbols_by_market(self, market: str):
        """Return symbols for a market or raise if configured."""
        if "get_symbols_by_market" in self._raise_on:
            raise RuntimeError("market fail")
        if self._market_symbols is not None:
            return self._market_symbols
        return [s for s in self._symbols if s]

    async def reset_stock_master(self):
        """Simulate reset operation; may raise if configured."""
        if "reset_stock_master" in self._raise_on:
            raise RuntimeError("reset fail")
        return self._reset_result

    async def search_symbols(self, query, *, limit=100, offset=0):
        """Return a search envelope or raise if configured."""
        if "search_symbols" in self._raise_on:
            raise RuntimeError("search fail")
        return StockSearchResponse(
            items=[StockSearchCandidate(code="7203", name="トヨタ自動車")],
            total=1,
            limit=limit,
            offset=offset,
        )


@pytest.mark.asyncio
async def test_refresh_stock_master_success():
    """Verify fetch_stock_master returns updated count on success."""
    service = FakeService(fetch_and_store_result=5)
    resp = await stock_master_module.fetch_stock_master(service=service)
    assert resp.updated_count == 5
    assert "Stock master fetch completed" in resp.message


@pytest.mark.asyncio
async def test_refresh_stock_master_failure_raises_500():
    """Verify fetch_stock_master raises ServiceError on failure."""
    service = FakeService(raise_on={"fetch_and_store"})
    with pytest.raises(ServiceError) as exc:
        await stock_master_module.fetch_stock_master(service=service)
    assert exc.value.status_code == 500
    assert "Failed to fetch stock master" in exc.value.message


@pytest.mark.asyncio
async def test_get_all_active_symbols_success():
    """Verify get_all_active_symbols returns expected symbols."""
    service = FakeService(symbols=["1001", "2002"])
    resp = await stock_master_module.get_all_active_symbols(service=service)
    assert resp.count == 2
    assert resp.symbols == ["1001", "2002"]


@pytest.mark.asyncio
async def test_get_all_active_symbols_failure_raises_500():
    """Verify get_all_active_symbols raises ServiceError on failure."""
    service = FakeService(raise_on={"get_all_active_symbols"})
    with pytest.raises(ServiceError) as exc:
        await stock_master_module.get_all_active_symbols(service=service)
    assert exc.value.status_code == 500
    assert "Failed to retrieve stock symbols" in exc.value.message


@pytest.mark.asyncio
async def test_get_symbols_by_market_not_found_returns_404():
    """Verify 404 is raised when no symbols found for a market."""
    service = FakeService(market_symbols=[])
    with pytest.raises(RecordNotFoundError) as exc:
        await stock_master_module.get_symbols_by_market("Prime", service=service)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_symbols_by_market_failure_raises_500():
    """Verify get_symbols_by_market raises ServiceError on internal failure."""
    service = FakeService(raise_on={"get_symbols_by_market"})
    with pytest.raises(ServiceError) as exc:
        await stock_master_module.get_symbols_by_market("Prime", service=service)
    assert exc.value.status_code == 500
    assert "Failed to retrieve stock symbols" in exc.value.message


@pytest.mark.asyncio
async def test_reset_stock_master_success():
    """Verify reset_stock_master returns deleted count on success."""
    service = FakeService(reset_result=10)
    resp = await stock_master_module.reset_stock_master(service=service)
    assert resp.deleted_count == 10
    assert "Stock master reset completed" in resp.message


@pytest.mark.asyncio
async def test_search_symbols_happy_query():
    """Verify search_symbols returns the fixed envelope via the endpoint."""
    resp = await stock_master_module.search_stock_symbols(
        q="7203", limit=100, offset=0, service=FakeService()
    )
    assert resp.model_dump() == {
        "items": [{"code": "7203", "name": "トヨタ自動車"}],
        "total": 1,
        "limit": 100,
        "offset": 0,
        "next_cursor": None,
    }


@pytest.mark.asyncio
async def test_search_symbols_over_limit_is_capped():
    """Verify limit=1000 is clamped to 100 before reaching the service."""

    class CapturingService(FakeService):
        async def search_symbols(self, query, *, limit=100, offset=0):
            self.seen_limit = limit
            return await super().search_symbols(query, limit=limit, offset=offset)

    service = CapturingService()
    resp = await stock_master_module.search_stock_symbols(
        q="7203", limit=1000, offset=5, service=service
    )
    assert service.seen_limit == 100
    assert resp.limit == 100 and resp.offset == 5


@pytest.mark.asyncio
async def test_search_symbols_failure_raises_service_error():
    """Verify a service exception is translated into the existing JSON envelope."""
    service = FakeService(raise_on={"search_symbols"})
    with pytest.raises(ServiceError) as exc:
        await stock_master_module.search_stock_symbols(q="7203", service=service)
    assert exc.value.status_code == 500
    assert "Failed to search stock symbols" in exc.value.message


@pytest.mark.asyncio
async def test_reset_stock_master_failure_raises_500():
    """Verify reset_stock_master raises ServiceError on failure."""
    service = FakeService(raise_on={"reset_stock_master"})
    with pytest.raises(ServiceError) as exc:
        await stock_master_module.reset_stock_master(service=service)
    assert exc.value.status_code == 500
    assert "Failed to reset stock master" in exc.value.message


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
    app.dependency_overrides.pop(get_stock_master_service, None)


def test_search_route_contract_envelope(auth_client: TestClient):
    """ルート registered・200・envelope の正確なフィールドを検証する."""
    service = FakeService()
    app.dependency_overrides[get_stock_master_service] = lambda: service

    response = auth_client.get(SEARCH_PATH, params={"q": "7203", "limit": 5, "offset": 2})

    assert response.status_code == 200
    assert response.json() == {
        "items": [{"code": "7203", "name": "トヨタ自動車"}],
        "total": 1,
        "limit": 5,
        "offset": 2,
        "next_cursor": None,
    }
    # ルートが実際に登録されている（ハンドラ直接呼び出しでは検証できない）。
    assert SEARCH_PATH in {route.path for route in app.routes}


def test_search_route_rejects_overlong_query(auth_client: TestClient):
    """q の max_length=100 が route レベルで効くことを検証する."""
    response = auth_client.get(SEARCH_PATH, params={"q": "x" * 101})
    # Validation error は共有ハンドラが 400 に正規化する。
    assert response.status_code == 400


def test_search_route_rejects_unauthenticated(client: TestClient):
    """認証なしでは 401 になることを検証する（JSON API の認証必須契約）."""
    response = client.get(SEARCH_PATH, params={"q": "7203"})
    assert response.status_code == 401
