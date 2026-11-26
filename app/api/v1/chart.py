"""チャート用価格 API.

``GET /api/v1/chart/{symbol}/{timeframe}`` で Story 2.3 以降の画面が共有する
単一の OHLCV 契約を提供する。既存の ``/stock-price`` 契約は変更しない。
"""

from fastapi import APIRouter, Depends, Path, Query
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_stock_price_service
from app.exceptions.base import AppException
from app.exceptions.business import ServiceError
from app.schemas.chart import MAX_CHART_LIMIT, OHLCVResponse
from app.services.data_synchronization.market_data.stock_price.service import StockPriceService
from app.utils.database import get_db

router = APIRouter(tags=["chart"])


@router.get(
    "/chart/{symbol}/{timeframe}",
    response_model=OHLCVResponse,
    status_code=http_status.HTTP_200_OK,
)
async def get_chart_ohlcv(
    symbol: str = Path(..., description="Stock symbol (e.g., 7203.T)"),
    timeframe: str = Path(
        ...,
        description="Timeframe (1m, 5m, 15m, 30m, 1h, 1d, 1wk, 1mo)",
        pattern="^(1m|5m|15m|30m|1h|1d|1wk|1mo)$",
    ),
    limit: int = Query(MAX_CHART_LIMIT, ge=1, description="取得件数（上限100）"),
    offset: int = Query(0, ge=0, description="取得開始位置"),
    db: AsyncSession = Depends(get_db),
    service: StockPriceService = Depends(get_stock_price_service),
    current_user=Depends(get_current_active_user),
) -> OHLCVResponse:
    """OHLCV を JST 日付の昇順で返す.

    `limit` は上限100へ丸める。件数 envelope はページングの影響を受けない。

    Args:
        symbol (str): 銘柄コード
        timeframe (str): 時間軸
        limit (int): 取得件数
        offset (int): 取得開始位置
        db (AsyncSession): DB セッション
        service (StockPriceService): 株価サービス
        current_user: 認証済みユーザー（JWT 依存）

    Returns:
        OHLCVResponse: OHLCV ポイント一覧と件数情報
    """
    try:
        return await service.get_ohlcv_for_chart(
            db=db,
            symbol=symbol,
            timeframe=timeframe,
            limit=min(limit, MAX_CHART_LIMIT),
            offset=offset,
        )
    except AppException:
        # 已知アプリ例外（FieldValidationError 等）は握りつぶさず既存の
        # error envelope / status code をそのままクライアントへ返す
        raise
    except Exception as e:
        # 生の例外テキストは応答へ露出させない（情報漏えい防止）
        raise ServiceError(message="Failed to get chart data") from e
