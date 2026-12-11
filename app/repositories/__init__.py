"""
Repository層パッケージ.

データアクセス層の実装を提供する。
Repository Patternを採用し、データベース操作の抽象化を行う。
"""

from app.repositories.account_repository import AccountRepository
from app.repositories.core.base import BaseRepository
from app.repositories.market_data.edinet.edinet_profit_and_loss_repository import (  # noqa: F401
    EdinetProfitAndLossRepository,
)
from app.repositories.market_data.stock_master import StockMasterRepository
from app.repositories.market_data.stock_price import (
    StockData1dRepository,
    StockData1hRepository,
    StockDataRepository,
)
from app.repositories.screening.screening_result_repository import ScreeningResultRepository

__all__ = [
    "BaseRepository",
    "StockMasterRepository",
    "AccountRepository",
    "StockDataRepository",
    "StockData1hRepository",
    "StockData1dRepository",
]
__all__.append("EdinetProfitAndLossRepository")
__all__.append("ScreeningResultRepository")
