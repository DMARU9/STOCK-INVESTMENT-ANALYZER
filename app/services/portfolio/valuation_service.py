"""ポートフォリオ評価額算出サービス.

Repository から受け取った軽量 DTO のみを使い、価格と数量から評価額を算出する。
DB / ORM / SQL への直接アクセスは行わない。評価額の単一オーナーとして
AD-10 の 4 フィールド `PortfolioValuation` を返す。
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.repositories.account.portfolio_repository import (
    PortfolioPosition,
    PortfolioRepository,
)
from app.schemas.portfolio import PortfolioValuation, ValuationWarning

_PRICE_UNAVAILABLE_CODE = "PRICE_UNAVAILABLE"
_PRICE_UNAVAILABLE_MESSAGE = "一部の銘柄の価格が取得できないため評価額から除外しました。"


class PortfolioValuationService:
    """保有銘柄の評価額を算出するサービス.

    `calculate()` は `PortfolioValuation` を返し、価格未取得があれば構造化警告を
    `last_warning` に保持する。API は警告を組み立てるだけで再計算しない。
    リクエストスコープの DI で生成されるため、`last_warning` はリクエスト間で共有されない。
    """

    def __init__(self, portfolio_repo: PortfolioRepository) -> None:
        """Repository を注入して初期化する.

        Args:
            portfolio_repo: 保有ポートフォリオリポジトリ（価格解決も担当）
        """
        self.portfolio_repo = portfolio_repo
        self.last_warning: ValuationWarning | None = None

    async def list_positions(self, account_id: int) -> list[PortfolioPosition]:
        """保有明細を Repository 経由で読み取る（再計算しない）.

        Args:
            account_id: アカウント ID

        Returns:
            list[PortfolioPosition]: 銘柄コード・数量・価格の DTO 一覧
        """
        return await self.portfolio_repo.list_by_account(account_id)

    async def calculate(self, account_id: int) -> PortfolioValuation:
        """評価額を計算して AD-10 の 4 フィールドスキーマで返す.

        Args:
            account_id: アカウント ID

        Returns:
            PortfolioValuation: 評価額合計・除外銘柄・除外件数・算出時刻
        """
        positions = await self.portfolio_repo.list_by_account(account_id)

        self.last_warning = None
        total = Decimal("0")
        excluded_symbols: list[str] = []

        for position in positions:
            # 数量 0 以下は保有なしとして扱い、合計にも除外にも入れない
            if position.quantity <= 0:
                continue

            # prices が None の銘柄は評価額から除外し、警告対象に集める
            if position.price is None:
                excluded_symbols.append(position.symbol)
                continue

            amount = (Decimal(str(position.price)) * Decimal(str(position.quantity))).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
            total += amount

        if excluded_symbols:
            self.last_warning = ValuationWarning(
                code=_PRICE_UNAVAILABLE_CODE,
                message=_PRICE_UNAVAILABLE_MESSAGE,
                affected=list(excluded_symbols),
            )

        return PortfolioValuation(
            total_valuation=int(total),
            excluded_symbols=excluded_symbols,
            excluded_count=len(excluded_symbols),
            computed_at=datetime.now(timezone.utc),
        )


__all__ = ["PortfolioValuationService"]
