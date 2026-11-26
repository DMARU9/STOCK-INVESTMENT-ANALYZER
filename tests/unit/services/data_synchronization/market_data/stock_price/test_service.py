"""`StockPriceService` の単体テスト（更新版）.

このファイルは既存テストを全面的に置き換え、最新の `converter` 実装に合わせて
主要パスとエラーハンドリングを検証します.
"""

from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest

from app.exceptions.external_api import YahooFinanceError
from app.services.data_synchronization.market_data.stock_price.fetcher import StockPriceFetcher
from app.services.data_synchronization.market_data.stock_price.saver import StockPriceSaver
from app.services.data_synchronization.market_data.stock_price.service import StockPriceService


class TestStockPriceService:
    """`StockPriceService` の主要フローとエラー処理を検証する."""

    def setup_method(self):
        """Prepare mocked dependencies and the `StockPriceService` instance."""
        self.fetcher = MagicMock(spec=StockPriceFetcher)
        self.saver = MagicMock(spec=StockPriceSaver)
        # saver.session.commit/rollback は await されるため AsyncMock を用意
        session = MagicMock()
        session.commit = AsyncMock(return_value=None)
        session.rollback = AsyncMock(return_value=None)
        self.saver.session = session

        # converter と validator は挙動をテストごとに差し替える
        self.converter = MagicMock()
        self.validator = MagicMock()

        self.service = StockPriceService(
            fetcher=self.fetcher,
            saver=self.saver,
            converter=self.converter,
            validator=self.validator,
        )

    @pytest.mark.asyncio
    async def test_fetch_and_save_single_success(self):
        """Single symbol is fetched, converted and saved successfully."""
        symbol = "7203.T"
        timeframe = "1d"

        # フェッチが返す Pydantic 相当のオブジェクト（model_dump を持つ）
        rec = MagicMock()
        rec.model_dump = MagicMock(
            return_value={"symbol": symbol, "trade_date": "2024-01-01", "close": 100.0}
        )

        self.fetcher.fetch_batch = AsyncMock(return_value={symbol: [rec]})

        # converter.to_saver_records が保存可能な辞書リストを返す
        self.converter.to_saver_records = MagicMock(
            return_value=[{"symbol": symbol, "trade_date": "2024-01-01", "close": 100.0}]
        )

        # バリデータは成功とする
        self.validator.validate = MagicMock(
            return_value=MagicMock(is_valid=True, errors=[], warnings=[])
        )

        # saver が保存件数を返す
        self.saver.save_batch = AsyncMock(return_value=1)

        results = await self.service.fetch_and_save([symbol], timeframe)

        assert isinstance(results, list) and len(results) == 1
        r = results[0]
        assert r.success is True
        assert r.symbol == symbol
        assert r.records_processed == 1
        assert r.records_saved == 1

        # fetcher の呼び出しに symbols と timeframe が含まれていること
        assert self.fetcher.fetch_batch.call_count == 1
        _, kwargs = self.fetcher.fetch_batch.call_args
        assert kwargs.get("symbols") == [symbol]
        assert kwargs.get("timeframe") == timeframe

    @pytest.mark.asyncio
    async def test_fetch_and_save_no_data_returns_warning(self):
        """Empty fetch results produce a successful result with warnings."""
        symbol = "7203.T"
        timeframe = "1d"

        self.fetcher.fetch_batch = AsyncMock(return_value={symbol: []})

        results = await self.service.fetch_and_save([symbol], timeframe)
        r = results[0]

        assert r.success is True
        assert r.records_processed == 0
        assert r.records_saved == 0
        assert r.warnings and isinstance(r.warnings, list)

    @pytest.mark.asyncio
    async def test_fetch_and_save_commit_failure_marks_records_failed(self):
        """Commit failures cause previously successful records to be marked failed."""
        symbol = "7203.T"
        timeframe = "1d"

        rec = MagicMock()
        rec.model_dump = MagicMock(return_value={"symbol": symbol})
        self.fetcher.fetch_batch = AsyncMock(return_value={symbol: [rec]})

        self.converter.to_saver_records = MagicMock(return_value=[{"symbol": symbol}])
        self.validator.validate = MagicMock(
            return_value=MagicMock(is_valid=True, errors=[], warnings=[])
        )
        self.saver.save_batch = AsyncMock(return_value=1)

        # commit が例外を投げる
        self.saver.session.commit = AsyncMock(side_effect=Exception("db commit failed"))

        results = await self.service.fetch_and_save([symbol], timeframe)
        r = results[0]

        assert r.success is False
        assert r.records_saved == 0
        assert any("Commit failed" in e for e in r.errors)

    @pytest.mark.asyncio
    async def test_fetch_and_save_handles_yahoo_error(self):
        """Service returns appropriate errors when YahooFinanceError occurs."""
        symbol = "7203.T"
        timeframe = "1d"

        self.fetcher.fetch_batch = AsyncMock(side_effect=YahooFinanceError())

        results = await self.service.fetch_and_save([symbol], timeframe)
        r = results[0]

        assert r.success is False
        # fetch_batch の外側で例外が起きるとサービスは 'Batch fetch failed' を返す
        assert r.errors and (
            r.errors == ["Batch fetch failed"]
            or any("Yahoo Finance API error" in e for e in r.errors)
        )

    @pytest.mark.asyncio
    async def test_fetch_and_save_batch_fetch_failure(self):
        """When batch fetch fails, each symbol result contains 'Batch fetch failed'."""
        symbols = ["AAA.T", "BBB.T"]
        timeframe = "1d"

        self.fetcher.fetch_batch = AsyncMock(side_effect=Exception("network"))

        results = await self.service.fetch_and_save(symbols, timeframe)

        assert len(results) == 2
        for r in results:
            assert r.success is False
            assert r.errors == ["Batch fetch failed"]

    @pytest.mark.asyncio
    async def test_get_stock_data_returns_dataframe(self):
        """`get_stock_data` returns a wrapper containing a pandas DataFrame."""
        symbol = "7203.T"
        timeframe = "1d"

        rec = MagicMock()
        rec.model_dump = MagicMock(
            return_value={"symbol": symbol, "trade_date": "2024-01-01", "close": 100.0}
        )
        self.fetcher.fetch_batch = AsyncMock(return_value={symbol: [rec]})

        wrapper = await self.service.get_stock_data(symbol, timeframe)

        assert wrapper is not None
        assert wrapper.symbol == symbol
        assert wrapper.timeframe == timeframe
        assert isinstance(wrapper.data, pd.DataFrame)

    @pytest.mark.asyncio
    async def test_get_stock_data_from_db_and_delete_all(self, monkeypatch):
        """Service can read stock data from DB and delete all records for a timeframe."""

        # Fake row object similar to repository row
        class FakeRow:
            def __init__(self, symbol):
                self.symbol = symbol
                self.open = 1.0
                self.high = 2.0
                self.low = 0.5
                self.close = 1.5
                self.volume = 100
                self.adj_close = 1.4
                self.timestamp = None

        # Fake repo to be used in mapping
        class FakeRepo:
            def __init__(self, session=None):
                self._session = session

            async def get_by_symbol_and_range(self, symbol, start, end, limit, offset):
                return [FakeRow(symbol)]

            async def delete_all(self):
                return 5

        # Monkeypatch mapping in service module
        import app.services.data_synchronization.market_data.stock_price.service as svc_mod

        monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, "1d", FakeRepo)

        mock_db = MagicMock()
        mock_db.commit = AsyncMock()
        mock_db.rollback = AsyncMock()

        # call get_stock_data_from_db
        rows = await self.service.get_stock_data_from_db(
            db=mock_db, symbol="7203.T", timeframe="1d"
        )
        assert isinstance(rows, list)
        assert rows[0]["symbol"] == "7203.T"

        # call delete_all_for_timeframe
        deleted = await self.service.delete_all_for_timeframe(db=mock_db, timeframe="1d")
        assert deleted == 5
        mock_db.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_get_ohlcv_for_chart_normalizes_rows(self, monkeypatch):
        """DTO 変換が adj_close を close に統合し JST 日付化すること."""
        from datetime import datetime, timezone

        import app.services.data_synchronization.market_data.stock_price.service as svc_mod

        class Row:
            def __init__(self, timestamp, adj_close, volume):
                self.timestamp = timestamp
                self.open = 10
                self.high = 11
                self.low = 9
                self.close = 10.5
                self.adj_close = adj_close
                self.volume = volume

        rows = [
            Row(datetime(2024, 1, 3, 9, 0), None, 100),
            Row(datetime(2024, 1, 1, 23, 30, tzinfo=timezone.utc), 9.2, None),
        ]

        class FakeRepo:
            def __init__(self, session=None):
                self._session = session

            async def count_by_symbol_for_chart(self, symbol):
                return 2

            async def get_by_symbol_asc(self, *, symbol, limit, offset):
                assert limit == 100
                return rows

        monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, "1d", FakeRepo)

        resp = await self.service.get_ohlcv_for_chart(
            db=MagicMock(), symbol="7203.T", timeframe="1d", limit=10000
        )

        dumped = resp.model_dump()
        assert resp.limit == 100
        assert resp.total == 2
        # UTC 23:30 は JST で翌日 2024-01-02、adj_close が close を上書きし、
        # volume は None のまま（0 置換なし）。時刻は昇順に並ぶ。
        assert dumped["items"][0]["time"] == "2024-01-02"
        assert dumped["items"][0]["close"] == 9.2
        assert dumped["items"][0]["volume"] is None
        assert dumped["items"][1]["time"] == "2024-01-03"
        assert dumped["items"][1]["close"] == 10.5
        assert dumped["items"][1]["volume"] == 100

    @pytest.mark.asyncio
    async def test_get_ohlcv_for_chart_deduplicates_and_sorts(self, monkeypatch):
        """同日行は重複排除され、time は昇順になること."""
        from datetime import datetime

        import app.services.data_synchronization.market_data.stock_price.service as svc_mod

        class Row:
            def __init__(self, timestamp, close):
                self.timestamp = timestamp
                self.open = 1
                self.high = 2
                self.low = 0.5
                self.close = close
                self.adj_close = None
                self.volume = 1

        rows = [
            Row(datetime(2024, 1, 3, 9, 0), 3),
            Row(datetime(2024, 1, 3, 10, 0), 33),  # 同日重複
            Row(datetime(2024, 1, 1, 9, 0), 1),
        ]

        class FakeRepo:
            def __init__(self, session=None):
                self._session = session

            async def count_by_symbol_for_chart(self, symbol):
                return len(rows)

            async def get_by_symbol_asc(self, *, symbol, limit, offset):
                return rows

        monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, "1d", FakeRepo)

        resp = await self.service.get_ohlcv_for_chart(
            db=MagicMock(), symbol="7203.T", timeframe="1d"
        )
        times = [item["time"] for item in resp.model_dump()["items"]]
        assert times == ["2024-01-01", "2024-01-03"]
        assert times == sorted(set(times))

    @pytest.mark.asyncio
    async def test_get_ohlcv_for_chart_keeps_same_day_intraday_bars(self, monkeypatch):
        """intraday では同日の別時刻バーが HH:MM 付きで残ること."""
        from datetime import datetime

        import app.services.data_synchronization.market_data.stock_price.service as svc_mod

        class Row:
            def __init__(self, timestamp, close):
                self.timestamp = timestamp
                self.open = 1
                self.high = 2
                self.low = 0.5
                self.close = close
                self.adj_close = None
                self.volume = 1

        # 同一日 (2024-01-01 JST) の 09:00 と 09:30 は別バーとして残る
        rows = [
            Row(datetime(2024, 1, 1, 9, 0), 1),
            Row(datetime(2024, 1, 1, 9, 30), 2),
        ]

        class FakeRepo:
            def __init__(self, session=None):
                self._session = session

            async def count_by_symbol_for_chart(self, symbol):
                return len(rows)

            async def get_by_symbol_asc(self, *, symbol, limit, offset):
                return rows

        monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, "1m", FakeRepo)

        resp = await self.service.get_ohlcv_for_chart(
            db=MagicMock(), symbol="7203.T", timeframe="1m"
        )
        times = [item["time"] for item in resp.model_dump()["items"]]
        assert times == ["2024-01-01T09:00", "2024-01-01T09:30"]

    @pytest.mark.asyncio
    async def test_get_ohlcv_for_chart_removes_exact_duplicate_timestamps(self, monkeypatch):
        """正規化後に完全同一の時刻を持つ行のみ排除されること."""
        from datetime import datetime

        import app.services.data_synchronization.market_data.stock_price.service as svc_mod

        class Row:
            def __init__(self, timestamp, close):
                self.timestamp = timestamp
                self.open = 1
                self.high = 2
                self.low = 0.5
                self.close = close
                self.adj_close = None
                self.volume = 1

        rows = [
            Row(datetime(2024, 1, 1, 9, 0, 0), 1),
            Row(datetime(2024, 1, 1, 9, 0, 30), 99),  # 秒以下切捨てで同一 => 除外
            Row(datetime(2024, 1, 1, 9, 30, 0), 2),
        ]

        class FakeRepo:
            def __init__(self, session=None):
                self._session = session

            async def count_by_symbol_for_chart(self, symbol):
                return len(rows)

            async def get_by_symbol_asc(self, *, symbol, limit, offset):
                return rows

        monkeypatch.setitem(svc_mod.TIMEFRAME_REPOSITORY_MAP, "5m", FakeRepo)

        resp = await self.service.get_ohlcv_for_chart(
            db=MagicMock(), symbol="7203.T", timeframe="5m"
        )
        times = [item["time"] for item in resp.model_dump()["items"]]
        assert times == ["2024-01-01T09:00", "2024-01-01T09:30"]
        assert len(resp.items) <= resp.limit
        assert times == sorted(set(times))

    @pytest.mark.asyncio
    async def test_get_ohlcv_for_chart_rejects_invalid_timeframe(self):
        """不正な timeframe は FieldValidationError を投げること."""
        from app.exceptions.validation import FieldValidationError

        with pytest.raises(FieldValidationError):
            await self.service.get_ohlcv_for_chart(db=MagicMock(), symbol="7203.T", timeframe="2m")
