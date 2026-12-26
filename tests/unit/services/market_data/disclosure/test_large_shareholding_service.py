"""LargeShareholdingService の単体テスト（実APIは呼ばない）."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from unittest.mock import patch
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import LargeShareholdingEvent
from app.services.market_data.disclosure.large_shareholding_service import (
    LargeShareholdingRateLimitError,
    LargeShareholdingService,
    http_status_of,
    is_large_shareholding_doc,
    is_rate_limit_error,
    parse_submit_datetime,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "large_shareholding_xbrl"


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


def _zip(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def _doc(doc_id: str, doc_type: str = "350", **extra) -> dict:
    base = {
        "docID": doc_id,
        "docTypeCode": doc_type,
        "filerName": "アクティビストファンド株式会社",
        "submitDateTime": "2026-12-15 09:30",
        "docDescription": "大量保有報告書",
        "secCode": "3665",
        "issuerEdinetCode": "E00001",
        "formCode": "010000",
        "ordinanceCode": "060",
        "parentDocID": None,
        "withdrawalStatus": "0",
        "xbrlFlag": "1",
    }
    base.update(extra)
    return base


def test_is_large_shareholding_doc() -> None:
    """350/360 のみ対象、他コードは対象外."""
    assert is_large_shareholding_doc(_doc("S1", "350")) is True
    assert is_large_shareholding_doc(_doc("S1", "360")) is True
    assert is_large_shareholding_doc(_doc("S1", "120")) is False
    assert is_large_shareholding_doc({}) is False


def test_parse_submit_datetime() -> None:
    """submitDateTime の形式（分単位・秒付き・欠損）を解釈する."""
    assert parse_submit_datetime("2026-12-15 09:30") == datetime(2026, 12, 15, 9, 30)
    assert parse_submit_datetime("2026-12-15 09:30:45") == datetime(2026, 12, 15, 9, 30, 45)
    assert parse_submit_datetime(None) is None
    assert parse_submit_datetime("") is None
    assert parse_submit_datetime("not-a-date") is None


@pytest.mark.asyncio
async def test_service_process_document_inserts(session: AsyncSession) -> None:
    """注入フェッチで ZIP を渡し、大量保有報告が DB に追記される."""

    async def _fetch(doc_id: str) -> bytes:
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    records, extraction = await service.process_document(_doc("S100001AAA"))
    assert extraction.is_success
    assert len(records) == 1
    row = records[0]
    assert row.doc_id == "S100001AAA"
    assert row.sec_code == "3665"
    assert row.submitted_at == datetime(2026, 12, 15, 9, 30)
    assert row.filer_name == "アクティビストファンド株式会社"
    assert row.holding_ratio == pytest.approx(0.067)
    assert row.report_kind == "initial"
    assert row.is_new is True
    assert row.extract_version == "2"
    assert row.source_document_url is not None

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 1


@pytest.mark.asyncio
async def test_service_process_twice_is_idempotent(session: AsyncSession) -> None:
    """同一書類の2回目は重複として排除され、行が増えない."""

    async def _fetch(doc_id: str) -> bytes:
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    await service.process_document(_doc("S100001BBB"))
    await service.process_document(_doc("S100001BBB"))

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 1


@pytest.mark.asyncio
async def test_service_correction_appends(session: AsyncSession) -> None:
    """訂正版（360）は親参照付きで新行として追加される（上書きしない）."""
    bodies = {
        "S100002AAA": _zip("initial_new.zip"),
        "S100002BBB": _zip("correction.zip"),
    }

    async def _fetch(doc_id: str) -> bytes:
        return bodies[doc_id]

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    await service.process_document(_doc("S100002AAA", "350"))
    corr_doc = _doc(
        "S100002BBB",
        "360",
        submitDateTime="2026-12-16 09:30",
        docDescription="訂正大量保有報告書",
        parentDocID="S100002AAA",
    )
    records, extraction = await service.process_document(corr_doc)
    assert extraction.is_success
    assert len(records) == 1
    assert records[0].report_kind == "correction"
    assert records[0].parent_doc_id == "S100002AAA"

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 2


@pytest.mark.asyncio
async def test_process_documents_skips_withdrawn(session: AsyncSession) -> None:
    """取下げ済み書類は処理せず集計される. 対象外コードもスキップされる."""

    async def _fetch(doc_id: str) -> bytes:
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    docs = [
        _doc("S100003AAA", "350", withdrawalStatus="取下げ"),  # 取下げ済み（仕様書の実値）
        _doc("S100003BBB", "120"),  # 対象外コード（有価証券報告書）
        _doc("S100003CCC", "350"),  # 対象
    ]
    result = await service.process_documents(docs)
    assert result.documents_skipped_withdrawn == 1
    assert result.documents_processed == 1
    assert result.records_inserted == 1

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 1


@pytest.mark.asyncio
async def test_process_documents_counts_missing(session: AsyncSession) -> None:
    """欠損のある書類は missing として集計され、黙って落とされない."""

    async def _fetch(doc_id: str) -> bytes:
        return _zip("missing_purpose.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    result = await service.process_documents([_doc("S100004AAA")])
    assert result.records_inserted == 1
    assert "S100004AAA" in result.missing_by_doc
    assert result.missing_total_count >= 4


@pytest.mark.asyncio
async def test_fetch_and_process_date_filters(session: AsyncSession) -> None:
    """一覧から 350/360 のみ拾い、ZIP は注入フェッチで取得する."""
    listed = [
        _doc("S100005AAA", "350"),
        _doc("S100005BBB", "120"),
        _doc("S100005CCC", "360", parentDocID="S100005AAA"),
        _doc("S100005DDD", "350", withdrawalStatus="取下げ"),
    ]

    class _FakeClient:
        async def search_documents(self, target_date, doc_type=2):
            return listed

    async def _fetch(doc_id: str) -> bytes:
        if doc_id == "S100005CCC":
            return _zip("correction.zip")
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    from datetime import date as _date

    result = await service.fetch_and_process_date(_date(2026, 12, 15), api_client=_FakeClient())
    assert result.records_inserted == 2
    assert result.documents_processed == 2

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 2


# ---------------------------------------------------------------------------
# 遡及バッチ改善（停止ガード・失敗記録・台帳連携）のテスト
# ---------------------------------------------------------------------------


def test_is_rate_limit_error_detects_403_429() -> None:
    """403/429 相当の例外をレート制限として判定する."""

    class _StatusError(Exception):
        def __init__(self, status: int) -> None:
            super().__init__(f"HTTP {status}")
            self.status = status

    assert is_rate_limit_error(LargeShareholdingRateLimitError("limited", status_code=429))
    assert is_rate_limit_error(_StatusError(403)) is True
    assert is_rate_limit_error(_StatusError(429)) is True
    assert is_rate_limit_error(_StatusError(500)) is False
    assert is_rate_limit_error(RuntimeError("boom")) is False
    assert http_status_of(_StatusError(403)) == 403
    assert http_status_of(RuntimeError("boom")) is None


@pytest.mark.asyncio
async def test_process_documents_stops_immediately_on_rate_limit(session: AsyncSession) -> None:
    """403/429 相当の例外で残りを処理せず停止し、失敗を記録する."""
    recorded: list[tuple[str, str, str]] = []

    async def _fetch(doc_id: str) -> bytes:
        if doc_id == "S200002BBB":
            raise LargeShareholdingRateLimitError("rate limited", status_code=429)
        return _zip("initial_new.zip")

    async def _record(doc: dict, error_type: str, message: str) -> None:
        recorded.append((str(doc.get("docID")), error_type, message))

    service = LargeShareholdingService(session, fetch_zip=_fetch, failure_recorder=_record)
    docs = [_doc("S200001AAA"), _doc("S200002BBB"), _doc("S200003CCC")]
    summary = await service.process_documents(docs)

    assert summary.stopped_early is True
    # 停止までに対象として取り出した書類数（1件目と停止した2件目）。
    assert summary.documents_total == 2
    # 1件目は成功、2件目で停止し、3件目は処理しない。
    assert summary.documents_processed == 1
    assert set(summary.failed_documents) == {"S200002BBB"}
    assert recorded == [("S200002BBB", "LargeShareholdingRateLimitError", "rate limited")]


@pytest.mark.asyncio
async def test_process_documents_continues_on_document_error(session: AsyncSession) -> None:
    """レート制限以外の失敗は従来どおり記録して継続する."""
    recorded: list[tuple[str, str]] = []

    async def _fetch(doc_id: str) -> bytes:
        if doc_id == "S300002BBB":
            raise RuntimeError("broken zip")
        return _zip("initial_new.zip")

    async def _record(doc: dict, error_type: str, message: str) -> None:
        recorded.append((str(doc.get("docID")), error_type))

    service = LargeShareholdingService(session, fetch_zip=_fetch, failure_recorder=_record)
    summary = await service.process_documents(
        [_doc("S300001AAA"), _doc("S300002BBB"), _doc("S300003CCC")]
    )

    assert summary.stopped_early is False
    assert summary.documents_total == 3
    assert summary.documents_processed == 2
    assert recorded == [("S300002BBB", "RuntimeError")]
    assert summary.failed_details["S300002BBB"] == ("RuntimeError", "broken zip")


@pytest.mark.asyncio
async def test_process_documents_records_extraction_failure(session: AsyncSession) -> None:
    """抽出失敗も error_type 付きで記録される."""
    recorded: list[tuple[str, str]] = []

    async def _fetch(doc_id: str) -> bytes:
        return b"not a zip"

    async def _record(doc: dict, error_type: str, message: str) -> None:
        recorded.append((str(doc.get("docID")), error_type))

    service = LargeShareholdingService(session, fetch_zip=_fetch, failure_recorder=_record)
    summary = await service.process_documents([_doc("S400001AAA")])

    assert summary.documents_processed == 1
    assert summary.error_count == 1
    assert recorded and recorded[0] == ("S400001AAA", "ExtractionError")


@pytest.mark.asyncio
async def test_process_document_retries_on_database_locked(session: AsyncSession) -> None:
    """書類保存時の database is locked を再試行し、最終的に追記できる。"""
    calls = {"n": 0}
    real_commit = session.commit

    async def _flaky_commit():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("COMMIT", {}, Exception("database is locked"))
        return await real_commit()

    async def _fetch(doc_id: str) -> bytes:
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    session.commit = _flaky_commit  # type: ignore[method-assign]
    with patch("app.services.market_data.disclosure.large_shareholding_service.asyncio.sleep", return_value=None):
        records, extraction = await service.process_document(_doc("S900001AAA"))

    assert extraction.is_success
    assert len(records) == 1
    assert calls["n"] == 2
    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 1


@pytest.mark.asyncio
async def test_process_document_rolls_back_then_reraises_non_lock_error(session: AsyncSession) -> None:
    """ロック以外の commit エラーでは rollback して例外を上げ、後続操作が継続可能。"""

    async def _boom():
        raise RuntimeError("commit boom")

    async def _fetch(doc_id: str) -> bytes:
        return _zip("initial_new.zip")

    service = LargeShareholdingService(session, fetch_zip=_fetch)
    session.commit = _boom  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="commit boom"):
        await service.process_document(_doc("S900002AAA"))

    # rollback 済みなので同一セッションで後続クエリが実行できる
    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 0
