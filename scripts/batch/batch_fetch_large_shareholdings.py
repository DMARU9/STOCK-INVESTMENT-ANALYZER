"""バッチスクリプト: EDINET 大量保有報告書を取得・抽出して追記保存します.

EDINET API（既存の ``EdinetAPIClient`` と同一の Subscription-Key を流用）で
書類一覧から大量保有報告書・変更報告書（書類種別コード 350）および訂正版
（360）を拾い、書類取得APIで XBRL ZIP を取得して ``large_shareholding_event``
へ時点整合・追記専用に蓄積します。訂正版は上書きしません。

使い方:
    # 指定日（提出日）の大量保有報告書を処理
    python -m scripts.batch.batch_fetch_large_shareholdings --date 2026-12-15

    # 日付範囲（from〜to、両端含む）を処理
    python -m scripts.batch.batch_fetch_large_shareholdings \
        --from 2026-12-01 --to 2026-12-15

注意:
    - 遡及取得の実実行は基盤整備（PR-E）では行いません。運用時は事前に
      件数と時間帯を確認してください（最低0.5秒間隔）。
    - 欠損（抽出できない項目）は missing_* としてログ・標準出力に集計されます。
    - 書類種別コードの根拠はサービスモジュール
      （large_shareholding_service）の docstring を参照してください。
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.market_data.disclosure.large_shareholding_service import (
    MIN_INTERVAL_SECONDS,
    LargeShareholdingService,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_date(text: str) -> date:
    """YYYY-MM-DD 形式を date に変換します."""
    return date.fromisoformat(text)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch EDINET large shareholding reports into large_shareholding_event table"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="対象日（YYYY-MM-DD、提出日）。--from/--to と併用可",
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
        help="期間終了日（YYYY-MM-DD、両端含む）",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="取得間隔の最小値（秒）。未指定時は設定値（既定 0.5 秒）",
    )
    args = parser.parse_args(argv)
    if args.date is None and args.from_date is None:
        parser.error("--date or --from/--to is required")
    if (args.from_date is None) != (args.to_date is None):
        parser.error("--from and --to must be used together")
    if args.from_date is not None and args.to_date is not None:
        if _parse_date(args.from_date) > _parse_date(args.to_date):
            parser.error("--from must be on or before --to")
    return args


def _target_dates(args: argparse.Namespace) -> list[date]:
    """処理対象日付の一覧を返します（昇順）."""
    if args.date is not None and args.from_date is None:
        return [_parse_date(args.date)]
    start = _parse_date(args.from_date)
    end = _parse_date(args.to_date)
    dates: list[date] = []
    current = start
    while current <= end:
        dates.append(current)
        current += timedelta(days=1)
    return dates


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

    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    api_client = EdinetAPIClient()
    total_processed = 0
    total_inserted = 0
    total_duplicate = 0
    total_withdrawn = 0
    total_missing = 0
    total_errors = 0

    async with session_maker() as session:
        service = LargeShareholdingService(session, min_interval_seconds=min_interval)
        for target_date in _target_dates(args):
            result = await service.fetch_and_process_date(target_date, api_client=api_client)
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

    logger.info(
        "Large shareholding batch done: processed=%s inserted=%s duplicate=%s "
        "withdrawn=%s missing_fields=%s errors=%s",
        total_processed,
        total_inserted,
        total_duplicate,
        total_withdrawn,
        total_missing,
        total_errors,
    )
    print(
        f"processed={total_processed} inserted={total_inserted} "
        f"duplicates={total_duplicate} withdrawn={total_withdrawn} "
        f"missing={total_missing} errors={total_errors}"
    )
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
