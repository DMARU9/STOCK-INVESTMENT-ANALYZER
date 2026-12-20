"""抽出基盤（失敗記録・JPX切替・対象期間下限）の単体テスト（実APIは呼ばない）."""

from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import (
    CATEGORY_EARNINGS,
    CATEGORY_FORECAST_REVISION,
    EXTRACT_KIND_BUYBACK,
    EXTRACT_KIND_EARNINGS_SUMMARY,
    EXTRACT_KIND_FORECAST_REVISION,
    DisclosureEvent,
)
from app.repositories.market_data.disclosure import (
    DisclosureExtractionFailureRepository,
)
from app.services.market_data.disclosure.buyback_service import BuybackService
from app.services.market_data.disclosure.earnings_summary_service import (
    EarningsSummaryService,
)
from app.services.market_data.disclosure.forecast_revision_service import (
    ForecastRevisionService,
)
from app.services.market_data.disclosure.jpx_archive_service import (
    build_jpx_archive_document_url_from_source_url,
    extract_archive_filename,
    extract_xbrl_filename,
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


async def _add_event(session: AsyncSession, **kwargs) -> DisclosureEvent:
    """開示イベントを1件保存して返します."""
    defaults = dict(
        sec_code="4666",
        disclosed_at=datetime(2026, 12, 15, 15, 35),
        title="自己株式取得に係る事項の決定に関するお知らせ",
        category="buyback_decision",
        source="yanoshin",
        source_id="foundation-1",
    )
    defaults.update(kwargs)
    event = DisclosureEvent(**defaults)
    session.add(event)
    await session.commit()
    return event


# ---------------------------------------------------------------------------
# 1) 失敗の記録と再試行除外
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_buyback_failure_is_recorded_with_reason_and_timestamp(
    session: AsyncSession,
) -> None:
    """抽出失敗は失敗理由・試行日時つきで記録され、後から件数を数えられる."""
    event = await _add_event(
        session,
        document_url=None,
        source_id="foundation-fail-1",
    )
    service = BuybackService(session)
    result = await service.process_events([event])

    assert result.error_count == 1
    repo = DisclosureExtractionFailureRepository(session)
    rows = await repo.list_recent(extract_kind=EXTRACT_KIND_BUYBACK)
    assert len(rows) == 1
    row = rows[0]
    assert row.disclosure_event_id == event.id
    assert row.extract_kind == EXTRACT_KIND_BUYBACK
    assert row.error_message
    assert row.attempted_at is not None
    assert row.disclosed_at == event.disclosed_at

    # 件数が後から数えられる
    counts = await repo.count_by_kind()
    assert counts[EXTRACT_KIND_BUYBACK] == 1


@pytest.mark.asyncio
async def test_failed_event_is_excluded_from_pending_selection(
    session: AsyncSession,
) -> None:
    """失敗記録のあるイベントは pending 判定から除外される（詰まり解消）."""
    failed = await _add_event(
        session,
        document_url="https://www.release.tdnet.info/inbs/140120261215597001.pdf",
        disclosed_at=datetime(2026, 1, 1, 9, 0),
        source_id="foundation-pending-failed",
    )
    pending = await _add_event(
        session,
        document_url="https://www.release.tdnet.info/inbs/140120261215597002.pdf",
        disclosed_at=datetime(2026, 1, 2, 9, 0),
        source_id="foundation-pending-ok",
    )
    # 失敗分（古い方）に失敗記録を付ける
    await DisclosureExtractionFailureRepository(session).record_failure(
        int(failed.id),
        EXTRACT_KIND_BUYBACK,
        "boom",
        disclosed_at=failed.disclosed_at,
    )
    await session.commit()

    from scripts.batch.batch_fetch_buyback_disclosures import (
        _load_events as load_buyback_events,
    )

    args = argparse.Namespace(
        mode="pending", sec_code=None, event_id=None, limit=100,
        min_interval=None, min_disclosed_date=None,
    )
    events = await load_buyback_events(session, args)
    ids = [e.id for e in events]
    assert pending.id in ids
    assert failed.id not in ids


@pytest.mark.asyncio
async def test_failure_repository_is_append_only(session: AsyncSession) -> None:
    """失敗記録リポジトリは追記専用で、UPDATE / DELETE を拒否する."""
    event = await _add_event(session, source_id="foundation-append-only")
    repo = DisclosureExtractionFailureRepository(session)
    row = await repo.record_failure(
        int(event.id), EXTRACT_KIND_BUYBACK, "first", disclosed_at=event.disclosed_at
    )
    await session.commit()

    with pytest.raises(RuntimeError):
        await repo.update(int(row.id), {"error_message": "changed"})
    with pytest.raises(RuntimeError):
        await repo.delete(int(row.id))

    # 再試行失敗も新しい行として残る
    await repo.record_failure(
        int(event.id), EXTRACT_KIND_BUYBACK, "second", disclosed_at=event.disclosed_at
    )
    await session.commit()
    rows = await repo.list_recent(extract_kind=EXTRACT_KIND_BUYBACK)
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_forecast_failure_is_recorded(session: AsyncSession) -> None:
    """業績修正の抽出失敗（XBRL URL 無し）も失敗記録に残る."""
    event = await _add_event(
        session,
        category=CATEGORY_FORECAST_REVISION,
        title="業績予想の修正に関するお知らせ",
        xbrl_url=None,
        source_id="foundation-forecast-fail",
    )
    service = ForecastRevisionService(session)
    result = await service.process_events([event])

    assert result.error_count == 1
    counts = await DisclosureExtractionFailureRepository(session).count_by_kind()
    assert counts[EXTRACT_KIND_FORECAST_REVISION] == 1


@pytest.mark.asyncio
async def test_earnings_failure_is_recorded(session: AsyncSession) -> None:
    """決算短信の抽出失敗（XBRL URL 無し）も失敗記録に残る."""
    event = await _add_event(
        session,
        category=CATEGORY_EARNINGS,
        title="決算短信",
        xbrl_url=None,
        source_id="foundation-earnings-fail",
    )

    class _Archive:
        async def fetch_and_save_raw(self, sec_code: str, url: str):  # pragma: no cover
            raise AssertionError("should not fetch")

    service = EarningsSummaryService(session, _Archive())  # type: ignore[arg-type]
    result = await service.process_events([event])

    assert result.error_count == 1
    counts = await DisclosureExtractionFailureRepository(session).count_by_kind()
    assert counts[EXTRACT_KIND_EARNINGS_SUMMARY] == 1


# ---------------------------------------------------------------------------
# 2) 自社株買いの取得先切替（JPX恒久アーカイブ）
# ---------------------------------------------------------------------------


def test_archive_filename_extraction_supports_pdf() -> None:
    """恒久アーカイブ用のファイル名抽出は PDF に対応し、XBRL 用は従来通り."""
    pdf_url = "https://www.release.tdnet.info/inbs/140120261215597001.pdf"
    zip_url = "https://www.release.tdnet.info/inbs/081220261113580375.zip"

    assert extract_archive_filename(pdf_url) == "140120261215597001.pdf"
    assert extract_archive_filename(zip_url) == "081220261113580375.zip"
    assert extract_xbrl_filename(pdf_url) is None
    assert extract_xbrl_filename(zip_url) == "081220261113580375.zip"


def test_build_jpx_archive_document_url_for_pdf() -> None:
    """PDF の恒久アーカイブ URL は code5 ディレクトリ配下に構築される."""
    pdf_url = "https://www.release.tdnet.info/inbs/140120261215597001.pdf"
    assert (
        build_jpx_archive_document_url_from_source_url("4666", pdf_url)
        == "https://www2.jpx.co.jp/disc/46660/140120261215597001.pdf"
    )
    # 構築できない URL は None
    assert build_jpx_archive_document_url_from_source_url("4666", "") is None


@pytest.mark.asyncio
async def test_buyback_service_fetches_from_jpx_archive(session: AsyncSession) -> None:
    """自社株買いの取得先は TDnet 直 URL ではなく JPX恒久アーカイブになる."""
    pdf_url = "https://www.release.tdnet.info/inbs/140120261215597001.pdf"
    event = await _add_event(session, document_url=pdf_url, source_id="foundation-jpx-1")
    fetched: list[str] = []

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        fetched.append(url)
        return 200, b"%PDF-fake-bytes"

    async def fake_sleep(_seconds: float) -> None:
        return None

    text_body = BUYBACK_TXT.read_text(encoding="utf-8")
    service = BuybackService(
        session,
        fetch_bytes=fake_fetch,
        sleep=fake_sleep,
        pdf_to_text=lambda _pdf: text_body,
    )
    record, extraction = await service.process_event(event)

    assert extraction.is_success
    assert record is not None
    assert fetched == ["https://www2.jpx.co.jp/disc/46660/140120261215597001.pdf"]


@pytest.mark.asyncio
async def test_buyback_old_tdnet_only_event_is_recorded_as_failure(
    session: AsyncSession,
) -> None:
    """TDnet URL しか無い（恒久 URL を構築できない）古いイベントは失敗記録になる."""
    event = await _add_event(
        session,
        document_url="https://www.release.tdnet.info/inbs/old_document.html",
        source_id="foundation-jpx-old",
    )

    async def fake_fetch(url: str) -> tuple[int, bytes]:  # pragma: no cover
        raise AssertionError(f"should not fetch: {url}")

    async def fake_sleep(_seconds: float) -> None:
        return None

    service = BuybackService(session, fetch_bytes=fake_fetch, sleep=fake_sleep)
    result = await service.process_events([event])

    assert result.error_count == 1
    rows = await DisclosureExtractionFailureRepository(session).list_recent(
        extract_kind=EXTRACT_KIND_BUYBACK
    )
    assert len(rows) == 1
    assert rows[0].disclosure_event_id == event.id
    assert "JPX archive URL" in rows[0].error_message


@pytest.mark.asyncio
async def test_buyback_rate_limit_still_stops_without_recording(
    session: AsyncSession,
) -> None:
    """403/429 のレート制限は失敗記録ではなく早期停止として扱う（従来通り）."""
    event = await _add_event(
        session,
        document_url="https://www.release.tdnet.info/inbs/140120261215597001.pdf",
        source_id="foundation-jpx-429",
    )

    async def fake_fetch(_url: str) -> tuple[int, bytes]:
        return 429, b""

    async def fake_sleep(_seconds: float) -> None:
        return None

    service = BuybackService(session, fetch_bytes=fake_fetch, sleep=fake_sleep)
    result = await service.process_events([event])

    assert result.stopped_early
    assert result.error_count == 0
    counts = await DisclosureExtractionFailureRepository(session).count_by_kind()
    assert EXTRACT_KIND_BUYBACK not in counts


# ---------------------------------------------------------------------------
# 3) 対象期間の下限指定（--min-disclosed-date）
# ---------------------------------------------------------------------------


def _pending_args(**overrides) -> argparse.Namespace:
    """pending モードの引数名前空間を作ります."""
    values = dict(
        mode="pending",
        sec_code=None,
        event_id=None,
        limit=100,
        min_interval=None,
        min_disclosed_date=None,
    )
    values.update(overrides)
    return argparse.Namespace(**values)


@pytest.mark.asyncio
async def test_buyback_pending_respects_min_disclosed_date(session: AsyncSession) -> None:
    """--min-disclosed-date 指定時は、指定日より前の開示を pending から除く."""
    from scripts.batch.batch_fetch_buyback_disclosures import (
        _load_events as load_buyback_events,
    )

    old = await _add_event(
        session,
        disclosed_at=datetime(2021, 10, 31, 23, 59),
        document_url="https://www.release.tdnet.info/inbs/140120211031000001.pdf",
        source_id="foundation-min-old",
    )
    boundary = await _add_event(
        session,
        disclosed_at=datetime(2021, 11, 1, 0, 0),
        document_url="https://www.release.tdnet.info/inbs/140120211101000001.pdf",
        source_id="foundation-min-boundary",
    )
    new = await _add_event(
        session,
        disclosed_at=datetime(2022, 1, 5, 10, 0),
        document_url="https://www.release.tdnet.info/inbs/140120220105000001.pdf",
        source_id="foundation-min-new",
    )

    # 未指定なら従来通り全件（既定の使い方を壊さない）
    all_events = await load_buyback_events(session, _pending_args())
    assert {old.id, boundary.id, new.id} <= {e.id for e in all_events}

    limited = await load_buyback_events(
        session, _pending_args(min_disclosed_date=date(2021, 11, 1))
    )
    ids = {e.id for e in limited}
    assert old.id not in ids
    assert boundary.id in ids
    assert new.id in ids


@pytest.mark.asyncio
async def test_forecast_and_earnings_pending_respect_min_disclosed_date(
    session: AsyncSession,
) -> None:
    """3本すべてで下限指定が効く（業績修正・短信）."""
    from scripts.batch.batch_fetch_earnings_summaries import (
        _load_events as load_earnings_events,
    )
    from scripts.batch.batch_fetch_forecast_revisions import (
        _load_events as load_forecast_events,
    )

    old_forecast = await _add_event(
        session,
        category=CATEGORY_FORECAST_REVISION,
        disclosed_at=datetime(2021, 5, 1, 9, 0),
        xbrl_url="https://www.release.tdnet.info/inbs/old.zip",
        source_id="foundation-min-forecast-old",
    )
    new_forecast = await _add_event(
        session,
        category=CATEGORY_FORECAST_REVISION,
        disclosed_at=datetime(2026, 12, 1, 9, 0),
        xbrl_url="https://www.release.tdnet.info/inbs/new.zip",
        source_id="foundation-min-forecast-new",
    )
    old_earnings = await _add_event(
        session,
        category=CATEGORY_EARNINGS,
        disclosed_at=datetime(2021, 5, 1, 9, 0),
        xbrl_url="https://www.release.tdnet.info/inbs/old2.zip",
        source_id="foundation-min-earnings-old",
    )
    new_earnings = await _add_event(
        session,
        category=CATEGORY_EARNINGS,
        disclosed_at=datetime(2026, 12, 1, 9, 0),
        xbrl_url="https://www.release.tdnet.info/inbs/new2.zip",
        source_id="foundation-min-earnings-new",
    )

    min_date = date(2026, 1, 1)
    forecast_ids = {
        e.id for e in await load_forecast_events(session, _pending_args(min_disclosed_date=min_date))
    }
    earnings_ids = {
        e.id for e in await load_earnings_events(session, _pending_args(min_disclosed_date=min_date))
    }
    assert old_forecast.id not in forecast_ids and new_forecast.id in forecast_ids
    assert old_earnings.id not in earnings_ids and new_earnings.id in earnings_ids


def test_min_disclosed_date_option_is_parsed() -> None:
    """CLI は --min-disclosed-date を date として受け取り、不正値は拒否する."""
    from scripts.batch.batch_fetch_buyback_disclosures import _parse_args

    args = _parse_args(["--mode", "pending", "--min-disclosed-date", "2021-11-01"])
    assert args.min_disclosed_date == date(2021, 11, 1)
    # 未指定時は None（既定の使い方を壊さない）
    assert _parse_args(["--mode", "pending"]).min_disclosed_date is None
    with pytest.raises(SystemExit):
        _parse_args(["--mode", "pending", "--min-disclosed-date", "not-a-date"])
