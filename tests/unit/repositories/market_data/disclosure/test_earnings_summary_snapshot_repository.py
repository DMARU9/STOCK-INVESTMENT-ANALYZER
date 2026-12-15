"""EarningsSummarySnapshot リポジトリの単体テスト（追記専用・時点整合）."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import DisclosureEvent, EarningsSummarySnapshot
from app.repositories.market_data.disclosure.earnings_summary_snapshot_repository import (
    EarningsSummarySnapshotRepository,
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


def _snapshot(event_id: int, disclosed_at: datetime, sales: int) -> EarningsSummarySnapshot:
    return EarningsSummarySnapshot(
        disclosure_event_id=event_id,
        sec_code="7522",
        disclosed_at=disclosed_at,
        quarter="2Q",
        consolidated=True,
        accounting_standard="J-GAAP",
        net_sales=sales,
        extract_version="1",
    )


async def _make_event(
    session: AsyncSession, source_id: str, disclosed_at: datetime
) -> DisclosureEvent:
    event = DisclosureEvent(
        sec_code="7522",
        disclosed_at=disclosed_at,
        title="（訂正）決算短信",
        source="yanoshin",
        source_id=source_id,
    )
    session.add(event)
    await session.flush()
    return event


@pytest.mark.asyncio
async def test_append_only_update_delete_forbidden(session: AsyncSession) -> None:
    """追記専用: update/delete は RuntimeError になる."""
    repo = EarningsSummarySnapshotRepository(session)
    with pytest.raises(RuntimeError):
        await repo.update(1, {"net_sales": 1})
    with pytest.raises(RuntimeError):
        await repo.delete(1)


@pytest.mark.asyncio
async def test_correction_inserts_new_row_without_overwriting(session: AsyncSession) -> None:
    """時点整合: 訂正は旧行を上書きせず新行を追加する（回帰テスト）."""
    t0 = datetime(2026, 11, 13, 15, 0)
    ev1 = await _make_event(session, "ev-1", t0)
    ev2 = await _make_event(session, "ev-2", t0 + timedelta(hours=1))  # 訂正開示
    await session.commit()

    repo = EarningsSummarySnapshotRepository(session)
    await repo.insert_ignoring_duplicates([_snapshot(ev1.id, t0, 100)])
    await session.commit()
    await repo.insert_ignoring_duplicates([_snapshot(ev2.id, t0 + timedelta(hours=1), 200)])
    await session.commit()

    # 旧行は100のまま残り、訂正行は200の新行として存在する
    rows = await repo.list_by_sec_code("7522")
    assert len(rows) == 2
    by_event = {r.disclosure_event_id: r for r in rows}
    assert by_event[ev1.id].net_sales == 100
    assert by_event[ev2.id].net_sales == 200

    # as-of: 訂正前は旧値、訂正後は訂正値が返る
    before = await repo.get_asof(
        "7522", consolidated=True, quarter="2Q", as_of=t0 + timedelta(minutes=30)
    )
    after = await repo.get_asof(
        "7522", consolidated=True, quarter="2Q", as_of=t0 + timedelta(hours=2)
    )
    assert before is not None and before.net_sales == 100
    assert after is not None and after.net_sales == 200


@pytest.mark.asyncio
async def test_duplicate_event_and_version_is_skipped(session: AsyncSession) -> None:
    """同一 (event, extract_version) の再投入は重複として排除される."""
    t0 = datetime(2026, 11, 13, 15, 0)
    ev = await _make_event(session, "ev-dup", t0)
    await session.commit()

    repo = EarningsSummarySnapshotRepository(session)
    inserted1 = await repo.insert_ignoring_duplicates([_snapshot(ev.id, t0, 100)])
    await session.commit()
    inserted2 = await repo.insert_ignoring_duplicates([_snapshot(ev.id, t0, 999)])
    await session.commit()

    assert len(inserted1) == 1
    assert len(inserted2) == 0
    rows = await repo.list_by_sec_code("7522")
    assert len(rows) == 1
    assert rows[0].net_sales == 100
