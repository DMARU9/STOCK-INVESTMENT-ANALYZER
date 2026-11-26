"""ファンダメンタル表示／比較用 JSON API.

``GET /api/v1/fundamentals/{symbol}`` と ``POST /api/v1/fundamentals/compare`` を
提供する。欠損値は `None`（JSON `null`）として保持し、
`FinancialQueryService` の None→0 変換を経由しない（Story 2.4）。
"""

from fastapi import APIRouter, Depends, Path, Query
from fastapi import status as http_status

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_fundamental_view_service
from app.exceptions.base import AppException
from app.exceptions.business import ServiceError
from app.schemas.fundamentals import (
    MAX_FUNDAMENTALS_LIMIT,
    CompareRequest,
    FundamentalComparison,
)
from app.services.query.fundamental_view_service import FundamentalViewService

router = APIRouter(tags=["fundamentals"])


@router.get(
    "/fundamentals/{symbol}",
    response_model=FundamentalComparison,
    status_code=http_status.HTTP_200_OK,
)
async def get_fundamentals(
    symbol: str = Path(..., description="Stock symbol (e.g., 7203.T)"),
    service: FundamentalViewService = Depends(get_fundamental_view_service),
    current_user=Depends(get_current_active_user),
) -> FundamentalComparison:
    """単一銘柄の 7 指標を envelope で返す（欠損は null）."""
    try:
        return await service.get_one(symbol)
    except AppException:
        raise
    except Exception as exc:
        raise ServiceError(message="Failed to get fundamentals") from exc


@router.post(
    "/fundamentals/compare",
    response_model=FundamentalComparison,
    status_code=http_status.HTTP_200_OK,
)
async def compare_fundamentals(
    payload: CompareRequest,
    limit: int = Query(MAX_FUNDAMENTALS_LIMIT, ge=1, le=MAX_FUNDAMENTALS_LIMIT),
    offset: int = Query(0, ge=0),
    service: FundamentalViewService = Depends(get_fundamental_view_service),
    current_user=Depends(get_current_active_user),
) -> FundamentalComparison:
    """複数銘柄の指標を追加順で返す（欠損は null、上限100）."""
    try:
        return await service.get_comparison(
            payload.symbols,
            limit=min(limit, MAX_FUNDAMENTALS_LIMIT),
            offset=offset,
        )
    except AppException:
        raise
    except Exception as exc:
        raise ServiceError(message="Failed to compare fundamentals") from exc
