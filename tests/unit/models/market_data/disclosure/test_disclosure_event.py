"""Unit tests for app.models.market_data.disclosure.disclosure_event."""

from __future__ import annotations

from datetime import datetime

from app.models.market_data.disclosure import DisclosureEvent


def test_disclosure_event_initialization():
    """DisclosureEvent の初期化と保持項目を検証する."""
    event = DisclosureEvent(
        sec_code="4391",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="譲渡制限付株式報酬としての自己株式の処分及び一部失権に関するお知らせ",
        category="other",
        source="yanoshin",
        source_id="1301071",
        document_url="https://www.release.tdnet.info/inbs/140120261215597172.pdf",
        xbrl_url=None,
        market="東",
        company_name="Ｇロガー",
    )

    assert event.sec_code == "4391"
    assert event.disclosed_at == datetime(2026, 12, 15, 15, 35)
    assert "自己株式の処分" in event.title
    assert event.category == "other"
    assert event.source == "yanoshin"
    assert event.source_id == "1301071"
    assert event.document_url is not None
    assert event.xbrl_url is None
    assert event.market == "東"


def test_disclosure_event_unique_constraint_covers_source_and_source_id():
    """一意制約 (source, source_id) が定義されていることを検証する."""
    constraint_names = {
        constraint.name for constraint in DisclosureEvent.__table__.constraints if constraint.name
    }
    assert "uq_disclosure_event_source_id" in constraint_names
