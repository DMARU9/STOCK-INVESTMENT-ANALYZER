"""バッチスクリプト: EDINET 大量保有報告書を取得・抽出して追記保存します.

EDINET API（既存の ``EdinetAPIClient`` と同一の Subscription-Key を流用）で
書類一覧から大量保有報告書・変更報告書（書類種別コード 350）および訂正版
（360）を拾い、書類取得APIで XBRL ZIP を取得して ``large_shareholding_event``
へ時点整合・追記専用に蓄積します。訂正版は上書きしません。

長期の遡及取得（数日級）向けに次の仕組みを持ちます:

- 日付台帳（``large_shareholding_fetch_ledger``）: 成功した日付を記録し、
  同じ日付範囲の再実行では処理済みをスキップします（既定）。
  ``--retry-failed`` で成功以外（failed/stopped）を再試行、
  ``--no-resume`` でスキップせず全件再処理します。
- 書類単位の失敗記録（``large_shareholding_fetch_failure``）: 失敗理由を
  追記し、後から error_type / doc_id / 日付で数えられます。
- 停止ガード: 403/429 相当（レート制限・アクセス拒否）では全体を停止し、
  終了コード 1 を返します。残りの日付は次回の再実行で続きから処理されます。

使い方:
    # 指定日（提出日）の大量保有報告書を処理
    python -m scripts.batch.batch_fetch_large_shareholdings --date 2026-12-15

    # 日付範囲（from〜to、両端含む）を処理
    python -m scripts.batch.batch_fetch_large_shareholdings \
        --from 2026-12-01 --to 2026-12-15

    # 直近5年分（今日から5年前〜今日）を日付範囲で指定
    python -m scripts.batch.batch_fetch_large_shareholdings --years 5

    # 中断後に同じコマンドを再実行（成功済みの日付は自動でスキップ）
    python -m scripts.batch.batch_fetch_large_shareholdings --years 5

注意:
    - 実行は事前に件数と時間帯を確認してください（最低0.5秒間隔）。
    - 欠損（抽出できない項目）は missing_* としてログ・標準出力に集計されます。
    - 書類種別コードの根拠はサービスモジュール
      （large_shareholding_service）の docstring を参照してください。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.market_data.disclosure import (
    LEDGER_STATUS_FAILED,
    LEDGER_STATUS_STOPPED,
    LEDGER_STATUS_SUCCESS,
)
from app.repositories.market_data.disclosure.large_shareholding_fetch_failure_repository import (
    LargeShareholdingFetchFailureRepository,
)
from app.repositories.market_data.disclosure.large_shareholding_fetch_ledger_repository import (
    LargeShareholdingFetchLedgerRepository,
)
from app.services.market_data.disclosure.large_shareholding_service import (
    MIN_INTERVAL_SECONDS,
    LargeShareholdingService,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 失敗理由を台帳・失敗記録に残す際の最大長（DB の Text を圧迫しないため）。
_MAX_ERROR_MESSAGE_LENGTH = 2000

# DBロック待機（SQLite "database is locked"）の再試行設定。
_DB_LOCK_MAX_ATTEMPTS = 5
_DB_LOCK_BASE_SLEEP_SECONDS = 0.5


def _is_db_lock_error(exc: BaseException) -> bool:
    """SQLite の database is locked を判定します."""
    if not isinstance(exc, OperationalError):
        msg = str(exc).lower()
        return "database is locked" in msg or "database is busy" in msg
    msg = str(getattr(exc, "orig", exc)).lower()
    return "database is locked" in msg or "database is busy" in msg


async def _run_with_db_lock_retry(
    session: AsyncSession,
    *,
    label: str,
    operation,
) -> None:
    """DB ロック時に rollback して操作を再適用し、commit まで再試行します.

    ``operation`` は台帳/失敗記録の upsert・add・flush など、commit 前に必要な
    保留変更を組み立てる非同期 callable です。SQLite の database is locked は
    flush または commit で発生しうるため、ロック時は rollback で保留変更を
    破棄したうえで ``operation`` からやり直して commit します。
    """
    for attempt in range(1, _DB_LOCK_MAX_ATTEMPTS + 1):
        try:
            await operation()
            await session.commit()
            return
        except Exception as exc:  # noqa: BLE001 - lock判定のため広く捕捉
            await session.rollback()
            if not _is_db_lock_error(exc) or attempt >= _DB_LOCK_MAX_ATTEMPTS:
                raise
            wait = min(_DB_LOCK_BASE_SLEEP_SECONDS * (2 ** (attempt - 1)), 8.0)
            logger.warning(
                "DB locked (%s). retrying in %.1fs (%s/%s): %s",
                label,
                wait,
                attempt,
                _DB_LOCK_MAX_ATTEMPTS,
                exc,
            )
            await asyncio.sleep(wait)


def _parse_date(text: str) -> date:
    """YYYY-MM-DD 形式を date に変換します."""
    return date.fromisoformat(text)


def _truncate(text: str) -> str:
    """失敗理由を保存用に切り詰めます."""
    if len(text) <= _MAX_ERROR_MESSAGE_LENGTH:
        return text
    return text[:_MAX_ERROR_MESSAGE_LENGTH] + "...(truncated)"


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch EDINET large shareholding reports into large_shareholding_event table"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="対象日（YYYY-MM-DD、提出日）。--from/--to・--years と併用可",
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        type=str,
        default=None,
        help="期間開始日（YYYY-MM-DD、両端含む）",
    )
    parser.add_argument(
        "--to",
        dest="to_date",
        type=str,
        default=None,
        help="期間終了日（YYYY-MM-DD、両端含む。未指定時は今日）",
    )
    parser.add_argument(
        "--years",
        type=int,
        default=None,
        help="直近 N 年分（終端は --to、未指定なら今日。開始はその N 年前の同日）を対象にする",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="取得間隔の最小値（秒）。未指定時は設定値（既定 0.5 秒）",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="台帳の処理済み日付をスキップしない（全件再処理）",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="[互換用] failed/stopped の日付は既定でも再試行対象（success のみスキップ）",
    )
    args = parser.parse_args(argv)
    if args.date is None and args.from_date is None and args.years is None:
        parser.error("--date, --from/--to or --years is required")
    if (args.from_date is None) != (args.to_date is None) and args.years is None:
        parser.error("--from and --to must be used together (or use --years)")
    if args.years is not None and args.years <= 0:
        parser.error("--years must be positive")
    if args.from_date is not None and args.to_date is not None:
        if _parse_date(args.from_date) > _parse_date(args.to_date):
            parser.error("--from must be on or before --to")
    return args


def _target_dates(args: argparse.Namespace, *, today: Optional[date] = None) -> list[date]:
    """処理対象日付の一覧を返します（昇順・重複なし）."""
    dates: set[date] = set()
    if args.date is not None:
        dates.add(_parse_date(args.date))
    if args.years is not None:
        end = _parse_date(args.to_date) if args.to_date else (today or date.today())
        try:
            start = end.replace(year=end.year - args.years)
        except ValueError:
            # 2/29 など年をまたぐと存在しない日付になる場合は 2/28 に丸めます。
            start = end.replace(year=end.year - args.years, day=28)
        current = start
        while current <= end:
            dates.add(current)
            current += timedelta(days=1)
    elif args.from_date is not None and args.to_date is not None:
        current = _parse_date(args.from_date)
        end = _parse_date(args.to_date)
        while current <= end:
            dates.add(current)
            current += timedelta(days=1)
    return sorted(dates)


async def _run(args: argparse.Namespace) -> int:
    """取得・抽出・保存を実行し、終了コードを返します."""
    settings = get_settings()
    min_interval = (
        args.min_interval
        if args.min_interval is not None
        else getattr(settings, "LARGE_SHAREHOLDING_MIN_INTERVAL_SECONDS", MIN_INTERVAL_SECONDS)
    )
    if min_interval < MIN_INTERVAL_SECONDS:
        min_interval = MIN_INTERVAL_SECONDS

    from app.services.data_synchronization.market_data.edinet.common.api_client import (
        EdinetAPIClient,
    )

    # --retry-failed は互換用に受け付けます。既定の再開判定は success のみを
    # スキップするため、failed/stopped の日付はどちらでも再試行されます。

    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    api_client = EdinetAPIClient()
    target_dates = _target_dates(args)
    total_processed = 0
    total_inserted = 0
    total_duplicate = 0
    total_withdrawn = 0
    total_missing = 0
    total_errors = 0
    skipped_dates = 0
    rate_limited = False

    async with session_maker() as session:
        ledger_repo = LargeShareholdingFetchLedgerRepository(session)
        failure_repo = LargeShareholdingFetchFailureRepository(session)

        # 再開判定: 既定は success の日付をスキップする。
        # --retry-failed でも success のみスキップし、failed/stopped は再試行する。

        async def _record_failure(doc: dict, error_type: str, message: str) -> None:
            """書類単位の失敗を台帳テーブルへ追記します（日単位コミットに含める）."""
            await failure_repo.record_failure(
                date.fromisoformat(str(doc.get("_target_date"))),
                str(doc.get("docID") or "<unknown>"),
                error_type,
                _truncate(message),
                sec_code=(str(doc.get("secCode")) if doc.get("secCode") else None),
            )

        service = LargeShareholdingService(
            session,
            min_interval_seconds=min_interval,
            failure_recorder=_record_failure,
        )

        processed: set[date] = set()
        if not args.no_resume:
            processed = await ledger_repo.processed_dates(
                target_dates, status=LEDGER_STATUS_SUCCESS
            )

        for index, target_date in enumerate(target_dates, start=1):
            if target_date in processed:
                skipped_dates += 1
                logger.info("Skip processed date %s (ledger)", target_date)
                continue

            logger.info("Processing date %s (%s/%s)", target_date, index, len(target_dates))
            try:
                result = await service.fetch_and_process_date(
                    target_date,
                    api_client=api_client,
                    target_date_marker=target_date,
                )
            except Exception as exc:  # noqa: BLE001 - 失敗を台帳に残して継続/停止を判断
                from app.services.market_data.disclosure.large_shareholding_service import (
                    is_rate_limit_error,
                )

                logger.exception("Date processing failed date=%s", target_date)
                try:
                    # DBロック/OperationalError でセッションが invalid になっていても
                    # PendingRollbackError を連鎖させないよう先に rollback する。
                    await session.rollback()

                    async def _save_day_error() -> None:
                        await failure_repo.record_failure(
                            target_date=target_date,
                            doc_id="BATCH",
                            error_type=type(exc).__name__,
                            error_message=_truncate(str(exc)),
                        )
                        await ledger_repo.upsert_day(
                            target_date,
                            status=(
                                LEDGER_STATUS_STOPPED
                                if is_rate_limit_error(exc)
                                else LEDGER_STATUS_FAILED
                            ),
                            error_message=_truncate(f"{type(exc).__name__}: {exc}"),
                        )

                    # 失敗記録＋台帳更新＋commit を1再試行単位として実行する。
                    # ロック時は rollback 後に再適用して commit する。
                    await _run_with_db_lock_retry(
                        session,
                        label=f"day-error:{target_date}",
                        operation=_save_day_error,
                    )
                except Exception as record_exc:  # noqa: BLE001
                    # 失敗記録の書き込み自体がDBロック等で落ちてもバッチ全体は継続する
                    logger.error(
                        "Failed to record failure for date=%s (continuing): %s",
                        target_date,
                        record_exc,
                    )
                    await session.rollback()
                if is_rate_limit_error(exc):
                    rate_limited = True
                    break
                continue

            total_processed += result.documents_processed
            total_inserted += result.records_inserted
            total_duplicate += result.records_skipped_duplicate
            total_withdrawn += result.documents_skipped_withdrawn
            total_missing += result.missing_total_count
            total_errors += result.error_count
            for doc_id, fields in sorted(result.missing_by_doc.items()):
                print(f"missing doc_id={doc_id} fields={','.join(fields)}")
            for doc_id, error in sorted(result.failed_documents.items()):
                print(f"failed doc_id={doc_id} error={error}")

            # 日単位で台帳を更新してコミットする（中断時もここまでが残る）。
            status = LEDGER_STATUS_SUCCESS
            error_message = None
            if result.stopped_early:
                status = LEDGER_STATUS_STOPPED
                error_message = "stopped early on rate limit (403/429)"
            elif result.error_count:
                status = LEDGER_STATUS_FAILED
                first_doc, first_error = sorted(result.failed_documents.items())[0]
                error_message = _truncate(f"{first_doc}: {first_error}")

            async def _save_day_success() -> None:
                await ledger_repo.upsert_day(
                    target_date,
                    status=status,
                    documents_total=result.documents_total,
                    documents_processed=result.documents_processed,
                    records_inserted=result.records_inserted,
                    records_skipped_duplicate=result.records_skipped_duplicate,
                    documents_failed=result.error_count,
                    error_message=error_message,
                )

            # 台帳 upsert（flush含む）＋commit を1再試行単位として実行する。
            # ロック時は rollback 後に upsert から再適用して commit する。
            await _run_with_db_lock_retry(
                session,
                label=f"day:{target_date}",
                operation=_save_day_success,
            )

            if result.stopped_early:
                rate_limited = True
                logger.error("Stopping batch on rate limit at date=%s", target_date)
                break

        ledger_counts = await ledger_repo.count_by_status()
        failure_counts = await failure_repo.count_by_error_type()

    logger.info(
        "Large shareholding batch done: processed=%s inserted=%s duplicate=%s "
        "withdrawn=%s missing_fields=%s errors=%s skipped_dates=%s rate_limited=%s",
        total_processed,
        total_inserted,
        total_duplicate,
        total_withdrawn,
        total_missing,
        total_errors,
        skipped_dates,
        rate_limited,
    )
    print(
        f"processed={total_processed} inserted={total_inserted} "
        f"duplicates={total_duplicate} withdrawn={total_withdrawn} "
        f"missing={total_missing} errors={total_errors} "
        f"skipped_dates={skipped_dates}"
    )
    print(f"ledger_by_status={dict(sorted(ledger_counts.items()))}")
    print(f"failures_by_error_type={dict(sorted(failure_counts.items()))}")
    if rate_limited:
        print("stopped_on_rate_limit=1 (rerun the same command to resume)")
        return 1
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
