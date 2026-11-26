"""Story 3.1: ScreeningResultRepository.run_page の SQL 条件適用テスト."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.exceptions.validation import FieldValidationError
from app.repositories.screening.screening_result_repository import ScreeningResultRepository
from app.schemas.screening import ScreeningCondition


class _FakeResult:
    """execute() が返す最小限の結果オブジェクト."""

    def __init__(self, rows=(), scalar=None):
        self._rows = rows
        self._scalar = scalar

    def scalar_one(self):
        return self._scalar

    def all(self):
        return self._rows


@pytest.fixture
def repo():
    """モック session を持つ Repository を返す。"""
    return ScreeningResultRepository(session=AsyncMock())


@pytest.mark.asyncio
async def test_run_page_applies_all_conditions_in_sql(repo):
    """全条件がコンパイル済み SQL に現れ、行と total を返す。"""
    repo.session.execute = AsyncMock(
        side_effect=[
            _FakeResult(scalar=7),
            _FakeResult(
                rows=[
                    SimpleNamespace(
                        _mapping={
                            "symbol": "7203",
                            "name": "トヨタ",
                            "period_end_date": "2025-03-31",
                            "price": 2800.5,
                            "eps": 250.0,
                            "bps": 1800.0,
                            "roe": 0.13,
                            "per": 11.2,
                            "pbr": 1.55,
                        }
                    )
                ]
            ),
        ]
    )
    condition = ScreeningCondition(
        per_min=10,
        per_max=20,
        pbr_min=1,
        pbr_max=2,
        roe_min=0.08,
        period_from="2024-01-01",
        period_to="2025-12-31",
    )
    rows, total = await repo.run_page(condition, limit=10, offset=0)
    assert total == 7
    assert rows[0]["symbol"] == "7203"

    count_sql = str(repo.session.execute.await_args_list[0].args[0])
    rows_sql = str(repo.session.execute.await_args_list[1].args[0])
    for sql in (count_sql, rows_sql):
        lowered = sql.lower()
        assert "stocks_1d" in lowered
        assert "edinet_profit_and_loss" in lowered
        assert "edinet_balance_sheet" in lowered
        assert "edinet_document" in lowered
        assert "stock_code_mapping" in lowered
        assert "roe" in lowered
        assert "nullif" in lowered
    assert "limit" in rows_sql.lower()
    assert "offset" in rows_sql.lower()


@pytest.mark.asyncio
async def test_run_page_no_condition_has_no_where_clause(repo):
    """条件なしでは WHERE が付かない（PER が NULL の行も残る）。"""
    repo.session.execute = AsyncMock(side_effect=[_FakeResult(scalar=0), _FakeResult(rows=[])])
    rows, total = await repo.run_page(ScreeningCondition(), limit=100, offset=0)
    assert rows == []
    assert total == 0
    count_sql = str(repo.session.execute.await_args_list[0].args[0]).lower()
    assert " where " not in count_sql


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,offset", [(0, 0), (101, 0), (10, -1)])
async def test_run_page_rejects_invalid_pagination(repo, limit, offset):
    """limit 上限 100 / offset 負数は拒否する。"""
    with pytest.raises(FieldValidationError):
        await repo.run_page(ScreeningCondition(), limit=limit, offset=offset)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sort_by,sort_dir,expected",
    [
        ("roe", "desc", "ORDER BY screening_page.roe DESC"),
        ("pbr", "asc", "ORDER BY screening_page.pbr ASC"),
        (
            "drop_table",
            "sideways",
            "ORDER BY screening_page.symbol ASC, screening_page.period_end_date DESC",
        ),
    ],
)
async def test_run_page_order_by_is_whitelisted(repo, sort_by, sort_dir, expected):
    """ORDER BY はホワイトリストのカラム／方向のみ（SQL 埋め込みなし）。"""
    repo.session.execute = AsyncMock(side_effect=[_FakeResult(scalar=0), _FakeResult(rows=[])])
    await repo.run_page(
        ScreeningCondition(), limit=10, offset=0, sort_by=sort_by, sort_dir=sort_dir
    )
    rows_sql = str(repo.session.execute.await_args_list[1].args[0])
    assert expected in rows_sql
    assert "screening_page.period_end_date DESC" in rows_sql
    assert "drop_table" not in rows_sql.lower()
