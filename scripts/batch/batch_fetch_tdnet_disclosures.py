"""バッチスクリプト: TDnet 開示イベントを取得して DB へ追記保存します.

やのしん TDnet WEB-API（無料・キー不要）から適時開示一覧を取得し、
disclosure_event テーブルへ追記専用で蓄積します。

使い方:
    # 日次取得（最新順）
    python -m scripts.batch.batch_fetch_tdnet_disclosures --mode recent

    # 指定日の取得
    python -m scripts.batch.batch_fetch_tdnet_disclosures \
        --mode date --date 2026-12-15

    # 遡及取得（2010年〜対応。日単位に分割して取得）
    python -m scripts.batch.batch_fetch_tdnet_disclosures \
        --mode backfill --start-date 2010-01-01 --end-date 2010-01-31

    # 保存済み生 JSON の再投入（再取得なし。やのしん停止時など）
    python -m scripts.batch.batch_fetch_tdnet_disclosures \
        --mode ingest-file --payload-file data/tdnet_raw/tdnet_20100104.json

注意:
    - 遡及取得の実行は既存 EDINET 全期間再取得と競合しないよう、
      時間帯を調整してから実行してください。
    - 取得間隔は最低 0.5 秒、403/429 時はバックオフして停止します。
    - 1実行あたりの API コール数には上限（--daily-limit、既定 5000）があります。
    - 取得した一覧 JSON は --raw-json-dir に保存されます（既定: TDNET_RAW_JSON_DIR）。
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.market_data.disclosure.tdnet_service import (
    DEFAULT_MIN_INTERVAL_SECONDS,
    TdnetDisclosureService,
    TdnetFetchError,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_date(value: str) -> date:
    """YYYY-MM-DD 形式の日付文字列を date に変換します."""
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch TDnet disclosure events into disclosure_event table"
    )
    parser.add_argument(
        "--mode",
        choices=("recent", "date", "backfill", "ingest-file"),
        default="recent",
        help=(
            "取得モード: recent（最新順）/ date（指定日）/ backfill（遡及）"
            "/ ingest-file（保存済みJSON再投入）"
        ),
    )
    parser.add_argument(
        "--payload-file",
        type=Path,
        default=None,
        help="--mode ingest-file の再投入対象 JSON ファイル",
    )
    parser.add_argument(
        "--date",
        type=_parse_date,
        default=None,
        help="--mode date の対象日（YYYY-MM-DD）",
    )
    parser.add_argument(
        "--start-date",
        type=_parse_date,
        default=None,
        help="--mode backfill の開始日（YYYY-MM-DD、2010年〜）",
    )
    parser.add_argument(
        "--end-date",
        type=_parse_date,
        default=None,
        help="--mode backfill の終了日（YYYY-MM-DD）",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="API コール間隔の最小値（秒）。未指定時は設定値（既定 0.5 秒）",
    )
    parser.add_argument(
        "--daily-limit",
        type=int,
        default=None,
        help="1実行あたりの API コール数上限。未指定時は設定値（既定 5000）",
    )
    parser.add_argument(
        "--raw-json-dir",
        type=Path,
        default=None,
        help="生 JSON の保存先ディレクトリ。未指定時は TDNET_RAW_JSON_DIR 設定",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10000,
        help="1回で取得する最大件数（既定 10000）",
    )
    args = parser.parse_args(argv)
    if args.mode == "date" and args.date is None:
        parser.error("--mode date requires --date")
    if args.mode == "backfill" and (args.start_date is None or args.end_date is None):
        parser.error("--mode backfill requires --start-date and --end-date")
    if args.mode == "backfill" and args.start_date > args.end_date:
        parser.error("--start-date must be before or equal to --end-date")
    if args.mode == "ingest-file" and args.payload_file is None:
        parser.error("--mode ingest-file requires --payload-file")
    return args


async def _run(args: argparse.Namespace) -> int:
    """取得を実行し、終了コードを返します."""
    settings = get_settings()
    min_interval = (
        args.min_interval if args.min_interval is not None else settings.TDNET_MIN_INTERVAL_SECONDS
    )
    if min_interval < DEFAULT_MIN_INTERVAL_SECONDS:
        min_interval = DEFAULT_MIN_INTERVAL_SECONDS
    daily_limit = (
        args.daily_limit if args.daily_limit is not None else settings.TDNET_DAILY_API_LIMIT
    )
    raw_json_dir = args.raw_json_dir
    if raw_json_dir is None and settings.TDNET_RAW_JSON_DIR:
        raw_json_dir = Path(settings.TDNET_RAW_JSON_DIR)

    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        service = TdnetDisclosureService(
            session,
            min_interval_seconds=min_interval,
            daily_limit=daily_limit,
            raw_json_dir=raw_json_dir,
        )
        try:
            if args.mode == "recent":
                result = await service.fetch_recent(limit=args.limit)
            elif args.mode == "date":
                result = await service.fetch_date(args.date)
            elif args.mode == "ingest-file":
                result = await service.ingest_payload_file(args.payload_file)
            else:
                result = await service.fetch_date_range(args.start_date, args.end_date)
        except TdnetFetchError as exc:
            # fetch_date_range は日ごとにコミット済みのため、成功分は保持されます。
            # 未コミット分（失敗した日）のみを取り消します。
            logger.error("TDnet fetch failed (committed progress kept): %s", exc)
            await session.rollback()
            return 1
        await session.commit()
        logger.info(
            "TDnet fetch done: fetched=%s inserted=%s skipped_duplicates=%s " "raw_json=%s",
            result.fetched,
            result.inserted,
            result.skipped_duplicates,
            [str(p) for p in result.raw_json_paths],
        )
        print(
            f"fetched={result.fetched} inserted={result.inserted} "
            f"skipped_duplicates={result.skipped_duplicates}"
        )
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
