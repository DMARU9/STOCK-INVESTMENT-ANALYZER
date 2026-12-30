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
    """実APIレスポンス形状に合わせたモック."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.usage = IrbankUsage(used=100, limit=1000, remaining=900)

    def get_usage(self):
        return self.usage

    def get_jsf_margin_daily(self, code: str, *, period: str = "1y"):
        self.calls.append(("jsf", code))
        # 実形状: トップレベルに days[] と reverse[] / other_exchange_reverse[]
        return {
            "days": [
                {
                    "date": "2026-12-26",
                    "loan_balance": 1000,
                    "stock_loan_balance": 200,
                    "loan_new": 100,
                    "loan_repay": 50,
                    "stock_loan_new": 10,
                    "stock_loan_repay": 5,
                    "net_balance": 800,
                    "loan_balance_change": 50,
                    "stock_loan_balance_change": 5,
                    "lending_ratio": 5.0,
                },
                {
                    "date": "2026-12-25",
                    "loan_balance": 950,
                    "stock_loan_balance": 195,
                    "loan_new": 90,
                    "loan_repay": 40,
                    "stock_loan_new": 9,
                    "stock_loan_repay": 4,
                    "net_balance": 755,
                    "loan_balance_change": -10,
                    "stock_loan_balance_change": -1,
                    "lending_ratio": 4.8,
                },
            ],
            "reverse": [
                {"date": "2026-12-26", "fee_per_day": 0.1, "fee_days": 2, "fee_total": 0.2},
            ],
            "other_exchange_reverse": [
                {"date": "2026-12-26", "fee_per_day": 0.3, "fee_days": 1, "fee_total": 0.3},
            ],
        }

    def get_weekly_margin_balance(self, code: str, *, period: str = "52w"):
        self.calls.append(("weekly", code))
        # 実形状: weeks[]、接尾辞なし=分割調整後、*_reported=公表値
        return {
            "weeks": [
                {
                    "report_date": "2026-12-20",
                    # 分割調整後（接尾辞なし）
                    "buy_balance_total": 9900,
                    "buy_balance_regulated": 2970,
                    "buy_balance_general": 6930,
                    "sell_balance_total": 1980,
                    "sell_balance_regulated": 495,
                    "sell_balance_general": 1485,
                    # 公表値（*_reported）
                    "buy_balance_total_reported": 10000,
                    "buy_balance_regulated_reported": 3000,
                    "buy_balance_general_reported": 7000,
                    "sell_balance_total_reported": 2000,
                    "sell_balance_regulated_reported": 500,
                    "sell_balance_general_reported": 1500,
                    "split_adjustment_factor": 0.99,
                    "margin_ratio": 5.0,
                    "buy_balance_change": 100,
                    "sell_balance_change": -50,
                    "close_price": 2500,
                    "volume": 123456,
                    "volume_reported": 124700,
                }
            ]
        }

    def get_dividends(self, edinet_code: str, *, years=None):
        self.calls.append(("div", edinet_code))
        # 実形状: records[] + source_refs[]
        return {
            "records": [
                {
                    "fiscal_year": 2024,
                    "annual_dps": 100.0,
                    "annual_dps_adjusted": 100.0,
                    "payout_ratio": 30.5,
                    "change_type": "increase",
                    "doe": 3.2,
                    "net_asset_dividend_rate": 1.1,
                    "consecutive_dividend_increase_years": 5,
                    "source_refs": [{"doc_id": "S100TEST", "source": "edinet"}],
                },
                {
                    "fiscal_year": 2023,
                    "annual_dps": 90.0,
                    "annual_dps_adjusted": 90.0,
                    "payout_ratio": 28.0,
                    "change_type": "maintain",
                    "doe": 2.9,
                    "net_asset_dividend_rate": 1.0,
                    "consecutive_dividend_increase_years": 4,
                    "source_refs": [{"doc_id": "S100OLD", "source": "edinet"}],
                },
            ]
        }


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
    # reverse 1件 + other_exchange_reverse 1件 = 2件/銘柄 * 2銘柄
    assert fee_count == 4
    # 台帳
    ledgers = (await session.execute(select(IrbankFetchLedger).where(IrbankFetchLedger.data_kind == DATA_KIND_JSF_MARGIN))).scalars().all()
    assert len(ledgers) == 2
    assert all(l.last_status == "ok" for l in ledgers)

    # 実キー対応の検証（loan_repay->loan_return, stock_loan_* -> stock_*, lending_ratio->loan_ratio）
    rows = (await session.execute(select(JsfMarginDaily).where(JsfMarginDaily.stock_code == "7203").order_by(JsfMarginDaily.target_date.desc()))).scalars().all()
    assert len(rows) == 2
    latest = rows[0]
    assert latest.target_date == date(2026, 12, 26)
    assert latest.loan_new == 100
    assert latest.loan_return == 50
    assert latest.loan_balance == 1000
    assert latest.stock_new == 10
    assert latest.stock_return == 5
    assert latest.stock_balance == 200
    assert latest.net_balance == 800
    assert latest.loan_ratio == 5.0

    # 逆日歩は別配列から market 名付きで保存される
    fees = (await session.execute(select(JsfReverseFee).where(JsfReverseFee.stock_code == "7203").order_by(JsfReverseFee.market))).scalars().all()
    assert [(f.market, float(f.reverse_fee), f.days, float(f.total_fee)) for f in fees] == [
        ("other_exchange_reverse", 0.3, 1, 0.3),
        ("reverse", 0.1, 2, 0.2),
    ]


@pytest.mark.asyncio
async def test_weekly_margin_stored(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_WEEKLY_MARGIN])
    assert summaries[0].succeeded == 2
    rows = (await session.execute(select(WeeklyMarginBalance).order_by(WeeklyMarginBalance.stock_code))).scalars().all()
    assert len(rows) == 2
    row = rows[0]
    assert row.source == "irbank"
    assert row.published_date == date(2026, 12, 20)
    # 公表値（*_reported） -> 素の列
    assert row.margin_buy == 10000
    assert row.margin_sell == 2000
    assert row.margin_buy_institutional == 3000
    assert row.margin_sell_institutional == 500
    assert row.margin_buy_general == 7000
    assert row.margin_sell_general == 1500
    # 調整後（接尾辞なし） -> *_adjusted 列
    assert row.margin_buy_adjusted == 9900
    assert row.margin_sell_adjusted == 1980
    assert row.margin_buy_institutional_adjusted == 2970
    assert row.margin_sell_institutional_adjusted == 495
    assert row.margin_buy_general_adjusted == 6930
    assert row.margin_sell_general_adjusted == 1485


@pytest.mark.asyncio
async def test_dividend_requires_edinet_code_and_stores(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = FakeClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_DIVIDEND])
    # mapping がある 7203 のみ対象
    assert summaries[0].attempted == 1
    assert summaries[0].succeeded == 1
    rows = (await session.execute(select(DividendHistory).order_by(DividendHistory.fiscal_period.desc()))).scalars().all()
    assert len(rows) == 2
    # fiscal_year(int) -> fiscal_period 文字列化
    assert {r.fiscal_period for r in rows} == {"2024", "2023"}
    assert all(r.edinet_code == "E02144" for r in rows)
    latest = rows[0]
    # annual_dps -> annual_dividend, annual_dps_adjusted -> adjusted_dividend
    assert latest.annual_dividend == 100.0
    assert latest.adjusted_dividend == 100.0
    assert latest.payout_ratio == 30.5
    assert latest.doe == 3.2
    # consecutive_dividend_increase_years -> consecutive_increase_years
    assert latest.consecutive_increase_years == 5
    # source_refs[0].doc_id -> source_doc_id
    assert latest.source_doc_id == "S100TEST"


class EmptyDividendClient(FakeClient):
    def get_dividends(self, edinet_code: str, *, years=None):
        self.calls.append(("div", edinet_code))
        # データなし銘柄: records 空 + reason
        return {"records": [], "reason": "no_dividend_data"}


@pytest.mark.asyncio
async def test_dividend_empty_records_is_ok(session: AsyncSession) -> None:
    await _seed_stocks(session)
    client = EmptyDividendClient()
    service = IrbankSyncService(session, client=client, request_budget=10)
    summaries = await service.run(data_kinds=[DATA_KIND_DIVIDEND])
    assert summaries[0].attempted == 1
    assert summaries[0].succeeded == 1
    assert summaries[0].failed == 0
    # レコードは保存されない
    rows = (await session.execute(select(DividendHistory))).scalars().all()
    assert rows == []
    # 台帳は ok (0件) で記録される
    ledgers = (await session.execute(select(IrbankFetchLedger).where(IrbankFetchLedger.data_kind == DATA_KIND_DIVIDEND))).scalars().all()
    assert len(ledgers) == 1
    assert ledgers[0].last_status == "ok"
    assert ledgers[0].last_record_count == 0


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
