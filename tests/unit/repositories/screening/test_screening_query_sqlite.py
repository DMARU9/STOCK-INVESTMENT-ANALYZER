"""Story 3.1: ScreeningResultRepository.run_page の実 SQLite 実行テスト.

最新公式値・最新価格の選択、PER/PBR の SQL 計算、条件フィルタ、
ページング前 total を実際の SQL で確認する。
"""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.market_data.edinet.edinet_balance_sheet import EdinetBalanceSheet
from app.models.market_data.edinet.edinet_document import EdinetDocument
from app.models.market_data.edinet.edinet_profit_and_loss import EdinetProfitAndLoss
from app.models.market_data.stock_master.stock_code_mapping import StockCodeMapping
from app.models.market_data.stock_master.stock_master import StockMaster
from app.models.market_data.stock_price.stock_data import Stocks1d
from app.repositories.screening.screening_result_repository import ScreeningResultRepository
from app.schemas.screening import ScreeningCondition

TABLES = [
    EdinetDocument.__table__,
    EdinetProfitAndLoss.__table__,
    EdinetBalanceSheet.__table__,
    Stocks1d.__table__,
    StockCodeMapping.__table__,
    StockMaster.__table__,
]


@pytest.mark.asyncio
async def test_run_page_end_to_end_with_sqlite():
    """実 DB で研修条件が SQL 側で適用され欠損が 0 埋めされない。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: [t.create(sync, checkfirst=True) for t in TABLES])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            doc = EdinetDocument(sec_code="1000001", doc_id="D1", submission_date=date(2025, 6, 30))
            session.add(doc)
            await session.flush()
            session.add_all(
                [
                    StockMaster(stock_code="7203.T", stock_name="トヨタ"),
                    StockCodeMapping(sec_code="1000001", stock_code="7203.T"),
                    Stocks1d(
                        symbol="7203.T",
                        timestamp=date(2025, 6, 30),
                        adj_close=2800.0,
                        close=2790.0,
                        open=2795.0,
                        high=2810.0,
                        low=2780.0,
                        volume=1000,
                    ),
                    EdinetProfitAndLoss(
                        edinet_document_id=doc.id,
                        period_end_date=date(2025, 3, 31),
                        eps=200.0,
                        roe=12.5,
                    ),
                    EdinetBalanceSheet(
                        edinet_document_id=doc.id,
                        period_end_date=date(2025, 3, 31),
                        bps=1400.0,
                    ),
                ]
            )
            await session.commit()

            repo = ScreeningResultRepository(session=session)
            rows, total = await repo.run_page(
                ScreeningCondition(per_min=10, per_max=20, pbr_min=1, roe_min=10),
                limit=100,
                offset=0,
            )
            assert total == 1
            assert rows[0]["symbol"] == "7203.T"
            assert rows[0]["name"] == "トヨタ"
            assert rows[0]["per"] == pytest.approx(14.0)
            assert rows[0]["pbr"] == pytest.approx(2.0)
            assert rows[0]["roe"] == pytest.approx(12.5)

            # 条件外れ / 欠損は 0 埋めせず一致なし。
            rows, total = await repo.run_page(ScreeningCondition(roe_min=99), limit=100, offset=0)
            assert total == 0 and rows == []
            rows, total = await repo.run_page(ScreeningCondition(per_min=100), limit=100, offset=0)
            assert total == 0 and rows == []

            # ページング前 total は limit に依存しない。
            rows, total = await repo.run_page(ScreeningCondition(), limit=1, offset=1)
            assert total == 1 and rows == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_page_applies_sort_and_stable_pagination_with_sqlite():
    """実 DB でソート方向とタイブレーカーによるページングを確認する。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: [t.create(sync, checkfirst=True) for t in TABLES])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            session.add_all(
                [StockMaster(stock_code=f"S{i}.T", stock_name=f"株{i}") for i in range(1, 4)]
            )
            for i in range(1, 4):
                doc = EdinetDocument(
                    sec_code=f"100000{i}",
                    doc_id=f"D{i}",
                    submission_date=date(2025, 6, 30),
                )
                session.add(doc)
                await session.flush()
                session.add_all(
                    [
                        StockCodeMapping(sec_code=f"100000{i}", stock_code=f"S{i}.T"),
                        Stocks1d(
                            symbol=f"S{i}.T",
                            timestamp=date(2025, 6, 30),
                            close=float(i * 100),
                            open=float(i * 100),
                            high=float(i * 100),
                            low=float(i * 100),
                            volume=1000,
                        ),
                        EdinetProfitAndLoss(
                            edinet_document_id=doc.id,
                            period_end_date=date(2025, 3, 31),
                            eps=float(i * 10),
                            roe=float(i),
                        ),
                        EdinetBalanceSheet(
                            edinet_document_id=doc.id,
                            period_end_date=date(2025, 3, 31),
                            bps=float(i * 50),
                        ),
                    ]
                )
            await session.commit()

            repo = ScreeningResultRepository(session=session)
            rows, total = await repo.run_page(
                ScreeningCondition(), limit=3, offset=0, sort_by="roe", sort_dir="desc"
            )
            assert total == 3
            assert [row["symbol"] for row in rows] == ["S3.T", "S2.T", "S1.T"]

            rows, _ = await repo.run_page(
                ScreeningCondition(), limit=3, offset=0, sort_by="symbol", sort_dir="asc"
            )
            assert [row["symbol"] for row in rows] == ["S1.T", "S2.T", "S3.T"]

            # 不正値は既定 (symbol asc) へフォールバックする。
            rows, _ = await repo.run_page(
                ScreeningCondition(),
                limit=3,
                offset=0,
                sort_by="drop_table",
                sort_dir="sideways",
            )
            assert [row["symbol"] for row in rows] == ["S1.T", "S2.T", "S3.T"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_page_uses_latest_document_and_price_and_keeps_missing_values():
    """最新提出書類・最新価格のみを採用し、欠損は 0 で埋めない。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: [t.create(sync, checkfirst=True) for t in TABLES])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            old_doc = EdinetDocument(
                sec_code="1000001", doc_id="OLD", submission_date=date(2024, 6, 30)
            )
            new_doc = EdinetDocument(
                sec_code="1000001", doc_id="NEW", submission_date=date(2025, 6, 30)
            )
            session.add_all([old_doc, new_doc])
            await session.flush()
            session.add_all(
                [
                    StockMaster(stock_code="7203.T", stock_name="トヨタ"),
                    StockCodeMapping(sec_code="1000001", stock_code="7203.T"),
                    Stocks1d(
                        symbol="7203.T",
                        timestamp=date(2024, 6, 30),
                        adj_close=1000.0,
                        close=1000.0,
                        open=1000.0,
                        high=1000.0,
                        low=1000.0,
                        volume=1,
                    ),
                    Stocks1d(
                        symbol="7203.T",
                        timestamp=date(2025, 6, 30),
                        adj_close=None,
                        close=3000.0,
                        open=3000.0,
                        high=3000.0,
                        low=3000.0,
                        volume=1,
                    ),
                    EdinetProfitAndLoss(
                        edinet_document_id=old_doc.id,
                        period_end_date=date(2024, 3, 31),
                        eps=50.0,
                        roe=1.0,
                    ),
                    EdinetProfitAndLoss(
                        edinet_document_id=new_doc.id,
                        period_end_date=date(2025, 3, 31),
                        eps=200.0,
                        roe=12.0,
                    ),
                    EdinetBalanceSheet(
                        edinet_document_id=old_doc.id,
                        period_end_date=date(2024, 3, 31),
                        bps=500.0,
                    ),
                    EdinetBalanceSheet(
                        edinet_document_id=new_doc.id,
                        period_end_date=date(2025, 3, 31),
                        bps=None,
                    ),
                ]
            )
            await session.commit()
            repo = ScreeningResultRepository(session=session)
            rows, total = await repo.run_page(ScreeningCondition(), limit=100, offset=0)
            # 最新書類・最新価格のみ → 1 行（重複なし）、adj_close 欠損は close を使用。
            assert total == 1
            assert rows[0]["price"] == pytest.approx(3000.0)
            assert rows[0]["per"] == pytest.approx(15.0)
            assert rows[0]["pbr"] is None
            assert rows[0]["roe"] == pytest.approx(12.0)

            # 欠損 PBR に条件を付けると SQL 側で除外される（0 埋めしない）。
            rows, total = await repo.run_page(ScreeningCondition(pbr_min=0.1), limit=100, offset=0)
            assert total == 0 and rows == []

            # 期間条件は「最新提出日の選択より前」に適用する。
            rows, total = await repo.run_page(
                ScreeningCondition(period_from="2024-01-01", period_to="2024-12-31"),
                limit=100,
                offset=0,
            )
            assert total == 1
            assert rows[0]["period_end_date"] == date(2024, 3, 31)
            assert rows[0]["roe"] == pytest.approx(1.0)
    finally:
        await engine.dispose()
