"""ポートフォリオ評価額 API.

評価額の計算は `PortfolioValuationService` が単一オーナーであり、このルートは
Service 呼び出しとレスポンス組み立てだけを行う薄い層である。
"""

from fastapi import APIRouter, Depends

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_portfolio_valuation_service
from app.schemas.portfolio import PortfolioValuationResponse
from app.services.portfolio import PortfolioValuationService

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get(
    "/",
    response_model=PortfolioValuationResponse,
    include_in_schema=True,
)
@router.get(
    "",
    response_model=PortfolioValuationResponse,
    include_in_schema=False,
)
async def get_portfolio_valuation(
    current_user=Depends(get_current_active_user),
    service: PortfolioValuationService = Depends(get_portfolio_valuation_service),
) -> PortfolioValuationResponse:
    """認証済みアカウントのポートフォリオ評価額を返す.

    - 読取: `account_portfolios` / `latest_stocks_1d`（Repository 経由）
    """
    valuation = await service.calculate(current_user.id)
    return PortfolioValuationResponse(valuation=valuation, warning=service.last_warning)
