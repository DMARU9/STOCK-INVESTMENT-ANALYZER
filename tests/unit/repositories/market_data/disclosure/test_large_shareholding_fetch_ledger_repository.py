"""大量保有遡及取得の台帳・失敗記録リポジトリの単体テスト（インメモリSQLite）."""

from __future__ import annotations

from datetime import date, datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import (
    LEDGER_STATUS_FAILED,
    LEDGER_STATUS_STOPPED,
    LEDGER_STATUS_SUCCESS,
    LargeShareholdingFetchFailure,
    LargeShareholdingFetchLedger,
)
from app.repositories.market_data.disclosure.large_shareholding_fetch_failure_repository import (
    LargeShareholdingFetchFailureRepository,
)
from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
    LargeShareholdingFetchLedgerRepository,
)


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


@pytest.mark.asyncio
async def test_ledger_upsert_keeps_one_row_per_date(session: AsyncSession) -> None:
    """同じ日付の再実行は行を増やさず上書きする（1日1行）."""
    repo = LargeShareholdingFetchLedgerRepository(session)
    await repo.upsert_day(date(2026, 12, 15), status=LEDGER_STATUS_STOPPED, documents_failed=2)
    await repo.upsert_day(
        date(2026, 12, 15),
        status=LEDGER_STATUS_SUCCESS,
        documents_total=5,
        documents_processed=5,
        records_inserted=3,
    )

    count = await session.scalar(select(func.count()).select_from(LargeShareholdingFetchLedger))
    assert count == 1
    row = await repo.get_by_date(date(2026, 12, 15))
    assert row is not None
    assert row.status == LEDGER_STATUS_SUCCESS
    assert row.documents_failed == 0
    assert row.records_inserted == 3
    assert row.completed_at is not None


@pytest.mark.asyncio
async def test_ledger_processed_dates_only_returns_success(session: AsyncSession) -> None:
    """success のみを処理済みとして返す（failed/stopped は再試行対象）."""
    repo = LargeShareholdingFetchLedgerRepository(session)
    dates = [date(2026, 12, 13), date(2026, 12, 14), date(2026, 12, 15)]
    await repo.upsert_day(dates[0], status=LEDGER_STATUS_SUCCESS)
    await repo.upsert_day(dates[1], status=LEDGER_STATUS_FAILED)
    await repo.upsert_day(dates[2], status=LEDGER_STATUS_STOPPED)
    await session.commit()

    processed = await repo.processed_dates(
        dates + [date(2026, 12, 16)], status=LEDGER_STATUS_SUCCESS
    )
    assert processed == {dates[0]}

    counts = await repo.count_by_status()
    assert counts == {
        LEDGER_STATUS_SUCCESS: 1,
        LEDGER_STATUS_FAILED: 1,
        LEDGER_STATUS_STOPPED: 1,
    }

    rows = await repo.list_range(date(2026, 12, 14), date(2026, 12, 15))
    assert [r.target_date for r in rows] == [dates[1], dates[2]]


@pytest.mark.asyncio
async def test_failure_repository_records_and_counts(session: AsyncSession) -> None:
    """失敗は追記専用で残り、error_type・日付で数えられる."""
    repo = LargeShareholdingFetchFailureRepository(session)
    day = date(2026, 12, 15)
    await repo.record_failure(day, "S1", "LargeShareholdingRateLimitError", "429")
    await repo.record_failure(day, "S2", "ExtractionError", "no xbrl")
    await repo.record_failure(day, "S2", "ExtractionError", "no xbrl (retry)")
    await session.commit()

    assert await repo.count_by_date(day) == 3
    assert await repo.count_by_error_type() == {
        "LargeShareholdingRateLimitError": 1,
        "ExtractionError": 2,
    }
    recent = await repo.list_recent(target_date=day)
    assert len(recent) == 3
    assert all(f.attempted_at is not None for f in recent)

    with pytest.raises(RuntimeError):
        await repo.update(1, {"error_type": "x"})
    with pytest.raises(RuntimeError):
        await repo.delete(1)


@pytest.mark.asyncio
async def test_failure_repository_keeps_retries_as_new_rows(session: AsyncSession) -> None:
    """同一書類の再試行失敗も新しい行として残す（一意制約なし）."""
    repo = LargeShareholdingFetchFailureRepository(session)
    day = date(2026, 12, 15)
    first = await repo.record_failure(day, "S9", "TimeoutError", "timeout")
    second = await repo.record_failure(
        day,
        "S9",
        "TimeoutError",
        "timeout",
        attempted_at=datetime(2026, 12, 15, 10, 0, 0),
    )
    await session.commit()
    assert first.id != second.id
    count = await session.scalar(select(func.count()).select_from(LargeShareholdingFetchFailure))
    assert count == 2
