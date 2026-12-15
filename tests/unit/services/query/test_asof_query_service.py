"""AsOfQueryService の単体テスト（未来情報が漏れないことの検証）.

各テーブルに「初回開示」と「訂正開示」を投入し、訂正前の時点では旧値、
訂正後の時点では訂正値が返ること、および未来の行が一切返らないことを
検証します。
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import (
    BuybackDisclosure,
    DisclosureEvent,
    EarningsSummarySnapshot,
    ForecastRevision,
    LargeShareholdingEvent,
)
from app.models.market_data.stock_master import (
    MarketCategoryMaster,
    ScaleMaster,
    Sector17Master,
    Sector33Master,
    StockMasterHistory,
)
from app.services.query.asof_query_service import AsOfQueryService

SEC = "7203"
OTHER_SEC = "9999"

T1 = datetime(2025, 5, 12, 15, 0)  # 初回開示
T_CORRECTION = datetime(2025, 5, 20, 15, 0)  # 訂正開示
T_BEFORE = datetime(2025, 5, 11, 0, 0)  # 初回開示前
T_BETWEEN = datetime(2025, 5, 15, 0, 0)  # 初回後・訂正前
T_AFTER = datetime(2025, 5, 21, 0, 0)  # 訂正後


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


@pytest_asyncio.fixture
async def svc(session: AsyncSession) -> AsOfQueryService:
    """テストデータを投入した AsOfQueryService を返します."""
    # --- マスタ（名称参照用） ---
    session.add_all(
        [
            MarketCategoryMaster(code="prime", name="プライム市場"),
            Sector33Master(code="0050", name="自動車・輸送機"),
            Sector17Master(code="10", name="自動車・輸送機関係"),
            ScaleMaster(code="large", name="大型株"),
        ]
    )
    await session.flush()

    # --- 開示イベント（初回 + 訂正） ---
    ev1 = DisclosureEvent(
        sec_code=SEC, disclosed_at=T1, title="決算短信",
        category="earnings", source="yanoshin", source_id="ev-1",
    )
    ev2 = DisclosureEvent(
        sec_code=SEC, disclosed_at=T_CORRECTION, title="（訂正）決算短信",
        category="earnings", source="yanoshin", source_id="ev-2",
    )
    ev_other = DisclosureEvent(
        sec_code=OTHER_SEC, disclosed_at=T1, title="他社の決算短信",
        category="earnings", source="yanoshin", source_id="ev-other",
    )
    session.add_all([ev1, ev2, ev_other])
    await session.flush()

    # --- 決算短信（売上 100 → 訂正後 120） ---
    session.add_all(
        [
            EarningsSummarySnapshot(
                disclosure_event_id=ev1.id, sec_code=SEC, disclosed_at=T1,
                quarter="FY", consolidated=True, accounting_standard="J-GAAP",
                net_sales=100, extract_version="1",
            ),
            EarningsSummarySnapshot(
                disclosure_event_id=ev2.id, sec_code=SEC, disclosed_at=T_CORRECTION,
                quarter="FY", consolidated=True, accounting_standard="J-GAAP",
                net_sales=120, extract_version="1",
            ),
        ]
    )

    # --- 業績修正（修正後売上 200 → 訂正後 220） ---
    session.add_all(
        [
            ForecastRevision(
                disclosure_event_id=ev1.id, sec_code=SEC, disclosed_at=T1,
                consolidated=True, accounting_standard="J-GAAP",
                revised_net_sales=200, extract_version="1",
            ),
            ForecastRevision(
                disclosure_event_id=ev2.id, sec_code=SEC, disclosed_at=T_CORRECTION,
                consolidated=True, accounting_standard="J-GAAP",
                revised_net_sales=220, extract_version="1",
            ),
        ]
    )

    # --- 自己株式（取得枠 1000万 → 訂正後 1500万、kind=decision） ---
    session.add_all(
        [
            BuybackDisclosure(
                disclosure_event_id=ev1.id, sec_code=SEC, disclosed_at=T1,
                category="buyback_decision", kind="decision",
                authorized_amount_yen=10_000_000, extract_version="1",
            ),
            BuybackDisclosure(
                disclosure_event_id=ev2.id, sec_code=SEC, disclosed_at=T_CORRECTION,
                category="buyback_decision", kind="decision",
                authorized_amount_yen=15_000_000, extract_version="1",
            ),
        ]
    )

    # --- 大量保有（保有割合 5.0% → 訂正後 6.0%） ---
    session.add_all(
        [
            LargeShareholdingEvent(
                doc_id="doc-1", doc_type_code="350", sec_code=SEC,
                submitted_at=T1, obligation_date=date(2025, 5, 10),
                filer_name="テストファンド", holding_ratio=0.05,
                report_kind="initial", is_new=True, extract_version="1",
            ),
            LargeShareholdingEvent(
                doc_id="doc-2", doc_type_code="360", sec_code=SEC,
                submitted_at=T_CORRECTION, obligation_date=date(2025, 5, 10),
                filer_name="テストファンド", holding_ratio=0.06,
                report_kind="correction", is_new=False,
                parent_doc_id="doc-1", extract_version="1",
            ),
            LargeShareholdingEvent(
                doc_id="doc-3", doc_type_code="350", sec_code=SEC,
                submitted_at=T_CORRECTION, obligation_date=date(2025, 5, 18),
                filer_name="別ファンド", holding_ratio=0.07,
                report_kind="initial", is_new=True, extract_version="1",
            ),
        ]
    )

    # --- 銘柄マスタ履歴（上場中 → 廃止遷移） ---
    session.add_all(
        [
            StockMasterHistory(
                stock_code=SEC, stock_name="テスト自動車",
                market_category_id=1, sector_33_id=1, sector_17_id=1, scale_id=1,
                is_active=1,
                valid_from=date(2025, 1, 1), valid_to=date(2025, 6, 1),
            ),
            StockMasterHistory(
                stock_code=SEC, stock_name="テスト自動車",
                market_category_id=1, sector_33_id=1, sector_17_id=1, scale_id=1,
                is_active=0,
                valid_from=date(2025, 6, 1), valid_to=None,
            ),
            StockMasterHistory(
                stock_code=OTHER_SEC, stock_name="継続銘柄",
                is_active=1,
                valid_from=date(2025, 1, 1), valid_to=None,
            ),
        ]
    )
    await session.flush()
    return AsOfQueryService(session)


# ----------------------------------------------------------------------
# 開示イベント
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disclosure_events_no_future_leak(svc: AsOfQueryService) -> None:
    """訂正前の時点では訂正行が含まれず、未来の行は一切返らない."""
    before = await svc.list_disclosure_events_asof(SEC, as_of=T_BEFORE)
    between = await svc.list_disclosure_events_asof(SEC, as_of=T_BETWEEN)
    after = await svc.list_disclosure_events_asof(SEC, as_of=T_AFTER)

    assert before == []
    assert [e.source_id for e in between] == ["ev-1"]
    assert {e.source_id for e in after} == {"ev-1", "ev-2"}
    assert all(e.disclosed_at <= T_AFTER for e in after)

    latest_between = await svc.get_latest_disclosure_event_asof(SEC, as_of=T_BETWEEN)
    latest_after = await svc.get_latest_disclosure_event_asof(SEC, as_of=T_AFTER)
    assert latest_between is not None and latest_between.source_id == "ev-1"
    assert latest_after is not None and latest_after.source_id == "ev-2"

    # カテゴリ絞り込み + 他銘柄は混ざらない
    filtered = await svc.list_disclosure_events_asof(
        SEC, as_of=T_AFTER, category="forecast_revision"
    )
    assert filtered == []
    other = await svc.list_disclosure_events_asof(OTHER_SEC, as_of=T_AFTER)
    assert [e.source_id for e in other] == ["ev-other"]


# ----------------------------------------------------------------------
# 決算短信
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_earnings_summary_correction_asof(svc: AsOfQueryService) -> None:
    """訂正前は旧値、訂正後は訂正値が返る."""
    before = await svc.get_earnings_summary_asof(
        SEC, consolidated=True, quarter="FY", as_of=T_BEFORE
    )
    between = await svc.get_earnings_summary_asof(
        SEC, consolidated=True, quarter="FY", as_of=T_BETWEEN
    )
    after = await svc.get_earnings_summary_asof(
        SEC, consolidated=True, quarter="FY", as_of=T_AFTER
    )
    assert before is None
    assert between is not None and between.net_sales == 100
    assert after is not None and after.net_sales == 120

    lst_between = await svc.list_earnings_summaries_asof(SEC, as_of=T_BETWEEN)
    lst_after = await svc.list_earnings_summaries_asof(SEC, as_of=T_AFTER)
    assert [s.net_sales for s in lst_between] == [100]
    assert [s.net_sales for s in lst_after] == [120, 100]
    assert all(s.disclosed_at <= T_AFTER for s in lst_after)


# ----------------------------------------------------------------------
# 業績修正
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forecast_revision_correction_asof(svc: AsOfQueryService) -> None:
    """訂正前は旧値、訂正後は訂正値が返る."""
    between = await svc.get_forecast_revision_asof(
        SEC, consolidated=True, as_of=T_BETWEEN
    )
    after = await svc.get_forecast_revision_asof(
        SEC, consolidated=True, as_of=T_AFTER
    )
    assert between is not None and between.revised_net_sales == 200
    assert after is not None and after.revised_net_sales == 220

    lst = await svc.list_forecast_revisions_asof(SEC, as_of=T_BETWEEN)
    assert [r.revised_net_sales for r in lst] == [200]


# ----------------------------------------------------------------------
# 自己株式
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_buyback_correction_asof(svc: AsOfQueryService) -> None:
    """訂正前は旧値、訂正後は訂正値が返る。decision 絞り込みも時点整合."""
    between = await svc.get_buyback_asof(SEC, as_of=T_BETWEEN)
    after = await svc.get_buyback_asof(SEC, as_of=T_AFTER)
    assert between is not None and between.authorized_amount_yen == 10_000_000
    assert after is not None and after.authorized_amount_yen == 15_000_000

    dec_between = await svc.get_latest_buyback_decision_asof(SEC, as_of=T_BETWEEN)
    dec_after = await svc.get_latest_buyback_decision_asof(SEC, as_of=T_AFTER)
    assert dec_between is not None and dec_between.authorized_amount_yen == 10_000_000
    assert dec_after is not None and dec_after.authorized_amount_yen == 15_000_000

    lst = await svc.list_buybacks_asof(SEC, as_of=T_BETWEEN, kind="status")
    assert lst == []


# ----------------------------------------------------------------------
# 大量保有
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_large_shareholding_correction_asof(svc: AsOfQueryService) -> None:
    """訂正提出前は旧値、訂正後は訂正値が返る。提出者ごとの最新も時点整合."""
    between = await svc.get_large_shareholding_asof(SEC, as_of=T_BETWEEN)
    after = await svc.get_large_shareholding_asof(SEC, as_of=T_AFTER)
    assert between is not None and between.holding_ratio == 0.05
    assert after is not None and after.doc_id in {"doc-2", "doc-3"}

    by_filer_between = await svc.list_latest_large_shareholdings_by_filer_asof(
        SEC, as_of=T_BETWEEN
    )
    by_filer_after = await svc.list_latest_large_shareholdings_by_filer_asof(
        SEC, as_of=T_AFTER
    )
    assert {r.filer_name: r.holding_ratio for r in by_filer_between} == {
        "テストファンド": 0.05
    }
    assert {r.filer_name: r.holding_ratio for r in by_filer_after} == {
        "テストファンド": 0.06,
        "別ファンド": 0.07,
    }
    assert all(r.submitted_at <= T_AFTER for r in by_filer_after)


# ----------------------------------------------------------------------
# 銘柄マスタ（過去時点ユニバース）
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stock_universe_asof(svc: AsOfQueryService) -> None:
    """上場中だった時点では含まれ、廃止後（active_only）は含まれない（未来参照なし）."""
    during = await svc.list_universe_asof(as_of=date(2025, 3, 1))
    after_delist = await svc.list_universe_asof(as_of=date(2025, 7, 1))
    after_incl_inactive = await svc.list_universe_asof(
        as_of=date(2025, 7, 1), active_only=False
    )

    assert {s.stock_code for s in during.stocks} == {SEC, OTHER_SEC}
    assert {s.stock_code for s in after_delist.stocks} == {OTHER_SEC}
    assert {s.stock_code for s in after_incl_inactive.stocks} == {SEC, OTHER_SEC}

    # 名称参照（現在のマスタから引く。参照可能な分のみ）
    assert during.market_category_names.get(1) == "プライム市場"
    assert during.sector_33_names.get(1) == "自動車・輸送機"
    assert during.scale_names.get(1) == "大型株"

    # 個別銘柄の時点取得
    stock_during = await svc.get_stock_asof(SEC, as_of=date(2025, 3, 1))
    stock_after = await svc.get_stock_asof(SEC, as_of=date(2025, 7, 1))
    assert stock_during is not None and stock_during.is_active == 1
    assert stock_after is not None and stock_after.is_active == 0

    codes = await svc.list_stock_codes_asof(as_of=date(2025, 3, 1))
    assert codes == [SEC, OTHER_SEC] or set(codes) == {SEC, OTHER_SEC}


# ----------------------------------------------------------------------
# 横断スナップショット
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_snapshot_asof_no_future_leak(svc: AsOfQueryService) -> None:
    """横断スナップショットでも未来の行は一切含まれない."""
    snap_between = await svc.get_snapshot_asof(SEC, as_of=T_BETWEEN)
    snap_after = await svc.get_snapshot_asof(SEC, as_of=T_AFTER)

    assert [e.source_id for e in snap_between.disclosure_events] == ["ev-1"]
    assert [s.net_sales for s in snap_between.earnings_summaries] == [100]
    assert [r.revised_net_sales for r in snap_between.forecast_revisions] == [200]
    assert [b.authorized_amount_yen for b in snap_between.buybacks] == [10_000_000]
    assert [h.holding_ratio for h in snap_between.large_shareholdings] == [0.05]

    assert {s.net_sales for s in snap_after.earnings_summaries} == {100, 120}
    assert all(e.disclosed_at <= T_AFTER for e in snap_after.disclosure_events)
    assert all(s.disclosed_at <= T_AFTER for s in snap_after.earnings_summaries)
    assert all(r.disclosed_at <= T_AFTER for r in snap_after.forecast_revisions)
    assert all(b.disclosed_at <= T_AFTER for b in snap_after.buybacks)
    assert all(h.submitted_at <= T_AFTER for h in snap_after.large_shareholdings)
