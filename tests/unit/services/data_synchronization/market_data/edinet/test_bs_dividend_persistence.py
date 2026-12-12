"""EDINET 財務データの DB 保存までの回帰テスト.

実 XBRL 構造のフィクスチャ（`tests/fixtures/edinet_xbrl/`）を
パーサ → コンバータ → セーバ（SQLite in-memory）→ 配当メトリクス計算
まで通し、値が DB に保存されることを検証する。

- (a) BS・配当指標がフィクスチャから DB 保存まで到達する
- (b) 失敗ドキュメントが混ざっても、後方の成功ドキュメントの secCode で
      配当メトリクスが計算される（`all_documents[:processed_docs]` スライス誤りの回帰）

フィクスチャは実書類の XBRL そのものではなく、公表値を再現した再構成データである
（出典は同ディレクトリの README）。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.edinet import (
    EdinetBalanceSheet,
    EdinetDividendMetrics,
    EdinetDocument,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.converter import (
    EdinetBalanceSheetConverter,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.parser import (
    EdinetBalanceSheetParser,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.saver import (
    EdinetBalanceSheetSaver,
)
from app.services.data_synchronization.market_data.edinet.dividend_metrics.converter import (
    DividendMetricsConverter,
)
from app.services.data_synchronization.market_data.edinet.dividend_metrics.saver import (
    DividendMetricsSaver,
)
from app.services.data_synchronization.market_data.edinet.dividend_metrics.service import (
    DividendMetricsService,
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
from app.services.data_synchronization.market_data.edinet.stock_dividend.converter import (
    EdinetStockDividendConverter,
)
from app.services.data_synchronization.market_data.edinet.stock_dividend.parser import (
    EdinetStockDividendParser,
)
from app.services.data_synchronization.market_data.edinet.stock_dividend.saver import (
    EdinetStockDividendSaver,
)
from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)
from app.repositories.market_data.edinet import (
    EdinetDividendMetricsRepository,
    EdinetProfitAndLossRepository,
    EdinetStockDividendRepository,
)

FIXTURES = Path(__file__).resolve().parents[6] / "tests" / "fixtures" / "edinet_xbrl"
TOYOTA = FIXTURES / "toyota_7203_fy2025_jpgaap_consolidated.xbrl"

SUBMISSION_DATE = date(2025, 6, 20)
PERIOD_END = date(2025, 3, 31)


class _StaticDownloadService:
    """常に同じ XBRL パスを返すダウンロードサービスのスタブ."""

    def __init__(self, path: Path) -> None:
        """フィクスチャのパスを保持する."""
        self._path = path

    async def download_and_extract(self, doc_id: str) -> str:
        """プリセットの XBRL パスを返す."""
        return str(self._path)

    def cleanup(self, path: Any) -> None:
        """テスト中は何もしない."""
        return None


class _FailingDownloadService(_StaticDownloadService):
    """指定 doc_id でダウンロードに失敗するダウンロードサービスのスタブ."""

    def __init__(self, path: Path, fail_doc_ids: set[str]) -> None:
        """失敗させる doc_id を受け取る."""
        super().__init__(path)
        self._fail_doc_ids = fail_doc_ids

    async def download_and_extract(self, doc_id: str) -> str:
        """失敗対象の doc_id なら例外を投げる."""
        if doc_id in self._fail_doc_ids:
            raise RuntimeError(f"download failed for {doc_id}")
        return await super().download_and_extract(doc_id)


class _Fetcher:
    """search_documents で固定のドキュメント一覧を返すスタブ."""

    def __init__(self, documents: list[dict[str, Any]]) -> None:
        """返すドキュメント一覧を保持する."""
        self._documents = documents

    async def search_documents(self, current_date: date) -> list[dict[str, Any]]:
        """初日の検索でだけドキュメントを返す."""
        if current_date == date(2025, 6, 20):
            return self._documents
        return []


def _build_update_service(download_service: Any) -> EdinetAggregateUpdateService:
    """実パーサ・コンバータと parser ロジックを束ねた更新サービスを作る."""
    bs_parser = EdinetBalanceSheetParser()
    sd_parser = EdinetStockDividendParser()
    pl_parser = EdinetProfitAndLossParser()
    return EdinetAggregateUpdateService(
        download_service=download_service,
        parser_saver_pairs=[
            (pl_parser.parse_root, EdinetProfitAndLossConverter(), _PL_SAVER.save),
            (sd_parser.parse_root, EdinetStockDividendConverter(), _SD_SAVER.save),
            (bs_parser.parse_root, EdinetBalanceSheetConverter(), _BS_SAVER.save),
        ],
    )


# セッション依存のセーバは DB フィクスチャ生成後に差し替える。
_BS_SAVER: Any = None
_SD_SAVER: Any = None
_PL_SAVER: Any = None


@pytest_asyncio.fixture
async def db_session(tmp_path: Path):
    """SQLite in-memory の非同期セッションを提供する."""
    url = "sqlite+aiosqlite:///:memory:"
    engine = create_async_engine(url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    maker = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _doc(doc_id: str, sec_code: str) -> dict[str, Any]:
    """process_date_range が扱うドキュメント辞書を作る."""
    return {
        "docID": doc_id,
        "docTypeCode": "120",
        "secCode": sec_code,
        "docDescription": "有価証券報告書",
        "submitDateTime": "2025-06-20",
        "filerName": "テスト",
    }


@pytest.mark.asyncio
async def test_bs_and_dividend_metrics_reach_database(db_session) -> None:
    """(a) BS と配当指標がフィクスチャから DB 保存まで到達する."""
    global _BS_SAVER, _SD_SAVER, _PL_SAVER
    _BS_SAVER = EdinetBalanceSheetSaver(db_session)
    _SD_SAVER = EdinetStockDividendSaver(db_session)
    _PL_SAVER = EdinetProfitAndLossSaver(db_session)

    download_service = _StaticDownloadService(TOYOTA)
    download_service.fetcher = _Fetcher([_doc("DOC1", "72030")])
    download_service.search_documents = download_service.fetcher.search_documents

    metrics_service = DividendMetricsService(
        converter=DividendMetricsConverter(),
        saver=DividendMetricsSaver(
            repository=EdinetDividendMetricsRepository(db_session), session=db_session
        ),
        dividend_repo=EdinetStockDividendRepository(db_session),
        profit_loss_repo=EdinetProfitAndLossRepository(db_session),
        metrics_repo=EdinetDividendMetricsRepository(db_session),
    )

    svc = _build_update_service(download_service)
    svc.dividend_metrics_service = metrics_service

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
        session=db_session,
    )
    assert summary["processed_documents"] == 1
    assert summary["failed_documents"] == 0

    # --- BS: 総資産・純資産・自己資本・BPS・自己資本比率が DB に残る ---
    bs = (
        await db_session.execute(
            select(EdinetBalanceSheet).where(EdinetBalanceSheet.period_end_date == PERIOD_END)
        )
    ).scalar_one()
    assert Decimal(bs.total_assets) == Decimal("93703140000000")
    assert Decimal(bs.net_assets) == Decimal("36709719000000")
    assert Decimal(bs.shareholders_equity) == Decimal("34460000000000")
    # 単位: BPS は円、自己資本比率は小数
    assert Decimal(bs.bps) == Decimal("2796.03")
    assert Decimal(bs.equity_ratio) == Decimal("0.368")

    # --- 配当指標: 配当 90 円・EPS 369.24・配当性向 0.244 が DB に残る ---
    metrics = (await db_session.execute(select(EdinetDividendMetrics))).scalars().all()
    assert len(metrics) == 1
    m = metrics[0]
    assert Decimal(m.dividend_actual) == Decimal("90")
    assert Decimal(m.eps) == Decimal("369.24")
    # 単位: 配当性向は小数（90 / 369.24）
    assert Decimal(m.payout_ratio).quantize(Decimal("0.001")) == Decimal("0.244")


@pytest.mark.asyncio
async def test_dividend_metrics_use_sec_code_of_later_success(db_session) -> None:
    """(b) 失敗ドキュメントが混ざっても後方の成功 secCode で配当メトリクスが計算される.

    修正前は `all_documents[:processed_docs]` を走査していたため、先頭の 1 件が
    失敗すると成功した 2 件目の secCode が漏れ、配当メトリクスが 0 件になっていた。
    """
    global _BS_SAVER, _SD_SAVER, _PL_SAVER
    _BS_SAVER = EdinetBalanceSheetSaver(db_session)
    _SD_SAVER = EdinetStockDividendSaver(db_session)
    _PL_SAVER = EdinetProfitAndLossSaver(db_session)

    download_service = _FailingDownloadService(TOYOTA, fail_doc_ids={"DOC-FAIL"})
    docs = [
        _doc("DOC-FAIL", "11110"),  # 先頭で失敗
        _doc("DOC-OK", "72030"),  # 後方で成功
    ]
    download_service.fetcher = _Fetcher(docs)
    download_service.search_documents = download_service.fetcher.search_documents

    metrics_service = DividendMetricsService(
        converter=DividendMetricsConverter(),
        saver=DividendMetricsSaver(
            repository=EdinetDividendMetricsRepository(db_session), session=db_session
        ),
        dividend_repo=EdinetStockDividendRepository(db_session),
        profit_loss_repo=EdinetProfitAndLossRepository(db_session),
        metrics_repo=EdinetDividendMetricsRepository(db_session),
    )

    svc = _build_update_service(download_service)
    svc.dividend_metrics_service = metrics_service

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
        session=db_session,
    )
    assert summary["failed_documents"] == 1
    assert summary["processed_documents"] == 1
    # 成功したのは DOC-OK (72030) の 1 証券コードだけが対象になったこと
    assert summary["dividend_metrics"]["total_sec_codes"] == 1
    assert summary["dividend_metrics"]["total_saved"] == 1

    metrics = (await db_session.execute(select(EdinetDividendMetrics))).scalars().all()
    assert len(metrics) == 1
    assert Decimal(metrics[0].payout_ratio).quantize(Decimal("0.001")) == Decimal("0.244")

    # 失敗した doc はドキュメントテーブルに残っていない
    fat = (
        await db_session.execute(select(EdinetDocument).where(EdinetDocument.sec_code == "11110"))
    ).scalar_one_or_none()
    assert fat is None
