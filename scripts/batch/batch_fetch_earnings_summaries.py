"""バッチスクリプト: 決算短信サマリー XBRL を取得・抽出して追記保存します.

JPX 恒久アーカイブ（www2.jpx.co.jp/disc/...）から決算短信 XBRL ZIP を取得し、
Summary Inline XBRL から数値を抽出して earnings_summary_snapshot へ
時点整合・追記専用に蓄積します。訂正開示は上書きしません。

使い方:
    # カテゴリ earnings の未処理イベントを処理
    python -m scripts.batch.batch_fetch_earnings_summaries --mode pending

    # 指定証券コードの earnings イベントを処理
    python -m scripts.batch.batch_fetch_earnings_summaries \
        --mode sec-code --sec-code 7522

    # 対象期間の下限（開示日ベース）を指定して未処理イベントを処理
    # （JPX恒久アーカイブは2021年11月分以降が取得可能）
    python -m scripts.batch.batch_fetch_earnings_summaries \
        --mode pending --min-disclosed-date 2021-11-01

    # 指定イベントIDを処理
    python -m scripts.batch.batch_fetch_earnings_summaries \
        --mode event-id --event-id 12345

注意:
    - 遡及取得の実実行は基盤整備（PR-B）では行いません。運用時は事前に
      件数と時間帯を確認してください（最低0.5秒間隔、403/429で停止）。
    - 生 XBRL ZIP は --raw-dir（既定: EARNINGS_XBRL_RAW_DIR）に保存されます。
    - 欠損（抽出できない項目）は missing_* としてログ・標準出力に集計されます。
    - 抽出に失敗したイベントは disclosure_extraction_failure に記録され、
      pending 判定から除外されます（再試行するには失敗記録を削除します）。
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, time
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.market_data.disclosure import (
    CATEGORY_EARNINGS,
    EXTRACT_KIND_EARNINGS_SUMMARY,
    DisclosureEvent,
    DisclosureExtractionFailure,
)
from app.services.market_data.disclosure.earnings_summary_service import EarningsSummaryService
from app.services.market_data.disclosure.jpx_archive_service import (
    MIN_INTERVAL_SECONDS,
    JpxArchiveService,
    JpxRateLimitError,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch earnings summary XBRL into earnings_summary_snapshot table"
    )
    parser.add_argument(
        "--mode",
        choices=("pending", "sec-code", "event-id"),
        default="pending",
        help="取得モード: pending（未処理）/ sec-code（銘柄指定）/ event-id（ID指定）",
    )
    parser.add_argument(
        "--sec-code",
        type=str,
        default=None,
        help="--mode sec-code の対象証券コード（4桁）",
    )
    parser.add_argument(
        "--event-id",
        type=int,
        default=None,
        help="--mode event-id の対象 disclosure_event.id",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="1回で処理する最大件数（既定 100）",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="JPX取得間隔の最小値（秒）。未指定時は設定値（既定 0.5 秒）",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=None,
        help="生 XBRL ZIP の保存先。未指定時は EARNINGS_XBRL_RAW_DIR 設定",
    )
    parser.add_argument(
        "--min-disclosed-date",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="対象期間の下限（開示日ベース）。指定日より前の開示は処理しません"
        "（pending / sec-code モードに適用）",
    )
    args = parser.parse_args(argv)
    if args.mode == "sec-code" and args.sec_code is None:
        parser.error("--mode sec-code requires --sec-code")
    if args.mode == "event-id" and args.event_id is None:
        parser.error("--mode event-id requires --event-id")
    if args.limit < 1:
        parser.error("--limit must be >= 1")
    return args


def _min_disclosed_at(args: argparse.Namespace) -> Optional[datetime]:
    """``--min-disclosed-date`` を開示日時の下限（当日0時）に変換します."""
    min_date = getattr(args, "min_disclosed_date", None)
    if min_date is None:
        return None
    return datetime.combine(min_date, time.min)


async def _load_events(session: AsyncSession, args: argparse.Namespace) -> list[DisclosureEvent]:
    """処理対象イベントを読み込みます."""
    if args.mode == "event-id":
        result = await session.execute(
            select(DisclosureEvent).where(DisclosureEvent.id == args.event_id)
        )
        event = result.scalar_one_or_none()
        return [event] if event is not None else []
    min_disclosed_at = _min_disclosed_at(args)
    if args.mode == "sec-code":
        stmt = select(DisclosureEvent).where(
            DisclosureEvent.sec_code == args.sec_code,
            DisclosureEvent.category == CATEGORY_EARNINGS,
        )
        if min_disclosed_at is not None:
            stmt = stmt.where(DisclosureEvent.disclosed_at >= min_disclosed_at)
        result = await session.execute(
            stmt.order_by(DisclosureEvent.disclosed_at.asc()).limit(args.limit)
        )
        return list(result.scalars().all())
    # pending: earnings かつ XBRL URL あり、かつスナップショット未作成、
    # かつ失敗記録の無いもの。スナップショット有無・失敗有無はサブクエリで判定します。
    from app.models.market_data.disclosure import EarningsSummarySnapshot

    stmt = select(DisclosureEvent).where(
        DisclosureEvent.category == CATEGORY_EARNINGS,
        DisclosureEvent.xbrl_url.isnot(None),
        ~select(EarningsSummarySnapshot.id)
        .where(EarningsSummarySnapshot.disclosure_event_id == DisclosureEvent.id)
        .exists(),
        ~select(DisclosureExtractionFailure.id)
        .where(
            DisclosureExtractionFailure.disclosure_event_id == DisclosureEvent.id,
            DisclosureExtractionFailure.extract_kind == EXTRACT_KIND_EARNINGS_SUMMARY,
        )
        .exists(),
    )
    if min_disclosed_at is not None:
        stmt = stmt.where(DisclosureEvent.disclosed_at >= min_disclosed_at)
    result = await session.execute(
        stmt.order_by(DisclosureEvent.disclosed_at.asc()).limit(args.limit)
    )
    return list(result.scalars().all())


async def _failed_total(session: AsyncSession) -> int:
    """この抽出の失敗記録の累計件数を返します（後から数えられるようにするため）."""
    from app.repositories.market_data.disclosure import (
        DisclosureExtractionFailureRepository,
    )

    counts = await DisclosureExtractionFailureRepository(session).count_by_kind()
    return counts.get(EXTRACT_KIND_EARNINGS_SUMMARY, 0)


async def _run(args: argparse.Namespace) -> int:
    """取得・抽出・保存を実行し、終了コードを返します."""
    settings = get_settings()
    min_interval = (
        args.min_interval
        if args.min_interval is not None
        else settings.EARNINGS_MIN_INTERVAL_SECONDS
    )
    if min_interval < MIN_INTERVAL_SECONDS:
        min_interval = MIN_INTERVAL_SECONDS
    raw_dir = args.raw_dir
    if raw_dir is None and settings.EARNINGS_XBRL_RAW_DIR:
        raw_dir = Path(settings.EARNINGS_XBRL_RAW_DIR)

    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        events = await _load_events(session, args)
        if not events:
            failed_total = await _failed_total(session)
            print(f"processed=0 inserted=0 missing=0 errors=0 failed_recorded={failed_total}")
            return 0
        archive_service = JpxArchiveService(
            min_interval_seconds=min_interval,
            raw_dir=raw_dir,
        )
        service = EarningsSummaryService(session, archive_service)
        try:
            result = await service.process_events(events)
        except JpxRateLimitError as exc:
            logger.error("JPX rate limit: %s", exc)
            await session.rollback()
            return 1
        logger.info(
            "Earnings summary batch done: processed=%s inserted=%s missing_events=%s "
            "missing_fields=%s errors=%s stopped_early=%s",
            result.events_processed,
            result.snapshots_inserted,
            len(result.missing_by_event),
            result.missing_total_count,
            result.error_count,
            result.stopped_early,
        )
        failed_total = await _failed_total(session)
        print(
            f"processed={result.events_processed} inserted={result.snapshots_inserted} "
            f"missing_events={len(result.missing_by_event)} "
            f"missing_fields={result.missing_total_count} "
            f"errors={result.error_count} stopped_early={result.stopped_early} "
            f"failed_recorded={failed_total}"
        )
        for event_id, fields in sorted(result.missing_by_event.items()):
            print(f"missing event_id={event_id} fields={','.join(fields)}")
        for event_id, error in sorted(result.failed_events.items()):
            print(f"failed event_id={event_id} error={error}")
        return 1 if result.stopped_early else 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
