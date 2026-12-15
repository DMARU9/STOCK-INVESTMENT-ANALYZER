"""PR: 逐次(max_workers=1)×原子モードの部分書き込みロールバック回帰テスト.

検品指摘への対応。逐次経路が `_prepare` 内で `process_document`
（準備＋保存）を先行実行すると、SAVEPOINT は保存後に張られるため、
セーバ4組の途中で失敗した際に成功済みの組だけが外側トランザクションに
残り、範囲終了時にコミットされてしまう。

本テストは実セッション（aiosqlite）と実セーバ（PL/BS）を使い、
本番経路で「1組目（PL）成功・2組目（BS）失敗→1組目の行も残らない」
ことを検証する。本番のセーバはセッションをクロージャで閉じるため、
SAVEPOINT の巻き戻しが実効性を発揮するのは SAVEPOINT 内の同一
セッションで保存した場合のみである。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.edinet import EdinetBalanceSheet, EdinetDocument, EdinetProfitAndLoss
from app.services.data_synchronization.market_data.edinet.balance_sheet.converter import (
    EdinetBalanceSheetConverter,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.parser import (
    EdinetBalanceSheetParser,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.saver import (
    EdinetBalanceSheetSaver,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.converter import (
    EdinetProfitAndLossConverter,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.parser import (
    EdinetProfitAndLossParser,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.saver import (
    EdinetProfitAndLossSaver,
)
from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)

FIXTURES = Path(__file__).resolve().parents[6] / "tests" / "fixtures" / "edinet_xbrl"
TOYOTA = FIXTURES / "toyota_7203_fy2025_jpgaap_consolidated.xbrl"


class _StaticDownloadService:
    """常に同じ XBRL パスを返すダウンロードサービスのスタブ."""

    def __init__(self, path: Path, docs: list[dict[str, Any]]):
        self._path = path
        self._docs = docs

    async def search_documents(self, current_date: date) -> list[dict[str, Any]]:
        if current_date == date(2025, 6, 20):
            return list(self._docs)
        return []

    async def download_and_extract(self, doc_id: str) -> str:
        return str(self._path)

    def cleanup(self, path: Any) -> None:
        return None


def _doc(doc_id: str) -> dict[str, Any]:
    return {
        "docID": doc_id,
        "docTypeCode": "120",
        "secCode": "72030",
        "docDescription": "有価証券報告書",
        "submitDateTime": "2025-06-20",
        "filerName": "テスト",
    }


class _FailingBSsaver:
    """PL 保存後に失敗する BS セーバ（本番の BS セーバ配線の代替）."""

    def __init__(self, real: EdinetBalanceSheetSaver):
        self._real = real
        self.save = self._fail  # type: ignore[assignment]

    async def _fail(self, data: Any, **kwargs: Any) -> Any:
        raise RuntimeError("saver boom (BS)")


@pytest_asyncio.fixture
async def db_session():
    """SQLite in-memory の非同期セッションを提供する."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_sequential_atomic_rolls_back_partial_writes(db_session) -> None:
    """逐次×原子: PL 成功・BS 失敗なら PL・Document の行も残らないこと."""
    pl_saver = EdinetProfitAndLossSaver(db_session)
    bs_saver = EdinetBalanceSheetSaver(db_session)
    failing_bs = _FailingBSsaver(bs_saver)

    download = _StaticDownloadService(TOYOTA, [_doc("DOC-FAIL")])
    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[
            (
                EdinetProfitAndLossParser().parse_root,
                EdinetProfitAndLossConverter(),
                pl_saver.save,
            ),
            (
                EdinetBalanceSheetParser().parse_root,
                EdinetBalanceSheetConverter(),
                failing_bs.save,
            ),
        ],
        max_workers=1,
    )

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=db_session,
        transaction_atomic=True,
    )

    # BS 失敗によりドキュメントは失敗として集計される
    assert summary["status"] == "completed"  # 1件のみで連続失敗未満のため
    assert summary["failed_documents"] == 1
    assert summary["processed_documents"] == 0

    # 実セッションで確認: 1組目(PLもDocumentも)残っていないこと
    pl_count = await db_session.scalar(select(func.count()).select_from(EdinetProfitAndLoss))
    doc_count = await db_session.scalar(select(func.count()).select_from(EdinetDocument))
    bs_count = await db_session.scalar(select(func.count()).select_from(EdinetBalanceSheet))

    assert pl_count == 0
    assert doc_count == 0
    assert bs_count == 0


@pytest.mark.asyncio
async def test_sequential_atomic_saves_when_all_succeed(db_session) -> None:
    """対照: 逐次×原子で全組成功すれば、保存結果が残ること."""
    pl_saver = EdinetProfitAndLossSaver(db_session)
    bs_saver = EdinetBalanceSheetSaver(db_session)

    download = _StaticDownloadService(TOYOTA, [_doc("DOC-OK")])
    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[
            (
                EdinetProfitAndLossParser().parse_root,
                EdinetProfitAndLossConverter(),
                pl_saver.save,
            ),
            (
                EdinetBalanceSheetParser().parse_root,
                EdinetBalanceSheetConverter(),
                bs_saver.save,
            ),
        ],
        max_workers=1,
    )

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=db_session,
        transaction_atomic=True,
    )

    assert summary["processed_documents"] == 1
    assert summary["failed_documents"] == 0

    pl_count = await db_session.scalar(select(func.count()).select_from(EdinetProfitAndLoss))
    bs_count = await db_session.scalar(select(func.count()).select_from(EdinetBalanceSheet))
    assert pl_count == 1
    assert bs_count == 1
