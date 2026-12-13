"""PR10: SQLite 3.34互換（RETURNING除去）と全滅時早期中止の回帰テスト.

対象:
1. RETURNING 不使用: 生成 SQL に RETURNING が含まれず、実 DB で upsert が成功する
   （SQLite 3.34 では RETURNING 句が syntax error になるため）
2. 早期中止: 連続失敗が閾値に達したら残ドキュメントを処理せず status="failed"
3. 非発動: 1件の失敗（または成功が挟まる連続失敗）では止まらない
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.edinet import (
    EdinetBalanceSheet,
    EdinetCashFlowStatement,
    EdinetDividendMetrics,
    EdinetDocument,
    EdinetProfitAndLoss,
    EdinetStockDividend,
)
from app.repositories.market_data.edinet import (
    EdinetBalanceSheetRepository,
    EdinetCashFlowStatementRepository,
    EdinetDividendMetricsRepository,
    EdinetDocumentRepository,
    EdinetProfitAndLossRepository,
    EdinetStockDividendRepository,
)
from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)

RECORD_MODEL_AND_REPO = [
    (EdinetProfitAndLoss, EdinetProfitAndLossRepository, "edinet_profit_and_loss"),
    (EdinetBalanceSheet, EdinetBalanceSheetRepository, "edinet_balance_sheet"),
    (
        EdinetCashFlowStatement,
        EdinetCashFlowStatementRepository,
        "edinet_cash_flow_statement",
    ),
    (EdinetStockDividend, EdinetStockDividendRepository, "edinet_stock_dividend"),
    (EdinetDividendMetrics, EdinetDividendMetricsRepository, "edinet_dividend_metrics"),
]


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


def _make_doc(session) -> EdinetDocument:
    return EdinetDocument(
        doc_id="S1000000001",
        sec_code="72030",
        submission_date=date(2025, 6, 20),
        report_type="annual",
    )


async def _insert_doc(db_session) -> int:
    doc = _make_doc(db_session)
    db_session.add(doc)
    await db_session.flush()
    assert doc.id is not None
    return doc.id


@pytest.mark.asyncio
@pytest.mark.parametrize("model,repo_cls,_table", RECORD_MODEL_AND_REPO)
async def test_record_upsert_works_without_returning(db_session, model, repo_cls, _table):
    """各記録系リポジトリの upsert が RETURNING なしで動き、更新も効くこと."""
    doc_id = await _insert_doc(db_session)
    repo = repo_cls(db_session)
    data = {"edinet_document_id": doc_id, "period_end_date": date(2025, 3, 31)}
    saved = await repo.upsert(data)
    assert saved is not None
    assert saved.id is not None
    assert saved.edinet_document_id == doc_id

    # 2回目: 同一キーで更新（冪等）
    saved2 = await repo.upsert({**data, "fiscal_year": 2024})
    assert saved2.id == saved.id
    assert saved2.fiscal_year == 2024


@pytest.mark.asyncio
@pytest.mark.parametrize("model,repo_cls,_table", RECORD_MODEL_AND_REPO)
async def test_record_save_batch_works_without_returning(db_session, model, repo_cls, _table):
    """各記録系リポジトリの save_batch が RETURNING なしで動き、件数が合うこと."""
    doc_id = await _insert_doc(db_session)
    repo = repo_cls(db_session)
    batch = [
        {"edinet_document_id": doc_id, "period_end_date": date(2025, 3, 31)},
        {"edinet_document_id": doc_id, "period_end_date": date(2024, 3, 31)},
    ]
    saved = await repo.save_batch(batch)
    assert len(saved) == 2
    ids = {s.id for s in saved}
    assert len(ids) == 2
    periods = {s.period_end_date for s in saved}
    assert periods == {date(2025, 3, 31), date(2024, 3, 31)}


@pytest.mark.asyncio
async def test_document_upsert_and_batch_without_returning(db_session):
    """EdinetDocumentRepository の upsert / save_batch が RETURNING なしで動くこと."""
    repo = EdinetDocumentRepository(db_session)
    saved = await repo.upsert(
        {
            "doc_id": "S2000000001",
            "sec_code": "72030",
            "submission_date": date(2025, 6, 20),
            "report_type": "annual",
        }
    )
    assert saved.id is not None
    assert saved.doc_id == "S2000000001"

    saved2 = await repo.upsert(
        {
            "doc_id": "S2000000001",
            "sec_code": "72030",
            "submission_date": date(2025, 6, 21),
            "report_type": "quarterly",
        }
    )
    assert saved2.id == saved.id
    assert saved2.report_type == "quarterly"

    batch = await repo.save_batch(
        [
            {
                "doc_id": "S2000000002",
                "sec_code": "72030",
                "submission_date": date(2025, 6, 20),
                "report_type": "annual",
            },
            {
                "doc_id": "S2000000003",
                "sec_code": "67580",
                "submission_date": date(2025, 6, 20),
                "report_type": "annual",
            },
        ]
    )
    assert len(batch) == 2
    assert {b.doc_id for b in batch} == {"S2000000002", "S2000000003"}


@pytest.mark.asyncio
async def test_upsert_sql_has_no_returning_clause(db_session, db_engine=None):
    """実際に実行される upsert SQL に RETURNING が含まれないこと（全6リポジトリ）."""
    from sqlalchemy import event

    captured: list[str] = []
    engine = db_session.bind

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        captured.append(statement)

    try:
        doc_repo = EdinetDocumentRepository(db_session)
        await doc_repo.upsert(
            {
                "doc_id": "S3000000001",
                "sec_code": "72030",
                "submission_date": date(2025, 6, 20),
                "report_type": "annual",
            }
        )
        for _model, repo_cls, _t in RECORD_MODEL_AND_REPO:
            repo = repo_cls(db_session)
            await repo.upsert({"edinet_document_id": 1, "period_end_date": date(2025, 3, 31)})
            await repo.save_batch([{"edinet_document_id": 1, "period_end_date": date(2024, 3, 31)}])
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _capture)

    inserts = [s for s in captured if s.strip().upper().startswith("INSERT")]
    assert inserts, captured
    for sql in inserts:
        assert "returning" not in sql.lower(), sql


# ---------------------------------------------------------------------------
# 早期中止
# ---------------------------------------------------------------------------


class _Fetcher:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs
        self.calls = 0

    async def search_documents(self, current_date: Any) -> list[dict[str, Any]]:
        self.calls += 1
        return list(self._docs)


class _DownloadService:
    def __init__(self, path: Path, docs: list[dict[str, Any]]) -> None:
        self._path = path
        self.fetcher = _Fetcher(docs)
        self.search_documents = self.fetcher.search_documents
        self.downloaded: list[str] = []

    async def download_and_extract(self, doc_id: str) -> Path:
        self.downloaded.append(doc_id)
        return self._path

    def cleanup(self, path: Path) -> None:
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


def _make_service(tmp_path: Path, docs: list[dict[str, Any]], *, failing: set[int]):
    xml = b"<root><d>1</d></root>"
    p = tmp_path / "s.xbrl"
    p.write_bytes(xml)

    def parser(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    async def saver_ok(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    class Converter:
        def to_pydantic(self, data: Any) -> Any:
            return data

        def from_pydantic(self, model: Any) -> Any:
            return model

    download = _DownloadService(p, docs)

    # failing な doc_id だけ saver で例外を起こすため、
    # parser は doc_id を含む enriched を受け取る形にできない。
    # process_document は saver 例外を "error" 結果にする（例外にはしない）。
    # そのため失敗は saver の例外で表現する。失敗対象は saver 呼び出し回数で制御する。
    calls = {"n": 0}

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        idx = calls["n"]
        if idx in failing:
            raise RuntimeError("saver boom")
        return {"saved": True}

    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(parser, Converter(), saver)],
    )
    return svc, download


@pytest.mark.asyncio
async def test_early_abort_on_consecutive_failures(tmp_path: Path):
    """連続失敗が閾値に達したら残りを処理せず status=failed を返すこと."""
    docs = [_doc(f"DOC{i}") for i in range(1, 11)]
    # 全件失敗させる（呼び出し回数ベースで全て失敗）
    svc, download = _make_service(tmp_path, docs, failing=set(range(1, 100)))
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary["failed_documents"] == 5
    # 非原子モードでは失敗docも処理済みとして数える現行仕様
    assert summary["processed_documents"] == 5
    assert summary["total_documents"] == 10
    assert len(download.downloaded) == 5
    assert summary.get("aborted") is True
    assert summary.get("consecutive_failures") == 5


@pytest.mark.asyncio
async def test_single_failure_does_not_abort(tmp_path: Path):
    """1件の失敗では中止せず、後続を処理して status=completed になること."""
    docs = [_doc("DOC1"), _doc("DOC2"), _doc("DOC3")]
    svc, download = _make_service(tmp_path, docs, failing={1})
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["failed_documents"] == 1
    assert summary["processed_documents"] == 3
    assert len(download.downloaded) == 3


@pytest.mark.asyncio
async def test_success_resets_consecutive_counter(tmp_path: Path):
    """成功が挟まれば連続失敗カウンタはリセットされ、中止しないこと."""
    docs = [_doc(f"DOC{i}") for i in range(1, 9)]
    # 失敗,失敗,成功,失敗,失敗,成功,成功,成功 -> 最大連続2で中止しない
    failing = {1, 2, 4, 5}
    svc, download = _make_service(tmp_path, docs, failing=failing)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["failed_documents"] == 4
    assert summary["processed_documents"] == 8
    assert len(download.downloaded) == 8
