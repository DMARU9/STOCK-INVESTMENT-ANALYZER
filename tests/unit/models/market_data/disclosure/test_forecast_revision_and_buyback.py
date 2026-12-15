"""ForecastRevision / BuybackDisclosure モデルの単体テスト."""

from __future__ import annotations

from datetime import datetime

from app.models.market_data.disclosure import (
    ALL_BUYBACK_CATEGORIES,
    ALL_BUYBACK_KINDS,
    BUYBACK_EXTRACT_VERSION,
    FORECAST_REVISION_EXTRACT_VERSION,
    BuybackDisclosure,
    ForecastRevision,
)


def test_kind_and_category_constants() -> None:
    """種類・分類の取り得る値が設計どおりであること."""
    assert ALL_BUYBACK_KINDS == ("decision", "status", "completion", "cancellation", "other")
    assert "buyback_decision" in ALL_BUYBACK_CATEGORIES
    assert "buyback_status" in ALL_BUYBACK_CATEGORIES
    assert FORECAST_REVISION_EXTRACT_VERSION == "1"
    assert BUYBACK_EXTRACT_VERSION == "1"


def test_forecast_revision_repr_and_defaults() -> None:
    """必須項目を持つ業績修正が表現できること."""
    rev = ForecastRevision(
        disclosure_event_id=1,
        sec_code="3449",
        disclosed_at=datetime(2026, 12, 15, 15, 0),
        consolidated=True,
        accounting_standard="J-GAAP",
        extract_version=FORECAST_REVISION_EXTRACT_VERSION,
    )
    text = repr(rev)
    assert "3449" in text
    # 数値項目は未抽出時は None（欠損として保持）
    assert rev.previous_net_sales is None
    assert rev.revised_net_sales is None
    # 未flush時は None、INSERT時は default=False が適用される（ORM標準）
    assert not rev.has_forecast_range


def test_buyback_repr_and_defaults() -> None:
    """必須項目を持つ自己株式開示が表現できること."""
    bb = BuybackDisclosure(
        disclosure_event_id=1,
        sec_code="4666",
        disclosed_at=datetime(2026, 12, 15, 15, 0),
        category="buyback_decision",
        kind="decision",
        extract_version=BUYBACK_EXTRACT_VERSION,
    )
    text = repr(bb)
    assert "4666" in text
    assert "decision" in text
    assert bb.authorized_shares is None
    assert not bb.is_completed
