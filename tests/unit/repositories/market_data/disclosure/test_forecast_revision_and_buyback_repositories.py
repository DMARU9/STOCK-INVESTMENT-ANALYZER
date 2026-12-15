"""ForecastRevision / BuybackDisclosure リポジトリの単体テスト（追記専用・時点整合）."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import (
    BuybackDisclosure,
    DisclosureEvent,
    ForecastRevision,
)
from app.repositories.market_data.disclosure.buyback_disclosure_repository import (
    BuybackDisclosureRepository,
)
from app.repositories.market_data.disclosure.forecast_revision_repository import (
    ForecastRevisionRepository,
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


async def _make_event(
    session: AsyncSession, source_id: str, disclosed_at: datetime, sec_code: str = "3449"
) -> DisclosureEvent:
    event = DisclosureEvent(
        sec_code=sec_code,
        disclosed_at=disclosed_at,
        title="業績予想の修正に関するお知らせ",
        source="yanoshin",
        source_id=source_id,
    )
    session.add(event)
    await session.flush()
    return event


def _revision(event_id: int, disclosed_at: datetime, revised_sales: int) -> ForecastRevision:
    return ForecastRevision(
        disclosure_event_id=event_id,
        sec_code="3449",
        disclosed_at=disclosed_at,
        consolidated=True,
        accounting_standard="J-GAAP",
        revised_net_sales=revised_sales,
        extract_version="1",
    )


def _buyback(event_id: int, disclosed_at: datetime, kind: str, shares: int) -> BuybackDisclosure:
    return BuybackDisclosure(
        disclosure_event_id=event_id,
        sec_code="4666",
        disclosed_at=disclosed_at,
        category="buyback_decision" if kind == "decision" else "buyback_status",
        kind=kind,
        authorized_shares=shares if kind == "decision" else None,
        cumulative_shares=shares if kind != "decision" else None,
        extract_version="1",
    )


@pytest.mark.asyncio
async def test_forecast_append_only_update_delete_forbidden(session: AsyncSession) -> None:
    """追記専用: update/delete は RuntimeError になる."""
    repo = ForecastRevisionRepository(session)
    with pytest.raises(RuntimeError):
        await repo.update(1, {"revised_net_sales": 1})
    with pytest.raises(RuntimeError):
        await repo.delete(1)


@pytest.mark.asyncio
async def test_buyback_append_only_update_delete_forbidden(session: AsyncSession) -> None:
    """追記専用: update/delete は RuntimeError になる."""
    repo = BuybackDisclosureRepository(session)
    with pytest.raises(RuntimeError):
        await repo.update(1, {"authorized_shares": 1})
    with pytest.raises(RuntimeError):
        await repo.delete(1)


@pytest.mark.asyncio
async def test_forecast_correction_inserts_new_row_without_overwriting(
    session: AsyncSession,
) -> None:
    """時点整合: 訂正は旧行を上書きせず新行を追加する（回帰テスト）."""
    t0 = datetime(2026, 12, 15, 15, 0)
    ev1 = await _make_event(session, "rev-1", t0)
    ev2 = await _make_event(session, "rev-2", t0 + timedelta(hours=1))
    await session.commit()

    repo = ForecastRevisionRepository(session)
    await repo.insert_ignoring_duplicates([_revision(ev1.id, t0, 100)])
    await session.commit()
    await repo.insert_ignoring_duplicates([_revision(ev2.id, t0 + timedelta(hours=1), 200)])
    await session.commit()

    rows = await repo.list_by_sec_code("3449")
    assert len(rows) == 2
    by_event = {r.disclosure_event_id: r for r in rows}
    assert by_event[ev1.id].revised_net_sales == 100
    assert by_event[ev2.id].revised_net_sales == 200

    # as-of: 訂正前は旧値、訂正後は訂正値が返る
    before = await repo.get_asof("3449", consolidated=True, as_of=t0 + timedelta(minutes=30))
    after = await repo.get_asof("3449", consolidated=True, as_of=t0 + timedelta(hours=2))
    assert before is not None and before.revised_net_sales == 100
    assert after is not None and after.revised_net_sales == 200


@pytest.mark.asyncio
async def test_forecast_duplicate_insert_is_ignored_not_overwritten(
    session: AsyncSession,
) -> None:
    """同一 (event, version) の再投入は重複として排除され上書きしない."""
    t0 = datetime(2026, 12, 15, 15, 0)
    ev = await _make_event(session, "rev-dup", t0)
    await session.commit()

    repo = ForecastRevisionRepository(session)
    await repo.insert_ignoring_duplicates([_revision(ev.id, t0, 100)])
    await session.commit()
    # 同じ event_id + version で値を変えて再投入しても保持される
    inserted = await repo.insert_ignoring_duplicates([_revision(ev.id, t0, 999)])
    await session.commit()
    assert inserted == []

    count = (
        await session.execute(select(func.count()).select_from(ForecastRevision))
    ).scalar_one()
    assert count == 1
    existing = await repo.find_by_event_and_version(ev.id, "1")
    assert existing is not None and existing.revised_net_sales == 100


@pytest.mark.asyncio
async def test_buyback_decision_then_status_append_only(session: AsyncSession) -> None:
    """枠決定→取得状況は別行として追記され、as-of で両方引ける."""
    t0 = datetime(2026, 12, 15, 15, 0)
    ev1 = await _make_event(session, "bb-1", t0, sec_code="4666")
    ev2 = await _make_event(session, "bb-2", t0 + timedelta(days=30), sec_code="4666")
    await session.commit()

    repo = BuybackDisclosureRepository(session)
    await repo.insert_ignoring_duplicates([_buyback(ev1.id, t0, "decision", 7_000_000)])
    await session.commit()
    await repo.insert_ignoring_duplicates(
        [_buyback(ev2.id, t0 + timedelta(days=30), "status", 1_000_000)]
    )
    await session.commit()

    rows = await repo.list_by_sec_code("4666")
    assert len(rows) == 2
    kinds = {r.kind for r in rows}
    assert kinds == {"decision", "status"}

    # 枠決定は as-of で引ける（status 側に枠が無くても決定レコードが返る）
    decision = await repo.get_latest_decision_asof(
        "4666", as_of=t0 + timedelta(days=31)
    )
    assert decision is not None and decision.authorized_shares == 7_000_000
    # 決定前の時点では引けない
    early = await repo.get_latest_decision_asof(
        "4666", as_of=t0 - timedelta(days=1)
    )
    assert early is None

    latest = await repo.get_asof("4666", as_of=t0 + timedelta(days=31))
    assert latest is not None and latest.kind == "status"
