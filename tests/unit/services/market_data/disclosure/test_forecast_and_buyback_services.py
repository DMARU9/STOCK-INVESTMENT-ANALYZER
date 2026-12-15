"""ForecastRevisionService / BuybackService の単体テスト（実APIは呼ばない）."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import DisclosureEvent
from app.services.market_data.disclosure.buyback_service import BuybackService
from app.services.market_data.disclosure.forecast_revision_service import (
    ForecastRevisionService,
    unwrap_tdnet_url,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures"
FORECAST_ZIP = FIXTURE_DIR / "forecast_revision_xbrl" / "consolidated_with_dividend.zip"
BUYBACK_TXT = FIXTURE_DIR / "buyback_pdf" / "buyback_decision_4666.txt"


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite の非同期セッションを返します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


def test_unwrap_tdnet_url() -> None:
    """やのしん rd.php ラッパーは実URLに展開され、実URLはそのまま."""
    wrapped = (
        "https://webapi.yanoshin.jp/rd.php?"
        "https://www.release.tdnet.info/inbs/091220261215597281.zip"
    )
    assert unwrap_tdnet_url(wrapped) == (
        "https://www.release.tdnet.info/inbs/091220261215597281.zip"
    )
    direct = "https://www.release.tdnet.info/inbs/091220261215597281.zip"
    assert unwrap_tdnet_url(direct) == direct


@pytest.mark.asyncio
async def test_forecast_service_process_event_inserts(session: AsyncSession) -> None:
    """XBRL ZIPを注入フェッチで取得し、修正前後がDBに追記される."""
    event = DisclosureEvent(
        sec_code="3449",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="業績予想の修正および配当予想の修正に関するお知らせ",
        category="forecast_revision",
        source="yanoshin",
        source_id="rev-svc-1",
        xbrl_url=(
            "https://webapi.yanoshin.jp/rd.php?"
            "https://www.release.tdnet.info/inbs/091220261215597281.zip"
        ),
    )
    session.add(event)
    await session.commit()

    body = FORECAST_ZIP.read_bytes()
    fetched_urls: list[str] = []

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        fetched_urls.append(url)
        return 200, body

    async def fake_sleep(_seconds: float) -> None:
        return None

    service = ForecastRevisionService(session, fetch_bytes=fake_fetch, sleep=fake_sleep)
    record, extraction = await service.process_event(event)

    assert extraction.is_success
    assert record is not None
    assert record.sec_code == "3449"
    assert record.disclosed_at == datetime(2026, 12, 15, 15, 35)
    assert record.previous_net_sales == 32_000_000_000
    assert record.revised_net_sales == 35_200_000_000
    assert record.revised_dividend_annual == 109.00
    assert record.source_xbrl_url == event.xbrl_url
    assert record.source_document is not None and "rvfc" in record.source_document
    # ラッパーURLは実URLに展開されて取得される
    assert fetched_urls == ["https://www.release.tdnet.info/inbs/091220261215597281.zip"]

    # 再処理しても重複排除され、行は増えない
    record2, _ = await service.process_event(event)
    assert record2 is not None and record2.id == record.id


@pytest.mark.asyncio
async def test_forecast_service_no_xbrl_url_counts_as_error(session: AsyncSession) -> None:
    """XBRL URLの無いイベントは欠損（error）として返る."""
    event = DisclosureEvent(
        sec_code="3449",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="業績予想の修正に関するお知らせ",
        category="forecast_revision",
        source="yanoshin",
        source_id="rev-svc-2",
        xbrl_url=None,
    )
    session.add(event)
    await session.commit()

    async def fake_fetch(url: str) -> tuple[int, bytes]:  # pragma: no cover
        return 200, b""

    service = ForecastRevisionService(session, fetch_bytes=fake_fetch)
    record, extraction = await service.process_event(event)
    assert record is None
    assert not extraction.is_success
    assert extraction.error is not None


@pytest.mark.asyncio
async def test_buyback_service_process_event_inserts(session: AsyncSession) -> None:
    """PDFを注入フェッチ＋注入変換で取得し、枠がDBに追記される."""
    event = DisclosureEvent(
        sec_code="4666",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="自己株式取得に係る事項の決定に関するお知らせ",
        category="buyback_decision",
        source="yanoshin",
        source_id="bb-svc-1",
        document_url="https://www.release.tdnet.info/inbs/140120261215597001.pdf",
    )
    session.add(event)
    await session.commit()

    text_body = BUYBACK_TXT.read_text(encoding="utf-8")

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 200, b"%PDF-fake-bytes"

    async def fake_sleep(_seconds: float) -> None:
        return None

    def fake_pdf_to_text(_pdf_bytes: bytes) -> str:
        return text_body

    service = BuybackService(
        session, fetch_bytes=fake_fetch, sleep=fake_sleep, pdf_to_text=fake_pdf_to_text
    )
    record, extraction = await service.process_event(event)

    assert extraction.is_success
    assert record is not None
    assert record.sec_code == "4666"
    assert record.kind == "decision"
    assert record.authorized_shares == 7_000_000
    assert record.authorized_amount_yen == 10_000_000_000
    assert record.source_document_url == event.document_url
    assert record.disclosed_at == datetime(2026, 12, 15, 15, 35)

    # 再処理しても重複排除され、行は増えない
    record2, _ = await service.process_event(event)
    assert record2 is not None and record2.id == record.id


@pytest.mark.asyncio
async def test_buyback_service_no_document_url_counts_as_error(session: AsyncSession) -> None:
    """PDF URLの無いイベントは欠損（error）として返る."""
    event = DisclosureEvent(
        sec_code="4666",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="自己株式の取得状況に関するお知らせ",
        category="buyback_status",
        source="yanoshin",
        source_id="bb-svc-2",
        document_url=None,
    )
    session.add(event)
    await session.commit()

    async def fake_fetch(url: str) -> tuple[int, bytes]:  # pragma: no cover
        return 200, b""

    service = BuybackService(session, fetch_bytes=fake_fetch)
    record, extraction = await service.process_event(event)
    assert record is None
    assert not extraction.is_success
    assert extraction.error is not None


@pytest.mark.asyncio
async def test_forecast_service_process_events_counts_duplicates(
    session: AsyncSession,
) -> None:
    """同一イベントの二重投入は inserted=1 / skipped_duplicate=1 と数える."""
    event = DisclosureEvent(
        sec_code="3449",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="業績予想の修正および配当予想の修正に関するお知らせ",
        category="forecast_revision",
        source="yanoshin",
        source_id="rev-svc-dup",
        xbrl_url="https://www.release.tdnet.info/inbs/091220261215597281.zip",
    )
    session.add(event)
    await session.commit()

    body = FORECAST_ZIP.read_bytes()

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 200, body

    async def fake_sleep(_seconds: float) -> None:
        return None

    service = ForecastRevisionService(session, fetch_bytes=fake_fetch, sleep=fake_sleep)
    result = await service.process_events([event, event])
    assert result.events_processed == 2
    assert result.records_inserted == 1
    assert result.records_skipped_duplicate == 1


@pytest.mark.asyncio
async def test_buyback_service_process_events_counts_duplicates(
    session: AsyncSession,
) -> None:
    """同一イベントの二重投入は inserted=1 / skipped_duplicate=1 と数える."""
    event = DisclosureEvent(
        sec_code="4666",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="自己株式取得に係る事項の決定に関するお知らせ",
        category="buyback_decision",
        source="yanoshin",
        source_id="bb-svc-dup",
        document_url="https://www.release.tdnet.info/inbs/140120261215597001.pdf",
    )
    session.add(event)
    await session.commit()

    text_body = BUYBACK_TXT.read_text(encoding="utf-8")

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 200, b"%PDF-fake-bytes"

    async def fake_sleep(_seconds: float) -> None:
        return None

    def fake_pdf_to_text(_pdf_bytes: bytes) -> str:
        return text_body

    service = BuybackService(
        session, fetch_bytes=fake_fetch, sleep=fake_sleep, pdf_to_text=fake_pdf_to_text
    )
    result = await service.process_events([event, event])
    assert result.events_processed == 2
    assert result.records_inserted == 1
    assert result.records_skipped_duplicate == 1
