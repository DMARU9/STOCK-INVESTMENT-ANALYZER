"""Story 2.4: `FundamentalPoint` / envelope のスキーマ契約.

欠損 (`None`) が 0 に変換されないこと、NaN が許容されないこと、
`from_attributes` で ORM 由来 DTO 化できることを検証する。
"""

import math
from decimal import Decimal
from types import SimpleNamespace

from app.schemas.fundamentals import (
    MAX_FUNDAMENTALS_LIMIT,
    CompareRequest,
    FundamentalComparison,
    FundamentalPoint,
)


def test_all_seven_metrics_are_optional_and_default_to_none():
    """7指標＋決算期はすべて欠損許容（None）であること."""
    point = FundamentalPoint(symbol="7203.T")
    assert point.eps is None
    assert point.bps is None
    assert point.net_sales is None
    assert point.operating_income is None
    assert point.net_income is None
    assert point.roe is None
    assert point.equity_ratio is None
    assert point.period_end_date is None


def test_nan_and_infinity_are_normalized_to_none():
    """NaN / Infinity は JSON 不正値を避けて欠損として扱うこと."""
    point = FundamentalPoint(symbol="7203.T", eps=math.nan, roe=math.inf, bps=Decimal("2500"))
    assert point.eps is None
    assert point.roe is None
    assert point.bps == 2500.0


def test_decimal_non_finite_and_string_forms_are_normalized():
    """Decimal / 文字列の NaN・Infinity も JSON 不正値として描画側へ出さない."""
    point = FundamentalPoint(
        symbol="7203.T",
        eps=Decimal("NaN"),
        bps=Decimal("Infinity"),
        roe="-inf",
        net_sales="NaN",
        operating_income="  INF ",
    )
    for value in (point.eps, point.bps, point.roe, point.net_sales, point.operating_income):
        assert value is None
    assert "NaN" not in str(point.model_dump(mode="json"))
    assert "Infinity" not in str(point.model_dump(mode="json"))


def test_from_attributes():
    """ORM 風オブジェクトから DTO 化できること（ORM 直返しではない）."""
    raw = SimpleNamespace(symbol="7203.T", eps=Decimal("12.5"), net_sales=None)
    point = FundamentalPoint.model_validate(raw)
    assert point.eps == 12.5
    assert point.net_sales is None


def test_envelope_contract():
    """envelope は items/total/limit/offset/next_cursor を持つこと."""
    result = FundamentalComparison(items=[FundamentalPoint(symbol="7203.T")], total=1)
    dumped = result.model_dump(mode="json")
    assert set(dumped) == {"items", "total", "limit", "offset", "next_cursor"}
    assert dumped["limit"] == MAX_FUNDAMENTALS_LIMIT
    assert dumped["next_cursor"] is None


def test_compare_request_limit():
    """比較リクエストは100件を超えられないこと."""
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CompareRequest(symbols=[f"{i:04d}.T" for i in range(101)])
