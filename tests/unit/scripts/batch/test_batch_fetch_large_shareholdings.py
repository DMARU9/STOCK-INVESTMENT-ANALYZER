"""`scripts.batch.batch_fetch_large_shareholdings` の遡及実行まわりのテスト.

CLI 引数の解釈（5年分の範囲指定を含む）と、台帳による再開・403/429 停止・
失敗記録の連携を、実APIを呼ばずに検証する。
"""

from __future__ import annotations

import contextlib
from datetime import date
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import (
    LEDGER_STATUS_FAILED,
    LEDGER_STATUS_STOPPED,
    LEDGER_STATUS_SUCCESS,
    LargeShareholdingFetchFailure,
    LargeShareholdingFetchLedger,
)
from app.services.market_data.disclosure import large_shareholding_service as service_mod
from app.services.market_data.disclosure.large_shareholding_service import (
    LargeShareholdingBatchResult,
    LargeShareholdingRateLimitError,
)
from scripts.batch import batch_fetch_large_shareholdings as mod

# ---------------------------------------------------------------------------
# CLI 引数
# ---------------------------------------------------------------------------


def test_parse_args_years_alone() -> None:
    """--years だけで直近N年分を指定できる."""
    args = mod._parse_args(["--years", "5"])
    assert args.years == 5
    assert args.from_date is None


def test_parse_args_requires_some_range() -> None:
    """日付指定が無ければエラー."""
    with pytest.raises(SystemExit):
        mod._parse_args([])


def test_parse_args_rejects_non_positive_years() -> None:
    """--years は正の整数のみ."""
    with pytest.raises(SystemExit):
        mod._parse_args(["--years", "0"])


def test_parse_args_rejects_reversed_range() -> None:
    """--from が --to より後ならエラー."""
    with pytest.raises(SystemExit):
        mod._parse_args(["--from", "2026-02-01", "--to", "2026-01-01"])


def test_target_dates_years_covers_recent_five_years() -> None:
    """--years 5 は今日から5年前〜今日の全日付（両端含む）になる."""
    args = mod._parse_args(["--years", "5"])
    today = date(2026, 12, 20)
    dates = mod._target_dates(args, today=today)
    assert dates[0] == date(2021, 12, 20)
    assert dates[-1] == today
    assert len(dates) == (today - date(2021, 12, 20)).days + 1
    assert dates == sorted(dates)


def test_target_dates_years_with_end_date() -> None:
    """--years と --to 併用時は --to を終端にする."""
    args = mod._parse_args(["--years", "1", "--to", "2026-01-01"])
    dates = mod._target_dates(args)
    assert dates[0] == date(2025, 1, 1)
    assert dates[-1] == date(2026, 1, 1)


def test_target_dates_years_handles_leap_day() -> None:
    """2/29 終端でも存在しない開始日で落ちない."""
    args = mod._parse_args(["--years", "1", "--to", "2024-02-29"])
    dates = mod._target_dates(args)
    assert dates[0] == date(2023, 2, 28)
    assert dates[-1] == date(2024, 2, 29)


def test_target_dates_merges_date_and_range() -> None:
    """--date と範囲指定は重複なく昇順にまとまる."""
    args = mod._parse_args(["--date", "2026-12-10", "--from", "2026-12-09", "--to", "2026-12-11"])
    assert mod._target_dates(args) == [
        date(2026, 12, 9),
        date(2026, 12, 10),
        date(2026, 12, 11),
    ]


