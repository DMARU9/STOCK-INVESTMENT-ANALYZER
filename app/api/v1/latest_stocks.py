"""Views: 最新株価取得API. latest_stocks ビューの取得を提供します.

旧 `POST /refresh-latest-stocks` は削除しました。ビューは `latest_stocks_1d`
（通常ビュー）のため更新操作は不要で、GET の JSON 契約は変更しません。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies.services import get_latest_stocks_service
from app.exceptions.business import ServiceError
from app.schemas.views import LatestStockResponse
from app.services.data_synchronization.views.latest_stocks.service import LatestStocksService

router = APIRouter(tags=["views"])  # OpenAPI tag: views


@router.get(
    "/latest-stocks/{symbol}",
    response_model=LatestStockResponse,
    summary="Get latest stock data by symbol",
)
async def get_latest_stock(
    symbol: str,
    service: LatestStocksService = Depends(get_latest_stocks_service),
):
    """Get the latest stock data for a specific symbol.

    Args:
        symbol: 銘柄コード（例: 7203.T）

    Returns:
        最新の株価情報

    Raises:
        404: 銘柄が見つからない場合
        500: サーバーエラー

    **関連テーブル:**
    - 読取 (ビュー): `latest_stocks_1d` (内部で `stocks_1d`, `stock_master` を利用)
    """
    try:
        result = await service.get_latest_stock(symbol)
        return result
    except ServiceError as exc:
        if "not found" in str(exc).lower():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc


__all__ = ["router"]
