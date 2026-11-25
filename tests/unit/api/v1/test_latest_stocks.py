"""Unit tests for latest_stocks endpoints.

POST /refresh-latest-stocks は削除済みのため、GET の JSON 契約のみを検証する。
"""

import pytest
from fastapi import HTTPException

import app.api.v1.latest_stocks as latest_stocks_module
from app.exceptions.business import ServiceError
from app.schemas.views import LatestStockResponse


class FakeService:
    """`get_latest_stock` を模倣する最小のフェイク."""

    def __init__(self, *, result=None, error_message: str | None = None):
        """Initialize with a stub result or a ServiceError message."""
        self.result = result
        self.error_message = error_message
        self.called_with = None

    async def get_latest_stock(self, symbol):
        """Return the stub result or raise the configured ServiceError."""
        if self.error_message is not None:
            raise ServiceError(message=self.error_message)
        self.called_with = symbol
        return self.result


def test_router_registration_contract():
    """GET /latest-stocks/{symbol} が response_model 付きで登録されていること."""
    routes = [
        r
        for r in latest_stocks_module.router.routes
        if getattr(r, "path", None) == "/latest-stocks/{symbol}"
    ]
    assert len(routes) == 1
    route = routes[0]
    assert "GET" in route.methods
    assert route.response_model is LatestStockResponse

    # 削除した POST ルートが残っていないこと
    refresh_routes = [
        r
        for r in latest_stocks_module.router.routes
        if getattr(r, "path", None) == "/refresh-latest-stocks"
    ]
    assert refresh_routes == []


@pytest.mark.asyncio
async def test_get_latest_stock_returns_service_result():
    """サービス結果がそのまま返ること（レスポンス shape 非破壊）."""
    result = object()
    service = FakeService(result=result)

    res = await latest_stocks_module.get_latest_stock(symbol="7203.T", service=service)

    assert res is result
    assert service.called_with == "7203.T"


@pytest.mark.asyncio
async def test_get_latest_stock_not_found_raises_404():
    """サービスが not found を返した場合に 404 へ変換されること."""
    service = FakeService(error_message="not found")

    with pytest.raises(HTTPException) as exc:
        await latest_stocks_module.get_latest_stock(symbol="0000.T", service=service)

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_latest_stock_generic_error_raises_500():
    """not found 以外の ServiceError は 500 へ変換されること."""
    service = FakeService(error_message="database unavailable")

    with pytest.raises(HTTPException) as exc:
        await latest_stocks_module.get_latest_stock(symbol="7203.T", service=service)

    assert exc.value.status_code == 500
