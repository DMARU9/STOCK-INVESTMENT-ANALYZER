"""バッチスクリプト: 自己株式開示 PDF を取得・抽出して追記保存します.

自己株式開示（取得枠決定・取得状況・終了・消却）の PDF を TDnet の
``document_url`` から取得し、pdftotext -layout でテキスト化して抽出します。
結果は ``buyback_disclosure`` へ時点整合・追記専用に蓄積します。
訂正開示は上書きしません（自己株式開示には XBRL が存在しません）。

使い方:
    # カテゴリ buyback_decision / buyback_status の未処理イベントを処理
    python -m scripts.batch.batch_fetch_buyback_disclosures --mode pending

    # 指定証券コードの自己株式イベントを処理
    python -m scripts.batch.batch_fetch_buyback_disclosures \
        --mode sec-code --sec-code 4666

    # 指定イベントIDを処理
    python -m scripts.batch.batch_fetch_buyback_disclosures \
        --mode event-id --event-id 12345

注意:
    - 遡及取得の実実行は基盤整備（PR-C）では行いません。運用時は事前に
      件数と時間帯を確認してください（最低0.5秒間隔、403/429で停止）。
    - PDF 変換には pdftotext（poppler-utils）が必要です。
    - 欠損（抽出できない項目）は missing_* としてログ・標準出力に集計されます。
"""

from __future__ import annotations

import argparse
import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.market_data.disclosure import (
    CATEGORY_BUYBACK_DECISION,
    CATEGORY_BUYBACK_STATUS,
    BuybackDisclosure,
    DisclosureEvent,
)
from app.services.market_data.disclosure.buyback_service import (
    MIN_INTERVAL_SECONDS,
    BuybackService,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 対象カテゴリ（自己株式の取得枠決定／取得状況。消却は表題から other に
# 分類される場合があるため、消却を含む開示は event-id モードで処理します）。
BUYBACK_CATEGORIES = (CATEGORY_BUYBACK_DECISION, CATEGORY_BUYBACK_STATUS)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch buyback disclosure PDFs into buyback_disclosure table"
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
    args = parser.parse_args(argv)
    if args.mode == "sec-code" and args.sec_code is None:
        parser.error("--mode sec-code requires --sec-code")
    if args.mode == "event-id" and args.event_id is None:
        parser.error("--mode event-id requires --event-id")
    if args.limit < 1:
        parser.error("--limit must be >= 1")
    return args


async def _load_events(session: AsyncSession, args: argparse.Namespace) -> list[DisclosureEvent]:
    """処理対象イベントを読み込みます."""
    if args.mode == "event-id":
        result = await session.execute(
            select(DisclosureEvent).where(DisclosureEvent.id == args.event_id)
        )
        event = result.scalar_one_or_none()
        return [event] if event is not None else []
    if args.mode == "sec-code":
        result = await session.execute(
            select(DisclosureEvent)
            .where(
                DisclosureEvent.sec_code == args.sec_code,
                DisclosureEvent.category.in_(BUYBACK_CATEGORIES),
            )
            .order_by(DisclosureEvent.disclosed_at.asc())
            .limit(args.limit)
        )
        return list(result.scalars().all())
    # pending: 自己株式カテゴリかつ PDF URL あり、かつ開示レコード未作成のもの。
    result = await session.execute(
        select(DisclosureEvent)
        .where(
            DisclosureEvent.category.in_(BUYBACK_CATEGORIES),
            DisclosureEvent.document_url.isnot(None),
            ~select(BuybackDisclosure.id)
            .where(BuybackDisclosure.disclosure_event_id == DisclosureEvent.id)
            .exists(),
        )
        .order_by(DisclosureEvent.disclosed_at.asc())
        .limit(args.limit)
    )
    return list(result.scalars().all())


async def _run(args: argparse.Namespace) -> int:
    """取得・抽出・保存を実行し、終了コードを返します."""
    settings = get_settings()
    min_interval = (
        args.min_interval
        if args.min_interval is not None
        else settings.BUYBACK_MIN_INTERVAL_SECONDS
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
            print("processed=0 inserted=0 missing=0 errors=0")
            return 0
        service = BuybackService(session, min_interval_seconds=min_interval)
        result = await service.process_events(events)
        logger.info(
            "Buyback batch done: processed=%s inserted=%s missing_events=%s "
            "missing_fields=%s errors=%s stopped_early=%s",
            result.events_processed,
            result.records_inserted,
            len(result.missing_by_event),
            result.missing_total_count,
            result.error_count,
            result.stopped_early,
        )
        print(
            f"processed={result.events_processed} inserted={result.records_inserted} "
            f"missing_events={len(result.missing_by_event)} "
            f"missing_fields={result.missing_total_count} "
            f"errors={result.error_count} stopped_early={result.stopped_early}"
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
