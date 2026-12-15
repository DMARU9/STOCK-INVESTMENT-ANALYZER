"""EarningsSummarySnapshot モデルの単体テスト."""

from __future__ import annotations

from datetime import datetime

from app.models.market_data.disclosure import (
    ALL_ACCOUNTING_STANDARDS,
    ALL_QUARTERS,
    EXTRACT_VERSION,
    EarningsSummarySnapshot,
)


def test_quarter_and_standard_constants() -> None:
    """quarter / 会計基準の取り得る値が設計どおりであること."""
    assert ALL_QUARTERS == ("1Q", "2Q", "3Q", "FY")
    assert "J-GAAP" in ALL_ACCOUNTING_STANDARDS
    assert "IFRS" in ALL_ACCOUNTING_STANDARDS
    assert EXTRACT_VERSION == "1"


def test_snapshot_repr_and_defaults() -> None:
    """必須項目を持つスナップショットが表現できること."""
    snap = EarningsSummarySnapshot(
        disclosure_event_id=1,
        sec_code="7522",
        disclosed_at=datetime(2026, 11, 13, 15, 0),
        quarter="2Q",
        consolidated=True,
        accounting_standard="J-GAAP",
        extract_version=EXTRACT_VERSION,
    )
    text = repr(snap)
    assert "7522" in text
    assert "2Q" in text
    # 数値項目は未抽出時は None（欠損として保持）
    assert snap.net_sales is None
    assert snap.cash_and_equivalents is None
