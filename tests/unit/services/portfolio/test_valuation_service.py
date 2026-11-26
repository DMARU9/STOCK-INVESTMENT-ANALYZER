"""PortfolioValuationService の単体テスト."""

from __future__ import annotations

import ast
import inspect
from decimal import Decimal
from pathlib import Path

import pytest

from app.repositories.account.portfolio_repository import PortfolioPosition
from app.schemas.portfolio import PortfolioValuation
from app.services.portfolio import PortfolioValuationService


class FakePortfolioRepo:
    """保有銘柄 DTO を返すスタブリポジトリ."""

    def __init__(self, positions):
        """保有ポジションを設定する."""
        self._positions = positions
        self.called_with = None

    async def list_by_account(self, account_id):
        """アカウント ID を記録してポジションを返す."""
        self.called_with = account_id
        return self._positions


def pos(symbol, quantity, price):
    """テスト用の PortfolioPosition を組み立てる."""
    return PortfolioPosition(symbol=symbol, quantity=quantity, price=price)


class TestCalculate:
    """calculate の計算ロジックを検証する."""

    @pytest.mark.asyncio
    async def test_round_half_up_boundary(self):
        """100.5 円 × 1 が 101 に切り上げられることを検証する."""
        repo = FakePortfolioRepo([pos("7203.T", 1, Decimal("100.5"))])
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        assert isinstance(result, PortfolioValuation)
        assert result.total_valuation == 101
        assert result.excluded_symbols == []
        assert result.excluded_count == 0
        assert result.computed_at is not None
        assert repo.called_with == 1

    @pytest.mark.asyncio
    async def test_multiple_positions_round_each_then_sum(self):
        """銘柄ごとに丸めてから合計することを検証する."""
        repo = FakePortfolioRepo(
            [
                pos("A", 1, Decimal("0.5")),
                pos("B", 2, Decimal("10.25")),
            ]
        )
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        # 0.5 -> 1, 10.25*2=20.5 -> 21, 合計 22
        assert result.total_valuation == 22

    @pytest.mark.asyncio
    async def test_price_unavailable_excluded_and_warning(self):
        """価格未取得の銘柄を除外し警告を返すことを検証する."""
        repo = FakePortfolioRepo(
            [
                pos("A", 2, Decimal("100")),
                pos("B", 1, None),
            ]
        )
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        assert result.total_valuation == 200
        assert result.excluded_symbols == ["B"]
        assert result.excluded_count == 1
        warning = service.last_warning
        assert warning is not None
        assert warning.code == "PRICE_UNAVAILABLE"
        assert warning.affected == ["B"]
        assert warning.message

    @pytest.mark.asyncio
    async def test_negative_quantity_ignored(self):
        """quantity<0 の行が合計を減らさないことを検証する."""
        repo = FakePortfolioRepo(
            [
                pos("NEG", -10, Decimal("1000")),
                pos("ONE", 1, Decimal("500")),
            ]
        )
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        assert result.total_valuation == 500
        assert result.excluded_symbols == []

    @pytest.mark.asyncio
    async def test_quantity_zero_ignored(self):
        """quantity=0 の行が合計にも除外リストにも入らないことを検証する."""
        repo = FakePortfolioRepo(
            [
                pos("ZERO", 0, None),
                pos("ONE", 1, Decimal("500")),
            ]
        )
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        assert result.total_valuation == 500
        assert result.excluded_symbols == []
        assert result.excluded_count == 0
        assert service.last_warning is None

    @pytest.mark.asyncio
    async def test_empty_positions(self):
        """保有 0 件が 0 円の空状態になることを検証する."""
        repo = FakePortfolioRepo([])
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.calculate(1)

        assert result.total_valuation == 0
        assert result.excluded_symbols == []
        assert result.excluded_count == 0
        assert service.last_warning is None


class TestNoDbDependency:
    """Service 層に DB / ORM 直接参照が無いことを検証する."""

    def test_no_db_imports_in_valuation_service(self):
        """valuation_service.py に AsyncSession / select / ORM import が無いことを検証する."""
        path = Path(inspect.getfile(PortfolioValuationService))
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        imported_names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                imported_names.append(module)
                for alias in node.names:
                    imported_names.append(f"{module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imported_names.append(alias.name)

        for name in imported_names:
            assert name != "sqlalchemy"
            assert not name.startswith("sqlalchemy.")
            assert name != "app.models"
            assert not name.startswith("app.models.")

        assert "AsyncSession" not in source
        assert "select(" not in source


class TestListPositions:
    """list_positions が Repository へ委譲することを検証する。"""

    @pytest.mark.asyncio
    async def test_delegates_to_repository_with_account_id(self):
        """DTO をそのまま返し、account_id を Repo へ渡す（SQL を触らない）."""
        positions = [pos("7203.T", 2, Decimal("2650.5"))]
        repo = FakePortfolioRepo(positions)
        service = PortfolioValuationService(portfolio_repo=repo)

        result = await service.list_positions(7)

        assert result is positions
        assert repo.called_with == 7
