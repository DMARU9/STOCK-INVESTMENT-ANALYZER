"""
StockDataRepository単体テスト.

StockDataRepositoryのUPSERT処理とデータ取得機能をテストします。
"""

from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.exceptions.validation import FieldValidationError
from app.repositories.market_data.stock_price import (
    StockData1dRepository,
    StockData1hRepository,
    StockData1moRepository,
    StockData1mRepository,
    StockData1wkRepository,
    StockData5mRepository,
    StockData15mRepository,
    StockData30mRepository,
)


@pytest.fixture
def mock_session():
    """モジュール共通のモックDBセッション."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.execute = AsyncMock()
    return session


@pytest.fixture
def repo_1m(mock_session):
    """1分足Repositoryインスタンス（モジュール共通)."""
    return StockData1mRepository(mock_session)


@pytest.fixture
def repo_1d(mock_session):
    """日足Repositoryインスタンス（モジュール共通)."""
    return StockData1dRepository(mock_session)


class TestStockDataRepository:
    """StockDataRepository基底クラスのテスト."""

    @pytest.fixture
    def mock_session(self):
        """モックDBセッション."""
        session = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        session.execute = AsyncMock()
        return session

    @pytest.fixture
    def repo_1m(self, mock_session):
        """1分足Repositoryインスタンス."""
        return StockData1mRepository(mock_session)

    @pytest.fixture
    def repo_1d(self, mock_session):
        """日足Repositoryインスタンス."""
        return StockData1dRepository(mock_session)

    @pytest.mark.asyncio
    async def test_upsert_single_success_insert(self, repo_1m):
        """単一UPSERT（新規挿入）の成功."""
        # Arrange
        # テストデータ
        data = {
            "symbol": "7203.T",
            "timestamp": datetime(2024, 1, 1, 9, 0, 0),
            "open": 1500.0,
            "high": 1510.0,
            "low": 1495.0,
            "close": 1505.0,
            "volume": 1000,
        }

        # モック設定
        mock_result = MagicMock()
        mock_result.rowcount = 1
        mock_result.inserted_primary_key = [1]  # 挿入成功
        repo_1m.session.execute.return_value = mock_result

        # Act
        result = await repo_1m.upsert_single(data)

        # Assert
        assert result["operation"] == "upsert"
        assert result["rowcount"] == 1
        assert result["timeframe"] == "1m"
        assert result["symbol"] == "7203.T"

        # executeが呼ばれたことを確認
        repo_1m.session.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_upsert_single_success_update(self, repo_1m):
        """単一UPSERT（更新）の成功."""
        # Arrange
        # テストデータ
        data = {
            "symbol": "7203.T",
            "timestamp": datetime(2024, 1, 1, 9, 0, 0),
            "open": 1500.0,
            "high": 1510.0,
            "low": 1495.0,
            "close": 1505.0,
            "volume": 1000,
        }

        # モック設定（更新の場合）
        mock_result = MagicMock()
        mock_result.rowcount = 1
        mock_result.inserted_primary_key = None  # 更新成功
        repo_1m.session.execute.return_value = mock_result

        # Act
        result = await repo_1m.upsert_single(data)

        # Assert
        assert result["operation"] == "upsert"
        assert result["rowcount"] == 1

    @pytest.mark.asyncio
    async def test_upsert_single_missing_fields(self, repo_1m):
        """必須フィールド不足時のエラー."""
        # Arrange
        # 不完全なデータ
        data = {
            "symbol": "7203.T",
            # timestamp が不足
            "open": 1500.0,
        }

        # Act & Assert
        with pytest.raises(FieldValidationError, match="Missing required fields"):
            await repo_1m.upsert_single(data)

    @pytest.mark.asyncio
    async def test_upsert_single_empty_data(self, repo_1m):
        """空データ時のエラー."""
        # Act & Assert
        with pytest.raises(FieldValidationError, match="Data cannot be empty"):
            await repo_1m.upsert_single({})

    @pytest.mark.asyncio
    async def test_upsert_bulk_success(self, repo_1m):
        """一括UPSERTの成功."""
        # Arrange
        # テストデータ
        data_list = [
            {
                "symbol": "7203.T",
                "timestamp": datetime(2024, 1, 1, 9, 0, 0),
                "open": 1500.0,
                "high": 1510.0,
                "low": 1495.0,
                "close": 1505.0,
                "volume": 1000,
            },
            {
                "symbol": "7203.T",
                "timestamp": datetime(2024, 1, 1, 9, 1, 0),
                "open": 1505.0,
                "high": 1515.0,
                "low": 1500.0,
                "close": 1510.0,
                "volume": 1200,
            },
        ]

        # モック設定
        mock_result = MagicMock()
        # DBドライバによっては複数レコード挿入時に rowcount が正確でないため
        # None にしてリポジトリ側のフォールバック動作(len(valid_data))を検証する
        mock_result.rowcount = None
        mock_result.inserted_primary_key = [1]
        repo_1m.session.execute.return_value = mock_result

        # Act
        result = await repo_1m.upsert_bulk(data_list)

        # Assert
        assert result == 2

    @pytest.mark.asyncio
    async def test_upsert_bulk_partial_failure(self, repo_1m):
        """一括UPSERTの部分失敗."""
        # Arrange
        # テストデータ（1つは不完全）
        data_list = [
            {
                "symbol": "7203.T",
                "timestamp": datetime(2024, 1, 1, 9, 0, 0),
                "open": 1500.0,
                "high": 1510.0,
                "low": 1495.0,
                "close": 1505.0,
                "volume": 1000,
            },
            {
                "symbol": "7203.T",
                # timestamp が不足
                "open": 1505.0,
            },
        ]

        # モック設定
        mock_result = MagicMock()
        mock_result.rowcount = 1
        mock_result.inserted_primary_key = [1]
        repo_1m.session.execute.return_value = mock_result

        # Act
        result = await repo_1m.upsert_bulk(data_list)

        # Assert
        assert result == 1

    @pytest.mark.asyncio
    async def test_get_by_symbol_and_range_1m(self, repo_1m):
        """1分足データの期間指定取得."""
        # Arrange
        # モック設定
        mock_records = [MagicMock(), MagicMock()]
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_records
        repo_1m.session.execute.return_value = mock_result

        # Act
        start = datetime(2024, 1, 1, 9, 0, 0)
        end = datetime(2024, 1, 1, 15, 0, 0)
        result = await repo_1m.get_by_symbol_and_range("7203.T", start, end)

        # Assert
        assert result == mock_records
        repo_1m.session.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_by_symbol_and_range_1d(self, repo_1d):
        """日足データの期間指定取得."""
        # Arrange
        # モック設定
        mock_records = [MagicMock(), MagicMock()]
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_records
        repo_1d.session.execute.return_value = mock_result

        # Act
        start = date(2024, 1, 1)
        end = date(2024, 1, 31)
        result = await repo_1d.get_by_symbol_and_range("7203.T", start, end)

        # Assert
        assert result == mock_records
        repo_1d.session.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_by_symbol_asc_is_ascending_and_limited(self, repo_1m):
        """チャート用取得が時刻昇順で limit/offset を付けること."""
        mock_records = [MagicMock(), MagicMock()]
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_records
        repo_1m.session.execute.return_value = mock_result

        result = await repo_1m.get_by_symbol_asc(
            "7203.T", datetime(2024, 1, 1, 9, 0), datetime(2024, 1, 2, 9, 0), limit=100, offset=5
        )

        assert result == mock_records
        stmt = str(repo_1m.session.execute.call_args.args[0])
        assert "ASC" in stmt.upper()
        assert "LIMIT" in stmt.upper()

    @pytest.mark.asyncio
    async def test_count_by_symbol_for_chart(self, repo_1m):
        """チャート用件数取得が総件数を返すこと."""
        mock_result = MagicMock()
        mock_result.scalar_one.return_value = 42
        repo_1m.session.execute.return_value = mock_result

        result = await repo_1m.count_by_symbol_for_chart("7203.T")

        assert result == 42

    @pytest.mark.asyncio
    async def test_get_latest(self, repo_1m):
        """最新データの取得."""
        # Arrange
        # モック設定
        mock_records = [MagicMock()]
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_records
        repo_1m.session.execute.return_value = mock_result

        # Act
        result = await repo_1m.get_latest("7203.T", limit=5)

        # Assert
        assert result == mock_records
        repo_1m.session.execute.assert_called_once()


class TestTimeframeSpecificRepositories:
    """タイムフレーム別Repositoryのテスト."""

    @pytest.fixture
    def mock_session(self):
        """モックDBセッション."""
        return AsyncMock()

    def test_timeframe_properties(self, mock_session):
        """各Repositoryのタイムフレームプロパティ確認."""
        # Arrange
        repos = [
            (StockData1mRepository(mock_session), "1m", "timestamp"),
            (StockData5mRepository(mock_session), "5m", "timestamp"),
            (StockData15mRepository(mock_session), "15m", "timestamp"),
            (StockData30mRepository(mock_session), "30m", "timestamp"),
            (StockData1hRepository(mock_session), "1h", "timestamp"),
            # 日次/週次/月次は timestamp を使うようにモデルを変更しました
            (StockData1dRepository(mock_session), "1d", "timestamp"),
            (StockData1wkRepository(mock_session), "1wk", "timestamp"),
            (StockData1moRepository(mock_session), "1mo", "timestamp"),
        ]

        # Act & Assert
        for repo, expected_timeframe, expected_column in repos:
            assert repo.timeframe == expected_timeframe
            assert repo.time_column == expected_column

    @pytest.mark.asyncio
    async def test_get_by_symbol_and_timestamp_returns_none_when_no_result(self, repo_1m):
        """存在しないタイムスタンプ指定は None を返すことを確認する."""
        # arrange
        fake_result = MagicMock()
        fake_result.scalar_one_or_none.return_value = None
        repo_1m.session.execute.return_value = fake_result

        # act
        res = await repo_1m.get_by_symbol_and_timestamp("7203.T", datetime(2024, 1, 1, 9, 0, 0))

        # assert
        assert res is None

    @pytest.mark.asyncio
    async def test_get_by_symbol_and_date_raises_for_timestamp_based_repo(self, repo_1m):
        """日付ベース取得は timestamp ベースのリポジトリではエラーになることを確認する."""
        with pytest.raises(FieldValidationError):
            await repo_1m.get_by_symbol_and_date("7203.T", date(2024, 1, 1))

    @pytest.mark.asyncio
    async def test_delete_all_returns_rowcount(self, repo_1m):
        """delete_all が execute の rowcount を返すことを確認する."""
        fake_result = MagicMock()
        fake_result.rowcount = 5
        repo_1m.session.execute.return_value = fake_result

        res = await repo_1m.delete_all()
        assert res == 5

    @pytest.mark.asyncio
    async def test_upsert_single_raises_stockdataerror_on_execute_exception(self, repo_1m):
        """execute が例外を投げると StockDataError が送出されることを確認する."""

        async def _raise(*args, **kwargs):
            raise Exception("boom")

        repo_1m.session.execute = AsyncMock(side_effect=_raise)

        data = {
            "symbol": "7203.T",
            "timestamp": datetime(2024, 1, 1, 9, 0, 0),
            "open": 1500.0,
            "high": 1510.0,
            "low": 1495.0,
            "close": 1505.0,
        }

        from app.exceptions.database import StockDataError

        with pytest.raises(StockDataError):
            await repo_1m.upsert_single(data)
