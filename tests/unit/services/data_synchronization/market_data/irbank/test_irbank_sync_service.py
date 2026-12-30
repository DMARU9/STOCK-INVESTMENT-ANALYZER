"""IrbankSyncService のテスト（モックAPI・インメモリSQLite）."""

from __future__ import annotations

from datetime import date, datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.irbank import (
    DividendHistory,
    IrbankFetchLedger,
    JsfMarginDaily,
    JsfReverseFee,
    WeeklyMarginBalance,
)
from app.models.market_data.stock_master.stock_code_mapping import StockCodeMapping
from app.models.market_data.stock_master.stock_master import IS_ACTIVE, StockMaster
from app.services.data_synchronization.market_data.irbank.irbank_client import (
    IrbankRateLimitError,
    IrbankUsage,
)
from app.services.data_synchronization.market_data.irbank.irbank_sync_service import (
    DATA_KIND_DIVIDEND,
    DATA_KIND_JSF_MARGIN,
    DATA_KIND_WEEKLY_MARGIN,
    IrbankSyncService,
)


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.usage = IrbankUsage(used=100, limit=1000, remaining=900)

    def get_usage(self):
        return self.usage

    def get_jsf_margin_daily(self, code: str, *, period: str = "1y"):
        self.calls.append(("jsf", code))
        return [
            {
                "date": "2026-12-26",
                "loan_new": 100,
                "loan_return": 50,
                "loan_balance": 1000,
                "stock_new": 10,
                "stock_return": 5,
                "stock_balance": 200,
                "net_balance": 800,
                "loan_ratio": 5.0,
                "reverse_fee": 0.1,
                "days": 2,
                "total_fee": 0.2,
            },
            {
                "date": "2026-12-25",
                "loan_new": 90,
                "loan_return": 40,
                "loan_balance": 950,
                "stock_new": 9,
                "stock_return": 4,
                "stock_balance": 195,
                "net_balance": 755,
                "loan_ratio": 4.8,
            },
        ]

    def get_weekly_margin_balance(self, code: str, *, period: str = "52w"):
        self.calls.append(("weekly", code))
        return [
            {
                "published_date": "2026-12-20",
                "margin_buy": 10000,
                "margin_sell": 2000,
                "margin_buy_institutional": 3000,
                "margin_sell_institutional": 500,
                "margin_buy_general": 7000,
                "margin_sell_general": 1500,
                "margin_buy_adjusted": 9900,
                "margin_sell_adjusted": 1980,
            }
        ]

    def get_dividends(self, edinet_code: str, *, years=None):
        self.calls.append(("div", edinet_code))
        return [
            {
                "fiscal_period": "2024/03",
                "fiscal_year_end": "2024-03-31",
                "annual_dividend": 100.0,
                "adjusted_dividend": 100.0,
                "payout_ratio": 30.5,
                "doe": 3.2,
                "consecutive_increase_years": 5,
                "source_doc_id": "S100TEST",
            },
            {
                "fiscal_period": "2023/03",
                "annual_dividend": 90.0,
            },
        ]


async def _seed_stocks(session: AsyncSession) -> None:
    session.add_all(
        [
            StockMaster(stock_code="7203", stock_name="トヨタ", is_active=IS_ACTIVE),
            StockMaster(stock_code="6758", stock_name="ソニー", is_active=IS_ACTIVE),
            StockMaster(stock_code="9999", stock_name="非上場扱い", is_active=0),
        ]
    )
    session.add(StockCodeMapping(stock_code="7203", sec_code="E02144"))
    # 6758 は mapping なし（配当対象外になることを確認）
    await session.commit()


@pytest.mark.asyncio
async def test_jsf_rotation_and_idempotent(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=10)

    summaries = await service.run(data_kinds=[DATA_KIND_JSF_MARGIN])
    assert summaries[0].succeeded == 2  # active 2銘柄
    # 再実行しても重複しない
    summaries2 = await service.run(data_kinds=[DATA_KIND_JSF_MARGIN])
    assert summaries2[0].attempted == 2  # 再取得はする（ローテーション上は古い順で再対象）
    # ただし行は重複しない
    count = (await session.execute(select(func.count()).select_from(JsfMarginDaily))).scalar_one()
    assert count == 4  # 2銘柄 * 2日
    fee_count = (await session.execute(select(func.count()).select_from(JsfReverseFee))).scalar_one()
    assert fee_count == 2  # reverse_fee があるのは1日分 * 2銘柄
    # 台帳
    ledgers = (await session.execute(select(IrbankFetchLedger).where(IrbankFetchLedger.data_kind == DATA_KIND_JSF_MARGIN))).scalars().all()
    assert len(ledgers) == 2
    assert all(l.last_status == "ok" for l in ledgers)


@pytest.mark.asyncio
async def test_weekly_margin_stored(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_WEEKLY_MARGIN])
    assert summaries[0].succeeded == 2
    rows = (await session.execute(select(WeeklyMarginBalance))).scalars().all()
    assert len(rows) == 2
    assert rows[0].source == "irbank"
    assert rows[0].margin_buy == 10000


@pytest.mark.asyncio
async def test_dividend_requires_edinet_code_and_stores(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_DIVIDEND])
    # mapping がある 7203 のみ対象
    assert summaries[0].attempted == 1
    assert summaries[0].succeeded == 1
    rows = (await session.execute(select(DividendHistory))).scalars().all()
    assert len(rows) == 2
    assert {r.fiscal_period for r in rows} == {"2024/03", "2023/03"}
    assert all(r.edinet_code == "E02144" for r in rows)


@pytest.mark.asyncio
async def test_budget_limits_requests(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=1)
    summaries = await service.run(data_kinds=[DATA_KIND_JSF_MARGIN])
    assert summaries[0].attempted == 1
    assert len(client.calls) == 1


class RateLimitClient(FakeClient):
    def get_jsf_margin_daily(self, code: str, *, period: str = "1y"):
        self.calls.append(("jsf", code))
        raise IrbankRateLimitError("rate limited", status_code=429)


@pytest.mark.asyncio
async def test_rate_limit_stops_and_records_ledger(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = RateLimitClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_JSF_MARGIN, DATA_KIND_WEEKLY_MARGIN])

    assert summaries[0].rate_limited is True
    assert summaries[0].attempted == 1
    # 後続 kind は打ち切り
    assert summaries[1].notes == ["stopped_due_to_rate_limit"]
    # 台帳に rate_limited が残る
    ledgers = (await session.execute(select(IrbankFetchLedger))).scalars().all()
    assert len(ledgers) == 1
    assert ledgers[0].last_status == "rate_limited"


class UsageLimitClient(FakeClient):
    def get_usage(self):
        return IrbankUsage(used=950, limit=1000, remaining=50)


@pytest.mark.asyncio
async def test_usage_remaining_reduces_budget(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = UsageLimitClient()
    # budget 800 だが remaining 50 - reserve 200 => 0
    service = IrbankSyncService(session, client=client, request_budget=800, reserve_requests=200)
    summaries = await service.run(data_kinds=[DATA_KIND_JSF_MARGIN])
    assert summaries[0].attempted == 0
    assert summaries[0].notes == ["budget_exhausted_before_start"]
