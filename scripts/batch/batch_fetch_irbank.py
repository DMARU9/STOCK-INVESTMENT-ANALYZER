"""バッチスクリプト: IRBANK 補完データ（日証金/週次信用残高/配当実績）を取り込みます.

IRBANK REST API から独自取得できない3データを新規テーブルへ蓄積します。
- 日証金貸借取引残高＋逆日歩（/v1/securities/{code}/jsf-margin-daily, period=1y）
- 週次信用残高（/v1/securities/{code}/weekly-margin-balance, period=52w）
- 配当実績（/v1/dividends, edinet_code 必須）

使い方:
    # 既定予算(800)で未取得→古い順に取り込み
    python -m scripts.batch.batch_fetch_irbank

    # 予算を指定
    python -m scripts.batch.batch_fetch_irbank --budget 200

    # 対象データ種別を限定
    python -m scripts.batch.batch_fetch_irbank --kinds jsf_margin_daily weekly_margin_balance

注意:
    - APIキーは環境変数 IRBANK_API_KEY 優先、無ければ ~/.config/irbank/api_key を読む。
      どちらも無い場合は明確なエラーで即終了する。キー値はログに出さない。
    - API上限は 1,000 req/day（MCPと合算）。429時は当日分を打ち切って正常終了する。
    - 既存テーブルは変更しない（IRBANK専用テーブルへ保存）。
    - 実行は既存の16:00 runner には組み込まない（cron登録は別途）。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.data_synchronization.market_data.irbank import (
    ALL_DATA_KINDS,
    IrbankAuthError,
    IrbankRateLimitError,
    IrbankSyncService,
)
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)

EXIT_AUTH_ERROR = 2


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch IRBANK supplemental data (JSF margin / weekly margin / dividends)")
    parser.add_argument(
        "--budget",
        type=int,
        default=800,
        help="この実行で消費する最大リクエスト数（既定: 800）",
    )
    parser.add_argument(
        "--reserve",
        type=int,
        default=200,
        help="日次上限のうち日常利用に残す件数（usage取得時に使用、既定: 200）",
    )
    parser.add_argument(
        "--kinds",
        nargs="+",
        choices=list(ALL_DATA_KINDS),
        default=list(ALL_DATA_KINDS),
        help="取り込むデータ種別（既定: 全て）",
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="ログレベル",
    )
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> int:
    session_maker = async_sessionmaker(bind=get_engine(), class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        service = IrbankSyncService(
            session,
            request_budget=args.budget,
            reserve_requests=args.reserve,
        )
        summaries = await service.run(data_kinds=args.kinds)

    rate_limited = False
    for s in summaries:
        logger.info(
            "irbank kind=%s budget=%s attempted=%s succeeded=%s failed=%s rate_limited=%s remaining_before=%s remaining_after=%s notes=%s",
            s.data_kind,
            s.budget,
            s.attempted,
            s.succeeded,
            s.failed,
            s.rate_limited,
            s.remaining_before,
            s.remaining_after,
            ",".join(s.notes),
        )
        print(
            f"[irbank] kind={s.data_kind} budget={s.budget} attempted={s.attempted} "
            f"succeeded={s.succeeded} failed={s.failed} rate_limited={s.rate_limited} "
            f"remaining_before={s.remaining_before} remaining_after={s.remaining_after} notes={','.join(s.notes)}"
        )
        rate_limited = rate_limited or s.rate_limited

    # 429 は当日分打ち切りの正常終了（台帳に残る）
    if rate_limited:
        logger.warning("IRBANK rate limit reached; stopped today's run normally.")
    return 0


def main(argv: Optional[list[str]] = None) -> None:
    args = _parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        code = run_batch(lambda: _run(args))
    except IrbankAuthError as e:
        # キー値は含めない
        logger.error("IRBANK API key is not configured/invalid: %s", e)
        print(f"[irbank] auth/config error: {e}")
        raise SystemExit(EXIT_AUTH_ERROR)
    except IrbankRateLimitError as e:
        # 想定外経路の429も正常終了扱い
        logger.warning("IRBANK rate limited (top-level): %s", e)
        print(f"[irbank] rate limited: {e}")
        raise SystemExit(0)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
