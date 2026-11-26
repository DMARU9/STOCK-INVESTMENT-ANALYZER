"""チャート用スキーマの単体テスト.

``OHLCVPoint`` のフィールド契約・JST 日付正規化・``adj_close`` の扱いと
``OHLCVResponse`` envelope の上限を検証する。
"""

from datetime import date, datetime, timezone
import math
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.chart import MAX_CHART_LIMIT, OHLCVPoint, OHLCVResponse
from app.schemas.core.base import BaseSchema


def test_point_fields_are_exact():
    """OHLCVPoint のフィールドが契約どおり6つだけであること."""
    assert set(OHLCVPoint.model_fields.keys()) == {
        "time",
        "open",
        "high",
        "low",
        "close",
        "volume",
    }
    assert issubclass(OHLCVPoint, BaseSchema)


def test_point_drops_base_fields_and_rejects_extras():
    """基底の維持フィールドと余分なキーが DTO に現れないこと."""
    point = OHLCVPoint(time="2024-01-01", open=1, high=2, low=0.5, close=1.5)
    assert point.model_dump() == {
        "time": "2024-01-01",
        "open": 1.0,
        "high": 2.0,
        "low": 0.5,
        "close": 1.5,
        "volume": None,
    }
    with pytest.raises(ValidationError):
        OHLCVPoint(
            time="2024-01-01",
            open=1,
            high=2,
            low=0.5,
            close=1.5,
            adj_close=1.4,
        )


def test_point_from_attributes():
    """属性を持つオブジェクトから DTO が生成できること.

    時刻の ORM -> DTO 変換はサービス層が担うため、ここでは
    正規化済みの ``time`` 属性を渡す。
    """
    row = SimpleNamespace(
        time=datetime(2024, 1, 5, 9, 0),
        open=100,
        high=110,
        low=95,
        close=105,
        volume=1234,
    )
    point = OHLCVPoint.model_validate(row)
    assert point.model_dump()["time"] == "2024-01-05"
    assert point.volume == 1234


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-01-01", "2024-01-01"),
        (date(2024, 1, 2), "2024-01-02"),
        (datetime(2024, 1, 3, 9, 30), "2024-01-03"),
        (datetime(2024, 1, 1, 23, 30, tzinfo=timezone.utc), "2024-01-02"),
        ("2024-01-01T23:30:00Z", "2024-01-02"),
    ],
)
def test_time_is_normalized_to_jst_date(value, expected):
    """文字列/date/datetime が JST の YYYY-MM-DD へ正規化されること."""
    point = OHLCVPoint(time=value, open=1, high=1, low=1, close=1)
    assert point.time == expected


def test_intraday_minute_string_is_preserved():
    """``YYYY-MM-DDTHH:MM`` は intraday の正規形として保持されること."""
    point = OHLCVPoint(time="2024-01-01T09:30", open=1, high=1, low=1, close=1)
    assert point.time == "2024-01-01T09:30"


def test_invalid_time_is_rejected():
    """解釈できない時刻はバリデーションエラーになること."""
    with pytest.raises(ValidationError):
        OHLCVPoint(time="not-a-date", open=1, high=1, low=1, close=1)


@pytest.mark.parametrize("field", ["open", "high", "low", "close"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_prices_are_rejected(field, value):
    """NaN / Infinity は JSON シリアライズ前にスキーマで拒否されること."""
    kwargs = {"time": "2024-01-01", "open": 1, "high": 1, "low": 1, "close": 1}
    kwargs[field] = value
    with pytest.raises(ValidationError):
        OHLCVPoint(**kwargs)


def test_response_rejects_descending_or_duplicate_times():
    """OHLCVResponse が Always 制約（昇順・ユニーク）を守ること."""
    p1 = OHLCVPoint(time="2024-01-01", open=1, high=1, low=1, close=1)
    p2 = OHLCVPoint(time="2024-01-02", open=1, high=1, low=1, close=1)
    with pytest.raises(ValidationError):
        OHLCVResponse(items=[p2, p1])
    with pytest.raises(ValidationError):
        OHLCVResponse(items=[p1, p1])


def test_response_accepts_same_day_intraday_times():
    """同日の別時刻 intraday ポイントは隣接していても受け入れること."""
    points = [
        OHLCVPoint(time="2024-01-01T09:00", open=1, high=1, low=1, close=1),
        OHLCVPoint(time="2024-01-01T09:30", open=1, high=1, low=1, close=1),
    ]
    resp = OHLCVResponse(items=points)
    assert [p.time for p in resp.items] == ["2024-01-01T09:00", "2024-01-01T09:30"]


def test_response_envelope_and_limit():
    """envelope の既定値と上限が契約どおりであること."""
    point = OHLCVPoint(time="2024-01-01", open=1, high=1, low=1, close=1)
    resp = OHLCVResponse(items=[point], total=1, limit=MAX_CHART_LIMIT, offset=0)
    assert resp.model_dump() == {
        "items": [point.model_dump()],
        "total": 1,
        "limit": 100,
        "offset": 0,
        "next_cursor": None,
    }
    with pytest.raises(ValidationError):
        OHLCVResponse(items=[], total=1, limit=101)
