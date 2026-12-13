"""Unit tests (minimal) for Edinet balance sheet repository."""

from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.market_data.edinet.edinet_balance_sheet_repository import (
    EdinetBalanceSheetRepository,
)


def test_import_edinet_balance_sheet_repository():
    """Smoke test: import repository module."""
    import app.repositories.market_data.edinet.edinet_balance_sheet_repository as m

    assert m is not None


@pytest.mark.asyncio
async def test_save_batch_exceeds_chunk_size():
    """チャンクサイズを超える件数でもチャンク分割してsave_batchされること."""
    from app.repositories.market_data.edinet.edinet_balance_sheet_repository import (
        _UPSERT_CHUNK_SIZE,
    )

    mock_session = AsyncMock()
    # PR10: execute が upsert+再取得で2回/チャンク呼ばれる（flush もチャンク毎）
    _result = MagicMock()
    _result.scalars.return_value.all.return_value = []
    mock_session.execute = AsyncMock(return_value=_result)
    mock_session.flush = AsyncMock()

    repo = EdinetBalanceSheetRepository(session=mock_session)

    data_list = [
        {
            "edinet_document_id": i + 1,
            "period_end_date": date(2024, 3, 31),
        }
        for i in range(_UPSERT_CHUNK_SIZE + 1)
    ]

    results = await repo.save_batch(data_list)

    # 2501件 → 2チャンク。PR10後はチャンク毎に upsert+再取得の2回で計4回
    assert mock_session.execute.call_count == 4
    # flush はチャンク毎に1回
    assert mock_session.flush.call_count == 2
    assert results == []
