"""Pydantic スキーマの公開パッケージ.

このモジュールはプロジェクト内で利用可能な主要な Pydantic スキーマをまとめて
エクスポートします。
"""

from pydantic import BaseModel

from app.schemas.accounts import (  # noqa: F401
    AccountLoginRequest,
    AccountRegisterRequest,
    AccountResponse,
    AccountUpdateRequest,
    PasswordChangeRequest,
    TokenResponse,
)
from app.schemas.chart import (  # noqa: F401
    DAILY_TIMEFRAMES,
    INTRADAY_TIMEFRAMES,
    MAX_CHART_LIMIT,
    OHLCVPoint,
    OHLCVResponse,
)
from app.schemas.core.base import (
    BaseRequestSchema,
    BaseResponseSchema,
    BaseSchema,
    PaginationRequestSchema,
    PaginationResponseSchema,
)
from app.schemas.fundamentals import (  # noqa: F401
    MAX_FUNDAMENTALS_LIMIT,
    CompareRequest,
    FundamentalComparison,
    FundamentalPoint,
)

# backward-compat: expose module names that tests (and older imports) may reference
from app.schemas.market_data.edinet import (  # noqa: F401
    EdinetProfitAndLossBase,
    EdinetProfitAndLossCreate,
    EdinetProfitAndLossLatest,
    EdinetProfitAndLossRead,
    edinet_cash_flow_statement,
    edinet_profit_and_loss,
    edinet_stock_dividend,
)
from app.schemas.stock_data import (
    StockPrice1D,
    StockPrice1H,
    StockPrice1M,
    StockPrice1MO,
    StockPrice1WK,
    StockPrice5M,
    StockPrice15M,
    StockPriceBase,
    StockPriceBatch,
    StockPriceCreate,
    StockPriceResponse,
)


class HealthResponse(BaseModel):
    """ヘルスチェック用レスポンススキーマ.

    Attributes:
        status (str): サービスの稼働状態を表す文字列
    """

    status: str


__all__ = [
    "BaseSchema",
    "BaseRequestSchema",
    "BaseResponseSchema",
    "OHLCVPoint",
    "OHLCVResponse",
    "MAX_CHART_LIMIT",
    "DAILY_TIMEFRAMES",
    "INTRADAY_TIMEFRAMES",
    "PaginationRequestSchema",
    "PaginationResponseSchema",
    "HealthResponse",
    "StockPriceBase",
    "StockPriceCreate",
    "StockPriceResponse",
    "StockPriceBatch",
    "StockPrice1M",
    "StockPrice5M",
    "StockPrice15M",
    "StockPrice1H",
    "StockPrice1D",
    "StockPrice1WK",
    "StockPrice1MO",
]

# accounts schemas
__all__.extend(
    [
        "AccountRegisterRequest",
        "AccountLoginRequest",
        "AccountUpdateRequest",
        "PasswordChangeRequest",
        "AccountResponse",
        "TokenResponse",
    ]
)

# edinet schemas
__all__.extend(
    [
        "EdinetProfitAndLossBase",
        "EdinetProfitAndLossCreate",
        "EdinetProfitAndLossRead",
        "EdinetProfitAndLossLatest",
        "edinet_cash_flow_statement",
        "edinet_profit_and_loss",
        "edinet_stock_dividend",
    ]
)

# fundamentals schemas
__all__.extend(
    [
        "MAX_FUNDAMENTALS_LIMIT",
        "CompareRequest",
        "FundamentalComparison",
        "FundamentalPoint",
    ]
)
