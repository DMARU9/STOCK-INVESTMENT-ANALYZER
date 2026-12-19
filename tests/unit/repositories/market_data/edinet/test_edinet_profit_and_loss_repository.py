"""`EdinetProfitAndLossRepository` の単体テスト集.

非同期セッションをモック化して DB に接続せずに振る舞いを検証します.
"""

from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.edinet import EdinetProfitAndLoss
from app.repositories.market_data.edinet.edinet_profit_and_loss_repository import (
    EdinetProfitAndLossRepository,
)


@pytest.fixture
def mock_session():
    """AsyncSession のモックフィクスチャを返します."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def repository(mock_session):
    """`EdinetProfitAndLossRepository` のインスタンスフィクスチャを返します."""
    return EdinetProfitAndLossRepository(mock_session)


def make_model(**kwargs):
    """テスト用の `EdinetProfitAndLoss` モデルインスタンスを作成します."""
    return EdinetProfitAndLoss(**kwargs)


@pytest.mark.asyncio
async def test_crud_basic_operations(repository, mock_session):
    """基本的な CRUD 処理の振る舞いを検証します."""
    # create は BaseRepository 側で flush を呼ぶだけなので、session.flush をモック
    mock_session.flush = AsyncMock()

    data = {
        "edinet_document_id": 1,
        "period_end_date": date(2025, 3, 31),
        "fiscal_year": 2024,
        "operating_income": 1500.0,
        "eps": 120.5,
    }

    created = await repository.create(data)

    assert isinstance(created, EdinetProfitAndLoss)
    assert created.edinet_document_id == 1
    assert created.operating_income == 1500.0
    assert created.eps == 120.5
    mock_session.flush.assert_called_once()


@pytest.mark.asyncio
async def test_find_latest_by_sec_code(repository, mock_session):
    """`find_latest_by_sec_code` の振る舞いを検証します."""
    # Mock result with scalar_one_or_none method
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = make_model(
        edinet_document_id=1,
        period_end_date=date(2025, 3, 31),
        operating_income=1500.0,
        eps=120.5,
    )

    mock_session.execute.return_value = mock_result

    result = await repository.find_latest_by_sec_code("7203")

    assert result is not None
    assert result.edinet_document_id == 1
    assert result.operating_income == 1500.0
    mock_session.execute.assert_called_once()


@pytest.mark.asyncio
async def test_find_by_period(repository, mock_session):
    """`find_by_period` の振る舞いを検証します."""
    # Mock result
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = make_model(
        edinet_document_id=1,
        period_end_date=date(2025, 3, 31),
        eps=120.5,
    )

    mock_session.execute.return_value = mock_result

    result = await repository.find_by_period("7203", date(2025, 3, 31))

    assert result is not None
    assert result.edinet_document_id == 1
    assert result.eps == 120.5
    mock_session.execute.assert_called_once()


@pytest.mark.asyncio
async def test_find_by_edinet_document_id(repository, mock_session):
    """EdinetDocumentIDで損益レコードを検索する振る舞いを検証します."""
    # Mock result with scalars().all()
    mock_result = MagicMock()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = [
        make_model(
            edinet_document_id=1, period_end_date=date(2025, 3, 31), operating_income=1500.0
        ),
        make_model(
            edinet_document_id=1, period_end_date=date(2025, 2, 28), operating_income=1400.0
        ),
    ]
    mock_result.scalars.return_value = mock_scalars

    mock_session.execute.return_value = mock_result

    result = await repository.find_by_edinet_document_id(1)

    assert len(result) == 2
    assert all(r.edinet_document_id == 1 for r in result)
    mock_session.execute.assert_called_once()


@pytest.mark.asyncio
async def test_upsert_success(repository, mock_session):
    """`upsert` の成功ケースを検証します."""
    # Setup mocks for upsert (PR10: RETURNINGなし)
    mock_session.flush = AsyncMock()

    # PR10: RETURNING を使わず execute->flush->再取得する
    expected = make_model(
        edinet_document_id=1,
        period_end_date=date(2025, 3, 31),
        operating_income=1500.0,
        eps=120.5,
    )
    mock_session.execute = AsyncMock(return_value=MagicMock())
    # 1回目=upsert, 2回目=再取得
    _first = MagicMock()
    _second = MagicMock()
    _second.scalar_one_or_none.return_value = expected
    mock_session.execute.side_effect = [_first, _second]

    data = {
        "edinet_document_id": 1,
        "period_end_date": date(2025, 3, 31),
        "operating_income": 1500.0,
        "eps": 120.5,
    }

    result = await repository.upsert(data)

    assert result is not None
    assert result.edinet_document_id == 1
    assert result.operating_income == 1500.0
    assert mock_session.execute.await_count == 2
    mock_session.flush.assert_called_once()


@pytest.mark.asyncio
async def test_upsert_empty_data_raises_error(repository):
    """`upsert` で空データの場合にエラーが発生することを検証します."""
    with pytest.raises(ValueError, match="data is required for upsert"):
        await repository.upsert({})


@pytest.mark.asyncio
async def test_get_latest_by_sec_codes(repository, mock_session):
    """`get_latest_by_sec_codes` の振る舞いを検証します."""
    # Mock result
    mock_result = MagicMock()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = [
        make_model(edinet_document_id=1, period_end_date=date(2025, 3, 31)),
        make_model(edinet_document_id=2, period_end_date=date(2025, 2, 28)),
    ]
    mock_result.scalars.return_value = mock_scalars

    mock_session.execute.return_value = mock_result

    result = await repository.get_latest_by_sec_codes(["7203", "9984"])

    assert len(result) == 2
    assert result[0].edinet_document_id == 1
    assert result[1].edinet_document_id == 2
    mock_session.execute.assert_called_once()


@pytest.mark.asyncio
async def test_get_latest_by_sec_codes_empty_list(repository):
    """`get_latest_by_sec_codes` で空リストの場合の振る舞いを検証します."""
    result = await repository.get_latest_by_sec_codes([])
    assert result == []


@pytest.mark.asyncio
async def test_count_by_sec_code(repository, mock_session):
    """`count_by_sec_code` の振る舞いを検証します."""
    # Mock result
    mock_result = MagicMock()
    mock_result.scalar_one.return_value = 3

    mock_session.execute.return_value = mock_result

    result = await repository.count_by_sec_code("7203")

    assert result == 3
    mock_session.execute.assert_called_once()


@pytest.mark.asyncio
async def test_save_batch_upsert_success(repository, mock_session):
    """`save_batch_upsert` の成功ケースを検証します."""
    # Setup mocks for save_batch (PR10: RETURNINGなし)
    mock_session.flush = AsyncMock()

    # PR10: RETURNING を使わず execute->flush->再取得する
    expected = [
        make_model(
            edinet_document_id=1,
            period_end_date=date(2025, 3, 31),
            operating_income=1500.0,
            eps=120.5,
        ),
        make_model(
            edinet_document_id=2,
            period_end_date=date(2025, 2, 28),
            operating_income=1400.0,
            eps=110.5,
        ),
    ]
    _first = MagicMock()
    _second = MagicMock()
    _second.scalars.return_value.all.return_value = expected
    mock_session.execute = AsyncMock(side_effect=[_first, _second])

    data_list = [
        {
            "edinet_document_id": 1,
            "period_end_date": date(2025, 3, 31),
            "operating_income": 1500.0,
            "eps": 120.5,
        },
        {
            "edinet_document_id": 2,
            "period_end_date": date(2025, 2, 28),
            "operating_income": 1400.0,
            "eps": 110.5,
        },
    ]

    result = await repository.save_batch(data_list)

    assert len(result) == 2
    assert result[0].operating_income == 1500.0
    assert result[1].operating_income == 1400.0
    assert result[0].edinet_document_id == 1
    assert result[1].edinet_document_id == 2
    # PR10: upsert の execute と再取得の execute で2回
    assert mock_session.execute.await_count == 2
    mock_session.flush.assert_called_once()


@pytest.mark.asyncio
async def test_save_batch_upsert_empty_list(repository):
    """`save_batch_upsert` で空リストの場合の振る舞いを検証します."""
    result = await repository.save_batch([])
    assert result == []


@pytest.mark.asyncio
async def test_save_batch_upsert_none_raises_error(repository):
    """`save_batch_upsert` で None の場合にエラーが発生することを検証します."""
    with pytest.raises(ValueError, match="data_list is required for save_batch_upsert"):
        await repository.save_batch(None)


@pytest.mark.asyncio
async def test_find_by_period_multiple_rows_returns_deterministic_one():
    """同一銘柄×同一期間に年次と半期の2行があっても落ちず、年次・連結を優先して1件返す.

    実例: シーラホールディングス（8887）。scalar_one_or_none() のままだと
    MultipleResultsFound で銘柄単位スキップされる（DB 全体で51組）。
    SQLite のインメモリ DB で実際にクエリを実行して検証する。
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.core.base import Base
    from app.models.market_data.edinet import EdinetDocument, EdinetProfitAndLoss

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all,
            tables=[EdinetDocument.__table__, EdinetProfitAndLoss.__table__],
        )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    period = date(2024, 3, 31)

    async with session_factory() as session:
        # 半期（提出日は新しい）を先に、年次（提出日は古い）を後に作る
        semi_doc = EdinetDocument(
            doc_id="S100SEMI",
            sec_code="88870",
            submission_date=date(2025, 1, 10),
            report_type="semiannual",
        )
        annual_doc = EdinetDocument(
            doc_id="S100ANNUAL",
            sec_code="88870",
            submission_date=date(2024, 5, 1),
            report_type="annual",
        )
        session.add_all([semi_doc, annual_doc])
        await session.flush()
        session.add_all(
            [
                EdinetProfitAndLoss(
                    edinet_document_id=semi_doc.id,
                    period_end_date=period,
                    eps=10.0,
                    is_consolidated=True,
                ),
                EdinetProfitAndLoss(
                    edinet_document_id=annual_doc.id,
                    period_end_date=period,
                    eps=20.0,
                    is_consolidated=True,
                ),
            ]
        )
        await session.commit()

        repo = EdinetProfitAndLossRepository(session)
        result = await repo.find_by_period("88870", period)

        assert result is not None
        assert result.edinet_document_id == annual_doc.id
        assert result.eps == 20.0
        # 呼び出しを繰り返しても同じ行が返る（決定的）
        again = await repo.find_by_period("88870", period)
        assert again is not None
        assert again.id == result.id

        # 該当なしは None
        assert await repo.find_by_period("88870", date(2020, 3, 31)) is None

    await engine.dispose()
