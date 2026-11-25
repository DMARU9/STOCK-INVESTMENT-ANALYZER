"""PortfolioRepository.list_by_account() の単体テスト."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.account import PortfolioRepository, PortfolioPosition


@pytest.fixture
def mock_session():
    """モックの非同期 DB セッションを返す."""
    return AsyncMock(spec=AsyncSession)


def make_latest_repo(prices: dict[str, object]):
    """価格マップから LatestStocksRepository のスタブを組み立てる."""
    latest_repo = MagicMock()

    async def get_latest_stock_by_symbol(symbol):
        close = prices.get(symbol, ...)
        if close is ...:
            return None
        return {"symbol": symbol, "close": close}

    latest_repo.get_latest_stock_by_symbol = AsyncMock(side_effect=get_latest_stock_by_symbol)
    return latest_repo


class TestListByAccount:
    """list_by_account の挙動を検証する."""

    @pytest.mark.asyncio
    async def test_filters_by_account_id_with_no_commit(self, mock_session):
        """account_id で select しcommit しないことを検証する."""
        latest_repo = make_latest_repo({"7203.T": Decimal("1000")})
        repo = PortfolioRepository(session=mock_session, latest_stocks_repo=latest_repo)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [
            SimpleNamespace(symbol="7203.T", quantity=10)
        ]
        mock_session.execute = AsyncMock(return_value=mock_result)

        positions = await repo.list_by_account(42)

        # DTO に変換されている
        assert len(positions) == 1
        assert isinstance(positions[0], PortfolioPosition)
        assert positions[0].symbol == "7203.T"
        assert positions[0].quantity == 10
        assert positions[0].price == Decimal("1000")

        # select が発行され、account_id で絞り込まれている
        stmt = mock_session.execute.call_args.args[0]
        compiled = str(stmt)
        assert "SELECT" in compiled.upper()
        assert "account_id" in compiled
        assert "WHERE" in compiled.upper()
        assert 42 in list(stmt.compile().params.values())

        # commit は呼ばれない
        mock_session.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_null_close_becomes_none_not_invalid_operation(self, mock_session):
        """close=None が InvalidOperation にならず price=None になることを検証する."""
        latest_repo = make_latest_repo({"7203.T": None})
        repo = PortfolioRepository(session=mock_session, latest_stocks_repo=latest_repo)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [
            SimpleNamespace(symbol="7203.T", quantity=10)
        ]
        mock_session.execute = AsyncMock(return_value=mock_result)

        positions = await repo.list_by_account(1)

        assert positions == [PortfolioPosition(symbol="7203.T", quantity=10, price=None)]

    @pytest.mark.asyncio
    async def test_zero_quantity_row_skips_price_lookup(self, mock_session):
        """quantity=0 の行では価格取得を行わないことを検証する."""
        latest_repo = make_latest_repo({"ZERO": Decimal("1000")})
        repo = PortfolioRepository(session=mock_session, latest_stocks_repo=latest_repo)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [
            SimpleNamespace(symbol="ZERO", quantity=0)
        ]
        mock_session.execute = AsyncMock(return_value=mock_result)

        assert await repo.list_by_account(1) == []
        latest_repo.get_latest_stock_by_symbol.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_positions_returns_empty_list(self, mock_session):
        """該当レコードなしのとき空リストを返すことを検証する."""
        repo = PortfolioRepository(session=mock_session, latest_stocks_repo=make_latest_repo({}))
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute = AsyncMock(return_value=mock_result)

        assert await repo.list_by_account(999) == []
        mock_session.commit.assert_not_called()