# ---------------------------------------------------------------------------
# 台帳・停止ガード・失敗記録の連携（_run）
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_session():
    """インメモリ SQLite のセッションとセッションファクトリを返します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess, maker
    await engine.dispose()


class _FakeSessionMaker:
    """`_run` の session_maker() を差し替えるための薄いラッパー."""

    def __init__(self, maker) -> None:
        self._maker = maker

    def __call__(self):
        return self._maker()


@contextlib.contextmanager
def _patch_run_deps(maker):
    """_run の依存（DBエンジン・EDINET APIクライアント）を差し替えるパッチ群.

    ``fetch_and_process_date`` 自体はテスト側で差し替えるため、
    ここでは実API・実DBへ触れないようにする。
    """

    class _FakeClient:
        async def search_documents(self, target_date, doc_type=2):
            return []

    client_path = (
        "app.services.data_synchronization.market_data.edinet.common."
        + "api_client.EdinetAPIClient"
    )
    with patch.object(mod, "get_engine", return_value=None), patch.object(
        mod, "async_sessionmaker", return_value=_FakeSessionMaker(maker)
    ):
        with patch(client_path, _FakeClient):
            yield


def _doc(doc_id: str) -> dict:
    return {
        "docID": doc_id,
        "docTypeCode": "350",
        "filerName": "アクティビストファンド株式会社",
        "submitDateTime": "2026-12-15 09:30",
        "docDescription": "大量保有報告書",
        "secCode": "3665",
        "withdrawalStatus": "0",
        "xbrlFlag": "1",
    }


@pytest.mark.asyncio
async def test_run_skips_processed_dates_and_records_ledger(db_session) -> None:
    """台帳で success の日付はスキップし、未処理日の結果を台帳へ記録する."""
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    ledger = LargeShareholdingFetchLedgerRepository(session)
    await ledger.upsert_day(date(2026, 12, 14), status=LEDGER_STATUS_SUCCESS)
    await session.commit()

    calls: list[date] = []

    async def _fake_fetch_and_process(
        self, target_date, *, api_client=None, target_date_marker=None
    ):
        calls.append(target_date)
        return LargeShareholdingBatchResult(documents_total=1, documents_processed=1)

    args = mod._parse_args(["--from", "2026-12-14", "--to", "2026-12-15"])
    with patch.object(
        service_mod.LargeShareholdingService, "fetch_and_process_date", _fake_fetch_and_process
    ):
        with _patch_run_deps(maker):
            exit_code = await mod._run(args)

    assert exit_code == 0
    assert calls == [date(2026, 12, 15)]

    async with maker() as check:
        rows = (
            (
                await check.execute(
                    select(LargeShareholdingFetchLedger).order_by(
                        LargeShareholdingFetchLedger.target_date
                    )
                )
            )
            .scalars()
            .all()
        )
    assert [(r.target_date, r.status) for r in rows] == [
        (date(2026, 12, 14), LEDGER_STATUS_SUCCESS),
        (date(2026, 12, 15), LEDGER_STATUS_SUCCESS),
    ]


@pytest.mark.asyncio
async def test_run_stops_on_rate_limit_and_marks_ledger_stopped(db_session) -> None:
    """403/429 相当で全体を停止し、終了コード1・台帳 stopped を残す."""
    session, maker = db_session
    calls: list[date] = []

    async def _fake_fetch_and_process(
        self, target_date, *, api_client=None, target_date_marker=None
    ):
        calls.append(target_date)
        if target_date == date(2026, 12, 14):
            raise LargeShareholdingRateLimitError("429 Too Many Requests", status_code=429)
        return LargeShareholdingBatchResult(documents_total=1, documents_processed=1)

    args = mod._parse_args(["--from", "2026-12-13", "--to", "2026-12-15"])
    with patch.object(
        service_mod.LargeShareholdingService, "fetch_and_process_date", _fake_fetch_and_process
    ):
        with _patch_run_deps(maker):
            exit_code = await mod._run(args)

    assert exit_code == 1
    # 13日は成功、14日で停止し、15日は実行しない。
    assert calls == [date(2026, 12, 13), date(2026, 12, 14)]

    async with maker() as check:
        rows = (
            (
                await check.execute(
                    select(LargeShareholdingFetchLedger).order_by(
                        LargeShareholdingFetchLedger.target_date
                    )
                )
            )
            .scalars()
            .all()
        )
    assert [(r.target_date, r.status) for r in rows] == [
        (date(2026, 12, 13), LEDGER_STATUS_SUCCESS),
        (date(2026, 12, 14), LEDGER_STATUS_STOPPED),
    ]
    assert "429" in (rows[1].error_message or "")


@pytest.mark.asyncio
async def test_run_rerun_after_stop_resumes_from_stopped_date(db_session) -> None:
    """停止後の再実行は stopped の日付から再試行する（success はスキップ）."""
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    ledger = LargeShareholdingFetchLedgerRepository(session)
    await ledger.upsert_day(date(2026, 12, 13), status=LEDGER_STATUS_SUCCESS)
    await ledger.upsert_day(date(2026, 12, 14), status=LEDGER_STATUS_STOPPED)
    await session.commit()

    calls: list[date] = []

    async def _fake_fetch_and_process(
        self, target_date, *, api_client=None, target_date_marker=None
    ):
        calls.append(target_date)
        return LargeShareholdingBatchResult(documents_total=1, documents_processed=1)

    args = mod._parse_args(["--from", "2026-12-13", "--to", "2026-12-14"])
    with patch.object(
        service_mod.LargeShareholdingService, "fetch_and_process_date", _fake_fetch_and_process
    ):
        with _patch_run_deps(maker):
            exit_code = await mod._run(args)

    assert exit_code == 0
    assert calls == [date(2026, 12, 14)]

    async with maker() as check:
        row = await check.scalar(
            select(LargeShareholdingFetchLedger).where(
                LargeShareholdingFetchLedger.target_date == date(2026, 12, 14)
            )
        )
    assert row is not None and row.status == LEDGER_STATUS_SUCCESS


@pytest.mark.asyncio
async def test_run_no_resume_reprocesses_everything(db_session) -> None:
    """--no-resume は処理済みでも全件再処理する."""
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    ledger = LargeShareholdingFetchLedgerRepository(session)
    await ledger.upsert_day(date(2026, 12, 13), status=LEDGER_STATUS_SUCCESS)
    await session.commit()

    calls: list[date] = []

    async def _fake_fetch_and_process(
        self, target_date, *, api_client=None, target_date_marker=None
    ):
        calls.append(target_date)
        return LargeShareholdingBatchResult(documents_total=1, documents_processed=1)

    args = mod._parse_args(["--from", "2026-12-13", "--to", "2026-12-13", "--no-resume"])
    with patch.object(
        service_mod.LargeShareholdingService, "fetch_and_process_date", _fake_fetch_and_process
    ):
        with _patch_run_deps(maker):
            exit_code = await mod._run(args)

    assert exit_code == 0
    assert calls == [date(2026, 12, 13)]


@pytest.mark.asyncio
async def test_run_records_document_failures_in_failure_table(db_session) -> None:
    """書類単位の失敗が失敗記録テーブルへ残り、日台帳は failed になる."""
    session, maker = db_session

    async def _fake_fetch_and_process(
        self, target_date, *, api_client=None, target_date_marker=None
    ):
        summary = LargeShareholdingBatchResult(documents_total=1, documents_processed=1)
        doc = {**_doc("S100009ZZZ"), "_target_date": target_date.isoformat()}
        await self._record_failure(doc, "ExtractionError", "no xbrl found")
        summary.failed_documents["S100009ZZZ"] = "no xbrl found"
        summary.failed_details["S100009ZZZ"] = ("ExtractionError", "no xbrl found")
        return summary

    args = mod._parse_args(["--date", "2026-12-15"])
    with patch.object(
        service_mod.LargeShareholdingService, "fetch_and_process_date", _fake_fetch_and_process
    ):
        with _patch_run_deps(maker):
            exit_code = await mod._run(args)

    assert exit_code == 0

    async with maker() as check:
        failure_count = await check.scalar(
            select(func.count()).select_from(LargeShareholdingFetchFailure)
        )
        failure = await check.scalar(select(LargeShareholdingFetchFailure))
        ledger = await check.scalar(select(LargeShareholdingFetchLedger))
    assert failure_count == 1
    assert failure is not None
    assert failure.doc_id == "S100009ZZZ"
    assert failure.error_type == "ExtractionError"
    assert failure.target_date == date(2026, 12, 15)
    assert ledger is not None
    assert ledger.status == LEDGER_STATUS_FAILED
    assert ledger.documents_failed == 1

@pytest.mark.asyncio
async def test_run_with_db_lock_retry_reapplies_operation_on_locked_commit(
    db_session,
) -> None:
    """commit の database is locked で rollback 後に operation から再適用される。"""
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    repo = LargeShareholdingFetchLedgerRepository(session)
    real_commit = session.commit
    attempts = {"n": 0}

    async def _flaky_commit():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OperationalError("BEGIN", {}, Exception("database is locked"))
        return await real_commit()

    async def _save() -> None:
        await repo.upsert_day(
            date(2026, 12, 20),
            status=LEDGER_STATUS_SUCCESS,
            documents_total=3,
            documents_processed=2,
            records_inserted=5,
            records_skipped_duplicate=1,
            documents_failed=0,
            error_message=None,
        )

    with patch.object(mod.asyncio, "sleep", return_value=None):
        with patch.object(session, "commit", side_effect=_flaky_commit):
            await mod._run_with_db_lock_retry(
                session, label="test-lock-commit", operation=_save
            )

    assert attempts["n"] == 2

    # 別セッションで読み直し、rollback で消えた保留分が再適用されて保存されていることを確認する。
    async with maker() as check:
        row = await check.scalar(
            select(LargeShareholdingFetchLedger).where(
                LargeShareholdingFetchLedger.target_date == date(2026, 12, 20)
            )
        )
    assert row is not None
    assert row.status == LEDGER_STATUS_SUCCESS
    assert row.documents_total == 3
    assert row.documents_processed == 2
    assert row.records_inserted == 5
    assert row.records_skipped_duplicate == 1
    assert row.documents_failed == 0
    assert row.error_message is None


@pytest.mark.asyncio
async def test_run_with_db_lock_retry_reapplies_operation_on_locked_flush(
    db_session,
) -> None:
    """upsert_day 内の flush で database is locked が起きても再適用して保存される。

    実セッション＋実データで検証する（attempt回数だけを見ない）。
    """
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    repo = LargeShareholdingFetchLedgerRepository(session)
    real_flush = session.flush
    attempts = {"n": 0}

    async def _flaky_flush(*args, **kwargs):
        attempts["n"] += 1
        # 1回目の upsert_day が呼ぶ flush だけを失敗させる。
        if attempts["n"] == 1:
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        return await real_flush(*args, **kwargs)

    async def _save() -> None:
        await repo.upsert_day(
            date(2023, 5, 20),
            status=LEDGER_STATUS_FAILED,
            documents_total=10,
            documents_processed=4,
            records_inserted=2,
            records_skipped_duplicate=1,
            documents_failed=1,
            error_message="S100TEST: ExtractionError",
        )

    with patch.object(mod.asyncio, "sleep", return_value=None):
        with patch.object(session, "flush", side_effect=_flaky_flush):
            await mod._run_with_db_lock_retry(
                session, label="test-lock-flush", operation=_save
            )

    assert attempts["n"] >= 2

    # 実DBを読み直して、台帳行が正しい値で保存されていることを確認する。
    async with maker() as check:
        row = await check.scalar(
            select(LargeShareholdingFetchLedger).where(
                LargeShareholdingFetchLedger.target_date == date(2023, 5, 20)
            )
        )
    assert row is not None
    assert row.status == LEDGER_STATUS_FAILED
    assert row.documents_total == 10
    assert row.documents_processed == 4
    assert row.records_inserted == 2
    assert row.records_skipped_duplicate == 1
    assert row.documents_failed == 1
    assert row.error_message == "S100TEST: ExtractionError"


@pytest.mark.asyncio
async def test_run_with_db_lock_retry_rolls_back_before_reraise(db_session) -> None:
    """ロック以外のエラーでも rollback して PendingRollbackError を連鎖させない。"""
    session, maker = db_session
    from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
        LargeShareholdingFetchLedgerRepository,
    )

    repo = LargeShareholdingFetchLedgerRepository(session)

    async def _save_then_boom() -> None:
        await repo.upsert_day(date(2026, 12, 21), status=LEDGER_STATUS_SUCCESS)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await mod._run_with_db_lock_retry(
            session, label="test-boom", operation=_save_then_boom
        )

    # rollback 済みのため、途中で add した行は残らない。
    async with maker() as check:
        result = await check.scalar(
            select(func.count()).select_from(LargeShareholdingFetchLedger)
        )
    assert result == 0
