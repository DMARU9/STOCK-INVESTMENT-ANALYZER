"""MarginBalanceRepository / MarginBalanceDocumentRepository の単体テスト.

aiosqlite のインメモリ DB で実挙動を検証します（一意制約による
冪等性・追記専用性・as-of クエリはモックでは確認できないため）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.market_data.margin_balance import (
    BALANCE_TYPE_MARGIN_TOTAL,
    MarginBalance,
    MarginBalanceDocument,
)
from app.repositories.market_data.margin_balance import (
    MarginBalanceDocumentRepository,
    MarginBalanceRepository,
)


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite の AsyncSession を提供します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(MarginBalance.__table__.create)
        await conn.run_sync(MarginBalanceDocument.__table__.create)
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


def _record(
    target_date: date = date(2026, 12, 15),
    sec_code: str = "13010",
    balance_type: str = BALANCE_TYPE_MARGIN_TOTAL,
    revision: int = 1,
    buy_shares: int = 1000,
    published_at: datetime = datetime(2026, 12, 16, 16, 0),
    is_latest: bool = True,
) -> Dict[str, Any]:
    return {
        "target_date": target_date,
        "sec_code": sec_code,
        "isin_code": "JP3257200000",
        "balance_type": balance_type,
        "margin_buy_shares": buy_shares,
        "margin_buy_value": buy_shares * 100,
        "margin_sell_shares": 10,
        "margin_sell_value": 1000,
        "published_at": published_at,
        "fetched_at": datetime(2026, 12, 16, 17, 0),
        "source": "jpx",
        "source_url": "https://example.com/20261215_mtall.pdf",
        "raw_path": "/tmp/20261215_mtall.pdf",
        "revision": revision,
        "is_latest": is_latest,
        "extract_version": "1",
    }


@pytest.mark.asyncio
class TestInsertIgnore:
    """冪等な一括投入."""

    async def test_inserts_new_rows(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        inserted = await repo.insert_ignore([_record(), _record(sec_code="72030")])
        assert inserted == 2
        count = (
            await session.execute(select(func.count()).select_from(MarginBalance))
        ).scalar_one()
        assert count == 2

    async def test_reinsert_is_idempotent_and_keeps_original(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore([_record(buy_shares=1000)])
        # 同じ一意キーで値を変えて再投入しても、既存行は上書きされない（追記専用）
        inserted = await repo.insert_ignore([_record(buy_shares=9999)])
        await session.commit()
        assert inserted == 0
        rows = (await session.execute(select(MarginBalance))).scalars().all()
        assert len(rows) == 1
        assert rows[0].margin_buy_shares == 1000

    async def test_new_revision_is_appended(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore([_record(revision=1, buy_shares=1000)])
        inserted = await repo.insert_ignore([_record(revision=2, buy_shares=800)])
        await session.commit()
        assert inserted == 1
        rows = (await session.execute(select(MarginBalance))).scalars().all()
        assert {r.revision for r in rows} == {1, 2}


@pytest.mark.asyncio
class TestRevisions:
    """版の管理（訂正・再公表）."""

    async def test_max_revision_empty_is_zero(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        assert await repo.max_revision(date(2026, 12, 15)) == 0

    async def test_max_revision_returns_highest(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore([_record(revision=1), _record(revision=3, sec_code="72030")])
        assert await repo.max_revision(date(2026, 12, 15)) == 3
        assert await repo.max_revision(date(2026, 12, 14)) == 0

    async def test_mark_previous_not_latest(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [_record(revision=1), _record(revision=2, sec_code="72030")]
        )
        updated = await repo.mark_previous_not_latest(date(2026, 12, 15), revision=2)
        await session.commit()
        assert updated == 1
        rows = (await session.execute(select(MarginBalance))).scalars().all()
        latest = {r.sec_code: r.is_latest for r in rows}
        assert latest == {"13010": False, "72030": True}

    async def test_existing_keys(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore([_record(revision=1, buy_shares=1234)])
        keys = await repo.existing_keys(date(2026, 12, 15), revision=1)
        assert keys == {("13010", BALANCE_TYPE_MARGIN_TOTAL, 1234)}
        assert await repo.existing_keys(date(2026, 12, 15), revision=2) == set()


@pytest.mark.asyncio
class TestAsOf:
    """時点整合（published_at <= as_of）."""

    async def test_list_asof_excludes_future_publication(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(
                    target_date=date(2026, 12, 14),
                    published_at=datetime(2026, 12, 15, 16, 0),
                ),
                _record(
                    target_date=date(2026, 12, 15),
                    published_at=datetime(2026, 12, 16, 16, 0),
                ),
            ]
        )
        rows = await repo.list_asof(
            "13010",
            as_of=datetime(2026, 12, 15, 20, 0),
            balance_type=BALANCE_TYPE_MARGIN_TOTAL,
        )
        assert [r.target_date for r in rows] == [date(2026, 12, 14)]

    async def test_get_latest_asof(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(
                    target_date=date(2026, 12, 14),
                    published_at=datetime(2026, 12, 15, 16, 0),
                ),
                _record(
                    target_date=date(2026, 12, 15),
                    published_at=datetime(2026, 12, 16, 16, 0),
                ),
            ]
        )
        as_of = datetime(2026, 12, 16, 9, 0)
        latest = await repo.get_latest_asof(
            "13010", as_of=as_of, balance_type=BALANCE_TYPE_MARGIN_TOTAL
        )
        assert latest is not None
        assert latest.target_date == date(2026, 12, 14)

    async def test_correction_history_is_visible_asof(self, session: AsyncSession) -> None:
        """訂正前の時点では訂正前の値、訂正後の時点では訂正後の値が見える."""
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(
                    revision=1,
                    buy_shares=1000,
                    published_at=datetime(2026, 12, 16, 16, 0),
                    is_latest=False,
                ),
                _record(
                    revision=2,
                    buy_shares=700,
                    published_at=datetime(2026, 12, 17, 16, 0),
                    is_latest=True,
                ),
            ]
        )
        before = await repo.get_latest_asof(
            "13010",
            as_of=datetime(2026, 12, 16, 20, 0),
            balance_type=BALANCE_TYPE_MARGIN_TOTAL,
        )
        after = await repo.get_latest_asof(
            "13010",
            as_of=datetime(2026, 12, 17, 20, 0),
            balance_type=BALANCE_TYPE_MARGIN_TOTAL,
        )
        assert before is not None and before.margin_buy_shares == 1000
        assert after is not None and after.margin_buy_shares == 700

    async def test_list_on_date_asof_picks_latest_publication(
        self, session: AsyncSession
    ) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(
                    revision=1,
                    buy_shares=1000,
                    published_at=datetime(2026, 12, 16, 16, 0),
                    is_latest=False,
                ),
                _record(
                    revision=2,
                    buy_shares=700,
                    published_at=datetime(2026, 12, 17, 16, 0),
                    is_latest=True,
                ),
            ]
        )
        rows = await repo.list_on_date_asof(
            date(2026, 12, 15),
            as_of=datetime(2026, 12, 18),
            balance_type=BALANCE_TYPE_MARGIN_TOTAL,
        )
        assert len(rows) == 1
        assert rows[0].margin_buy_shares == 700
        assert rows[0].revision == 2


@pytest.mark.asyncio
class TestMiscQueries:
    """その他の読み取りクエリ."""

    async def test_distinct_target_dates_desc(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(target_date=date(2026, 12, 14)),
                _record(target_date=date(2026, 12, 15)),
                _record(target_date=date(2026, 12, 15), sec_code="72030"),
            ]
        )
        dates = await repo.distinct_target_dates()
        assert dates == [date(2026, 12, 15), date(2026, 12, 14)]
        assert await repo.distinct_target_dates(limit=1) == [date(2026, 12, 15)]

    async def test_get_latest_on_filters_latest(self, session: AsyncSession) -> None:
        repo = MarginBalanceRepository(session)
        await repo.insert_ignore(
            [
                _record(revision=1, is_latest=False),
                _record(revision=2, buy_shares=500, is_latest=True),
            ]
        )
        rows = await repo.get_latest_on(date(2026, 12, 15))
        assert len(rows) == 1
        assert rows[0].margin_buy_shares == 500


@pytest.mark.asyncio
class TestDocumentRepository:
    """取得書類（PDF）管理."""

    async def _add(self, session: AsyncSession, sha: str, revision: int = 1) -> MarginBalanceDocument:
        repo = MarginBalanceDocumentRepository(session)
        doc = await repo.add_document(
            {
                "target_date": date(2026, 12, 15),
                "revision": revision,
                "source_url": "https://example.com/20261215_mtall.pdf",
                "raw_path": "/tmp/20261215_mtall.pdf",
                "content_sha256": sha,
                "size_bytes": 100,
                "published_at": datetime(2026, 12, 16, 16, 0),
                "fetched_at": datetime(2026, 12, 16, 17, 0),
                "parsed": False,
                "parse_note": None,
            }
        )
        await session.commit()
        return doc

    async def test_get_by_sha_and_max_revision(self, session: AsyncSession) -> None:
        await self._add(session, "a" * 64, revision=1)
        await self._add(session, "b" * 64, revision=2)
        repo = MarginBalanceDocumentRepository(session)
        doc = await repo.get_by_sha("a" * 64)
        assert doc is not None and doc.revision == 1
        assert await repo.get_by_sha("c" * 64) is None
        assert await repo.max_revision(date(2026, 12, 15)) == 2

    async def test_mark_parsed_sets_flag(self, session: AsyncSession) -> None:
        doc = await self._add(session, "a" * 64)
        repo = MarginBalanceDocumentRepository(session)
        await repo.mark_parsed(
            doc.id,
            note=None,
            published_at=datetime(2026, 12, 16, 16, 0),
            fetched_at=datetime(2026, 12, 16, 18, 0),
        )
        await session.commit()
        refreshed = await repo.get_by_sha("a" * 64)
        assert refreshed is not None and refreshed.parsed is True

    async def test_mark_parsed_failure_note_keeps_unparsed(self, session: AsyncSession) -> None:
        doc = await self._add(session, "a" * 64)
        repo = MarginBalanceDocumentRepository(session)
        await repo.mark_parsed(doc.id, note="parse failed: boom")
        await session.commit()
        refreshed = await repo.get_by_sha("a" * 64)
        assert refreshed is not None and refreshed.parsed is False
        assert await repo.list_target_dates() == []

    async def test_list_target_dates_only_parsed(self, session: AsyncSession) -> None:
        doc = await self._add(session, "a" * 64)
        repo = MarginBalanceDocumentRepository(session)
        await repo.mark_parsed(doc.id, note=None)
        await session.commit()
        assert await repo.list_target_dates() == [date(2026, 12, 15)]
