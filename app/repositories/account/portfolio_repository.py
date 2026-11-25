"""アカウント保有ポートフォリオリポジトリ.

`account_portfolios` テーブルから保有銘柄を読み取り、価格と合わせて
軽量 DTO (`PortfolioPosition`) に変換して返す。SQL / `AsyncSession` の
直接使用はこの層に閉じ込め、Service へ ORM インスタンスは渡さない。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import AccountPortfolios
from app.repositories.core.base import BaseRepository
from app.repositories.latest_stocks_repository import LatestStocksRepository


@dataclass(frozen=True)
class PortfolioPosition:
    """保有銘柄 1 行分の軽量 DTO.

    Attributes:
        symbol: 銘柄コード
        quantity: 保有株数
        price: 最新価格。価格未取得の場合は `None`。
    """

    symbol: str
    quantity: int
    price: Optional[Decimal]


class PortfolioRepository(BaseRepository[AccountPortfolios]):
    """アカウント保有ポートフォリオへのアクセスを提供するリポジトリ."""

    def __init__(
        self,
        session: AsyncSession,
        latest_stocks_repo: Optional[LatestStocksRepository] = None,
    ) -> None:
        """セッションと価格取得用リポジトリで初期化する.

        Args:
            session: 非同期 DB セッション
            latest_stocks_repo: 最新株価ビューへのアクセスリポジトリ。
                省略時は同じセッションで生成する。
        """
        super().__init__(session=session, model=AccountPortfolios)
        self._latest_stocks_repo = latest_stocks_repo or LatestStocksRepository(session=session)

    async def _resolve_price(self, symbol: str) -> Optional[Decimal]:
        """最新価格を解決する. `close` が NULL の場合は `None` を返す."""
        latest = await self._latest_stocks_repo.get_latest_stock_by_symbol(symbol)
        if latest is None:
            return None
        close = latest.get("close")
        if close is None:
            return None
        return Decimal(str(close))

    async def list_by_account(self, account_id: int) -> list[PortfolioPosition]:
        """指定アカウントの保有銘柄を DTO のリストとして返す.

        Args:
            account_id: アカウント ID

        Returns:
            list[PortfolioPosition]: 銘柄コード・数量・価格のみを持つ DTO 一覧
        """
        result = await self.session.execute(
            select(self.model).where(self.model.account_id == account_id)
        )
        rows = result.scalars().all()

        positions: list[PortfolioPosition] = []
        for row in rows:
            # 数量 0 の行は Service でもスキップされるため価格解決を無駄にしない
            if row.quantity == 0:
                continue
            price = await self._resolve_price(str(row.symbol))
            positions.append(
                PortfolioPosition(
                    symbol=str(row.symbol),
                    quantity=int(row.quantity),
                    price=price,
                )
            )
        return positions


__all__ = ["PortfolioPosition", "PortfolioRepository"]
