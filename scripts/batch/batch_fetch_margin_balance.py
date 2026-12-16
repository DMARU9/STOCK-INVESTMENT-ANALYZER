"""バッチスクリプト: JPX 銘柄別信用取引残高（日次）を取得・蓄積します.

JPX 公式の公表ページにある日次 PDF（``YYYYMMDD_mtall.pdf``）を取得し、
生 PDF を保存したうえで銘柄別残高を追記専用に蓄積します。

使い方:
    # 未蓄積の日付＋直近の再確認対象を取得（日次バッチ）
    python -m scripts.batch.batch_fetch_margin_balance

    # 初回: 公表ページにある全営業日分を取得
    python -m scripts.batch.batch_fetch_margin_balance --force

    # 指定日のみ取得（YYYY-MM-DD、複数可）
    python -m scripts.batch.batch_fetch_margin_balance --date 2026-12-15 --date 2026-12-14

    # 蓄積状況を表示
    python -m scripts.batch.batch_fetch_margin_balance --status

注意:
    - 取得間隔は最低1秒（MARGIN_MIN_INTERVAL_SECONDS）を守ります。
    - 403/429 が続いた場合はバックオフ後に中止します（終了コード 2）。
    - 明示指定日が公表ページに無い等で取得できない場合は異常終了します（終了コード 3）。
    - 既存テーブルは変更せず、margin_balance / margin_balance_document への
      追記のみ行います（同一内容の再取得は冪等にスキップされます）。
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import date
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.market_data.margin_balance import (
    MarginBalanceDocumentRepository,
    MarginBalanceRepository,
)
from app.services.data_synchronization.market_data.margin_balance import (
    JpxMarginAvailabilityError,
    JpxMarginRateLimitError,
    MarginBalanceSyncService,
)
from app.utils.config import get_settings
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)

#: 403/429 で中止した場合の終了コード
EXIT_RATE_LIMITED = 2

#: 公表ページに対象日が無い等で取得できない場合の終了コード（警告で正常終了しない）
EXIT_UNAVAILABLE = 3


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Fetch JPX per-issue margin trading balances (daily) and store them"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="公表ページにある全日付を対象にする（初回取得用）",
    )
    parser.add_argument(
        "--date",
        action="append",
        default=None,
        metavar="YYYY-MM-DD",
        help="対象日を指定（複数可）",
    )
    parser.add_argument(
        "--pending-days",
        type=int,
        default=None,
        help="蓄積済みでも再確認する直近営業日数（既定: MARGIN_PENDING_DAYS）",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="取得間隔の最小値（秒、最低1秒）",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="蓄積状況（対象日・銘柄数）を表示して終了",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="結果を JSON で標準出力に出す",
    )
    return parser.parse_args(argv)


async def _run_status(session: AsyncSession, as_json: bool) -> int:
    """蓄積状況を表示します."""
    balance_repo = MarginBalanceRepository(session)
    document_repo = MarginBalanceDocumentRepository(session)
    dates = await balance_repo.distinct_target_dates()
    documents = await document_repo.list_documents()
    payload = {
        "stored_date_count": len(dates),
        "stored_dates": [d.isoformat() for d in dates],
        "documents": [
            {
                "target_date": d.target_date.isoformat(),
                "revision": d.revision,
                "parsed": d.parsed,
                "raw_path": d.raw_path,
                "note": d.parse_note,
            }
            for d in documents
        ],
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"stored dates: {len(dates)}")
        for d in dates:
            print(f"  {d}")
        print(f"documents: {len(documents)}")
        for d in documents:
            print(
                f"  {d.target_date} rev={d.revision} parsed={d.parsed} "
                f"path={d.raw_path} note={d.parse_note}"
            )
    return 0


async def _run(args: argparse.Namespace) -> int:
    """取得・保存を実行し、終了コードを返します."""
    settings = get_settings()
    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        if args.status:
            return await _run_status(session, args.as_json)

        from app.services.data_synchronization.market_data.margin_balance import (
            JpxMarginFetcher,
        )

        min_interval = args.min_interval
        if min_interval is not None and min_interval < 1.0:
            logger.warning("min-interval %.2f is below 1s; using 1s", min_interval)
            min_interval = 1.0
        fetcher = (
            JpxMarginFetcher(min_interval=min_interval)
            if min_interval is not None
            else JpxMarginFetcher()
        )
        service = MarginBalanceSyncService(
            session,
            fetcher=fetcher,
            pending_days=args.pending_days,
        )
        dates = None
        if args.date:
            dates = [date.fromisoformat(d) for d in args.date]
        try:
            summary = await service.sync(dates=dates, force=args.force)
        except JpxMarginRateLimitError as exc:
            logger.error("JPX rate limited; stopping the batch: %s", exc)
            print(f"rate_limited: {exc}")
            return EXIT_RATE_LIMITED
        except JpxMarginAvailabilityError as exc:
            # 明示指定日が公表ページに無い等。警告で正常終了せず異常終了する。
            logger.error("JPX margin PDF unavailable: %s", exc)
            print(f"unavailable: {exc}")
            return EXIT_UNAVAILABLE

        payload = summary.to_dict()
        if args.as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(
                f"available={len(summary.available_dates)} "
                f"attempted={len(summary.attempted_dates)} "
                f"ingested={len(summary.ingested)} "
                f"unchanged={len(summary.unchanged)} "
                f"failed={len(summary.failed)}"
            )
            for r in summary.ingested:
                print(
                    f"  ingested {r.target_date} rev={r.revision} "
                    f"issues={r.issue_count} rows={r.inserted_rows}"
                )
            for r in summary.failed:
                print(f"  failed {r.target_date}: {r.error}")
        return 1 if summary.failed else 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
