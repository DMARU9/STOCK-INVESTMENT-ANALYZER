"""Unit tests for EdinetCashFlowStatementRepository."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.market_data.edinet import EdinetCashFlowStatement
from app.repositories.market_data.edinet.edinet_cash_flow_statement_repository import (
    EdinetCashFlowStatementRepository,
)


def test_model_tablename_and_attrs():
    """モデルのテーブル名と属性が正しく定義されていることを検証する."""
    assert getattr(EdinetCashFlowStatement, "__tablename__") == "edinet_cash_flow_statement"
    for attr in (
        "edinet_document_id",
        "period_end_date",
        "operating_cf",
    ):
        assert hasattr(EdinetCashFlowStatement, attr), f"Missing attribute: {attr}"


@pytest.mark.asyncio
async def test_repository_upsert_raises_on_empty_data():
    """空データ渡しで upsert が ValueError を送出することを検証する."""
    repo = EdinetCashFlowStatementRepository(session=object())
    with pytest.raises(ValueError):
        await repo.upsert({})


@pytest.mark.asyncio
async def test_find_latest_and_find_by_period_calls_execute(monkeypatch):
    """find_latest_by_sec_code と find_by_period が内部で execute を呼ぶことを検証する."""
    called = {}

    class DummyResult:
        def __init__(self, value=None):
            self._value = value

        def scalar_one_or_none(self):
            return self._value

        def scalars(self):
            class S:
                def __init__(self, items):
                    self._items = items

                def all(self):
                    return self._items

            return S(self._value or [])

    async def fake_execute(self, stmt):
        called["ok"] = True
        return DummyResult()

    repo = EdinetCashFlowStatementRepository(session=object())
    repo.session = type("S", (), {"execute": fake_execute})()

    res = await repo.find_latest_by_sec_code("7203")
    assert res is None
    res2 = await repo.find_by_period("7203", date(2024, 3, 31))
    assert res2 is None
    assert called.get("ok", False)


@pytest.mark.asyncio
async def test_save_batch_upsert_success():
    """save_batch_upsert がバッチ処理を実行し、モデルリストを返すことを確認する."""
    mock_session = MagicMock()
    mock_session.flush = AsyncMock()

    # PR10: RETURNING なしで execute->flush->再取得する
    from app.models.market_data.edinet import EdinetCashFlowStatement

    _expected = [
        EdinetCashFlowStatement(
            edinet_document_id=1,
            period_end_date=date(2024, 3, 31),
            fiscal_year=2024,
            operating_cf=1000.0,
        ),
        EdinetCashFlowStatement(
            edinet_document_id=2,
            period_end_date=date(2024, 3, 31),
            fiscal_year=2024,
            operating_cf=2000.0,
        ),
    ]
    _first = MagicMock()
    _second = MagicMock()
    _second.scalars.return_value.all.return_value = _expected
    mock_session.execute = AsyncMock(side_effect=[_first, _second])

    repo = EdinetCashFlowStatementRepository(mock_session)

    data_list = [
        {
            "edinet_document_id": 1,
            "period_end_date": date(2024, 3, 31),
        },
        {
            "edinet_document_id": 2,
            "period_end_date": date(2024, 3, 31),
        },
    ]

    res = await repo.save_batch(data_list)

    assert len(res) == 2
    assert res[0].edinet_document_id == 1
    assert res[1].edinet_document_id == 2
    mock_session.execute.assert_awaited()
    mock_session.flush.assert_awaited()


@pytest.mark.asyncio
async def test_save_batch_upsert_empty_list():
    """save_batch_upsert で空リストの場合、空リストを返すことを確認する."""
    mock_session = MagicMock()
    repo = EdinetCashFlowStatementRepository(mock_session)

    res = await repo.save_batch([])
    assert res == []


@pytest.mark.asyncio
async def test_save_batch_upsert_none_raises():
    """save_batch_upsert で None の場合に ValueError を発生させることを確認する."""
    mock_session = MagicMock()
    repo = EdinetCashFlowStatementRepository(mock_session)

    with pytest.raises(ValueError, match="data_list is required for save_batch_upsert"):
        await repo.save_batch(None)
