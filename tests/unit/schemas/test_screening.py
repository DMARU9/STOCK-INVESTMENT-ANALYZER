"""Story 3.1: ScreeningCondition / SearchRunResponse のスキーマテスト."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas.screening import (
    SORT_KEYS,
    ScreeningCondition,
    ScreeningResultItem,
    ScreeningRunResponse,
    normalize_sort,
)


def test_condition_accepts_query_strings():
    """クエリ文字列が有限 float / ISO 日付へ正規化される。"""
    condition = ScreeningCondition(
        per_min="10",
        per_max="20.5",
        pbr_min="1",
        roe_min="8.25",
        period_from="2024-01-01",
        period_to="2025-12-31",
    )
    assert condition.per_min == 10.0
    assert condition.per_max == 20.5
    assert condition.pbr_min == 1.0
    assert condition.roe_min == 8.25
    assert condition.period_from == date(2024, 1, 1)
    assert condition.period_to == date(2025, 12, 31)


@pytest.mark.parametrize(
    "payload",
    [
        {"per_min": "nan"},
        {"per_max": "inf"},
        {"roe_min": "abc"},
        {"per_min": "20", "per_max": "10"},
        {"pbr_min": "5", "pbr_max": "2"},
        {"period_from": "2025-01-01", "period_to": "2024-01-01"},
        {"period_from": "not-a-date"},
        {"unknown": "1"},
    ],
)
def test_condition_rejects_invalid_payloads(payload):
    """不正値は黙って捨てず 422 を引き起こす。"""
    with pytest.raises(ValidationError):
        ScreeningCondition(**payload)


def test_envelope_caps_limit_and_preserves_missing_values():
    """欠損は None のまま保持し、envelope の limit は 100 以下。"""
    item = ScreeningResultItem(
        symbol="7203",
        name="トヨタ",
        period_end_date="2025-03-31",
        price=2800.5,
        per=None,
        pbr=None,
        roe=None,
    )
    envelope = ScreeningRunResponse(items=[item], total=1, limit=10, offset=0, next_cursor=None)
    assert envelope.model_dump()["items"][0]["per"] is None
    assert envelope.limit == 10
    with pytest.raises(ValidationError):
        ScreeningRunResponse(limit=101)


def test_describe_lists_all_active_conditions():
    """条件一覧は空白時 []、指定時は日本語ラベルを返す。"""
    assert ScreeningCondition().describe() == []
    labels = ScreeningCondition(roe_min=8, period_from="2024-01-01").describe()
    assert any("ROE" in label for label in labels)
    assert any("期間" in label for label in labels)


def test_normalize_sort_whitelists_keys_and_directions():
    """既知キーは thru、未知キー/方向は既定 (symbol/asc) へフォールバック。"""
    for key in SORT_KEYS:
        assert normalize_sort(key, "desc") == (key, "desc")
        assert normalize_sort(key, "asc") == (key, "asc")
    assert normalize_sort("roe", "sideways") == ("roe", "asc")
    assert normalize_sort("drop_table", "desc") == ("symbol", "asc")
    assert normalize_sort(None, None) == ("symbol", "asc")
