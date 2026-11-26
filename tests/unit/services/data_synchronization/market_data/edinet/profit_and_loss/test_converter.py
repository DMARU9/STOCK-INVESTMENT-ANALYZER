"""Unit tests for EdinetProfitAndLossConverter."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.schemas.market_data.edinet import EdinetProfitAndLossCreate
from app.services.data_synchronization.market_data.edinet.profit_and_loss.converter import (
    EdinetProfitAndLossConverter,
)


def test_to_pydantic_success():
    """Convert raw dict to `EdinetProfitAndLossCreate` with normalized fields."""
    data = {
        "doc_id": "DUMMY_DOC",
        "sec_code": "7203",
        "filer_name": "  Test Co.  ",
        "submission_date": "2025-02-01",
        "period_end_date": "2024-03-31",
        "operating_profit": "1234.5",
        "net_sales": "50000",
        "eps": 120.5,
    }

    conv = EdinetProfitAndLossConverter()
    model = conv.to_pydantic(data)

    assert isinstance(model, EdinetProfitAndLossCreate)
    # filer_name removed from schema; ensure fiscal year and mapped fields are correct
    assert model.fiscal_year == 2024
    assert isinstance(model.operating_income, Decimal)
    assert isinstance(model.net_sales, Decimal)


def test_to_pydantic_missing_period_end_date_raises():
    """Raise ValueError when period_end_date is missing from input data."""
    data = {"doc_id": "D1", "sec_code": "X", "submission_date": "2025-01-01"}
    conv = EdinetProfitAndLossConverter()
    with pytest.raises(ValueError):
        conv.to_pydantic(data)


def test_decimal_conversion_invalid_values_produce_none():
    """Invalid numeric strings convert to None for Decimal fields."""
    data = {
        "doc_id": "D2",
        "sec_code": "0001",
        "submission_date": "2025-01-01",
        "period_end_date": "2024-12-31",
        "operating_profit": "not_a_number",
        "net_sales": "not_a_number",
        "eps": None,
    }
    conv = EdinetProfitAndLossConverter()
    model = conv.to_pydantic(data)

    assert model.operating_income is None
    assert model.net_sales is None
    assert model.eps is None


def test_from_dataframe_not_implemented():
    """`from_dataframe` is not implemented and raises NotImplementedError."""
    conv = EdinetProfitAndLossConverter()
    with pytest.raises(NotImplementedError):
        conv.from_dataframe(None)


def test_roe_is_computed_from_net_income_and_equity():
    """Story 3.1: 取り込み時に ROE を算出し DTO に保持する。"""
    data = {
        "doc_id": "D3",
        "sec_code": "0002",
        "submission_date": "2025-06-30",
        "period_end_date": "2025-03-31",
        "net_income": "100",
        "shareholders_equity": "800",
    }
    model = EdinetProfitAndLossConverter().to_pydantic(data)
    assert model.roe == pytest.approx(Decimal("12.5"))


@pytest.mark.parametrize(
    "data",
    [
        {"net_income": "100", "shareholders_equity": "0"},
        {"net_income": "100"},
        {"net_income": "nan", "shareholders_equity": "800"},
    ],
)
def test_roe_is_none_when_denominator_missing(data):
    """分母欠損・0 は欠損として保持する（0 埋めしない）。"""
    payload = {
        "doc_id": "D4",
        "sec_code": "0003",
        "submission_date": "2025-06-30",
        "period_end_date": "2025-03-31",
        **data,
    }
    model = EdinetProfitAndLossConverter().to_pydantic(payload)
    assert model.roe is None
