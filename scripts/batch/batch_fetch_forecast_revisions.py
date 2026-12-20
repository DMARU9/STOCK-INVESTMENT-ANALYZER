"""バッチスクリプト: 業績予想修正 XBRL を取得・抽出して追記保存します.

TDnet 業績予想修正開示の XBRL ZIP（``tse-rvfc-*`` / 配当のみ ``tse-rvdf-*``）を
TDnet の ``url_xbrl`` から直接取得し、修正前後・配当修正・修正理由を抽出して
``forecast_revision`` へ時点整合・追記専用に蓄積します。訂正開示は上書きしません。

使い方:
    # カテゴリ forecast_revision の未処理イベントを処理
    python -m scripts.batch.batch_fetch_forecast_revisions --mode pending

    # 指定証券コードの forecast_revision イベントを処理
    python -m scripts.batch.batch_fetch_forecast_revisions \
        --mode sec-code --sec-code 3449

    # 対象期間の下限（開示日ベース）を指定して未処理イベントを処理
    # （TDnet の XBRL は約5週間で消えるため、直近分のみが対象になります）
    python -m scripts.batch.batch_fetch_forecast_revisions \
        --mode pending --min-disclosed-date 2026-11-01

    # 指定イベントIDを処理
    python -m scripts.batch.batch_fetch_forecast_revisions \
        --mode event-id --event-id 12345

注意:
    - 遡及取得の実実行は基盤整備（PR-C）では行いません。運用時は事前に
      件数と時間帯を確認してください（最低0.5秒間隔、403/429で停止）。
    - 欠損（抽出できない項目）は missing_* としてログ・標準出力に集計されます。
    - 抽出に失敗したイベントは disclosure_extraction_failure に記録され、
      pending 判定から除外されます（再試行するには失敗記録を削除します）。
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.market_data.disclosure import (
    CATEGORY_FORECAST_REVISION,
    EXTRACT_KIND_FORECAST_REVISION,
    DisclosureEvent,
    DisclosureExtractionFailure,
    ForecastRevision,
)
from app.services.market_data.disclosure.forecast_revision_service import (
    MIN_INTERVAL_SECONDS,
    ForecastRevisionService,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch forecast revision XBRL into forecast_revision table"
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
        help="取得間隔の最小値（秒）。未指定時は設定値（既定 0.5 秒）",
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
            DisclosureEvent.category == CATEGORY_FORECAST_REVISION,
        )
        if min_disclosed_at is not None:
            stmt = stmt.where(DisclosureEvent.disclosed_at >= min_disclosed_at)
        result = await session.execute(
            stmt.order_by(DisclosureEvent.disclosed_at.asc()).limit(args.limit)
        )
        return list(result.scalars().all())
    # pending: forecast_revision かつ XBRL URL あり、かつ修正レコード未作成、
    # かつ失敗記録の無いもの。
    stmt = select(DisclosureEvent).where(
        DisclosureEvent.category == CATEGORY_FORECAST_REVISION,
        DisclosureEvent.xbrl_url.isnot(None),
        ~select(ForecastRevision.id)
        .where(ForecastRevision.disclosure_event_id == DisclosureEvent.id)
        .exists(),
        ~select(DisclosureExtractionFailure.id)
        .where(
            DisclosureExtractionFailure.disclosure_event_id == DisclosureEvent.id,
            DisclosureExtractionFailure.extract_kind == EXTRACT_KIND_FORECAST_REVISION,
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
    return counts.get(EXTRACT_KIND_FORECAST_REVISION, 0)


async def _run(args: argparse.Namespace) -> int:
    """取得・抽出・保存を実行し、終了コードを返します."""
    settings = get_settings()
    min_interval = (
        args.min_interval
        if args.min_interval is not None
        else settings.FORECAST_REVISION_MIN_INTERVAL_SECONDS
    )
    if min_interval < MIN_INTERVAL_SECONDS:
        min_interval = MIN_INTERVAL_SECONDS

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
        service = ForecastRevisionService(session, min_interval_seconds=min_interval)
        result = await service.process_events(events)
        logger.info(
            "Forecast revision batch done: processed=%s inserted=%s missing_events=%s "
            "missing_fields=%s errors=%s stopped_early=%s",
            result.events_processed,
            result.records_inserted,
            len(result.missing_by_event),
            result.missing_total_count,
            result.error_count,
            result.stopped_early,
        )
        failed_total = await _failed_total(session)
        print(
            f"processed={result.events_processed} inserted={result.records_inserted} "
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
