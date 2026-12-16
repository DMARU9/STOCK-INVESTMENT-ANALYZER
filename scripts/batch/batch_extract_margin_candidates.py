"""バッチスクリプト: 信用買い残の減少候補を抽出して表示します（読み取り専用）.

判定ルール:
  - 信用買い残（合計株数）が直近5営業日で -20% 以上減少
  - 株価の変化が +3% 未満
  - 本業黒字（営業利益 > 0）・下方修正なし
  - 株式分割による見かけの減少は除外

DB は読み取りのみで、売買指示はしません。既存データで判定できない
項目は missing に欠損理由を出します。

使い方:
    # 蓄積済みの最新日を判定
    python -m scripts.batch.batch_extract_margin_candidates

    # 対象日・時点を指定
    python -m scripts.batch.batch_extract_margin_candidates \
        --target-date 2026-12-15 --as-of "2026-12-16T09:00:00"

    # 銘柄を絞って JSON で出力
    python -m scripts.batch.batch_extract_margin_candidates \
        --sec-code 13010 --json
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.market_data.margin_balance import MarginCandidateService
from app.utils.database import get_engine, run_batch
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """CLI 引数をパースします."""
    parser = argparse.ArgumentParser(
        description="Extract margin-buy-balance decline candidates (read-only)"
    )
    parser.add_argument(
        "--target-date",
        type=date.fromisoformat,
        default=None,
        help="判定基準日 YYYY-MM-DD（既定: 蓄積済みの最新日）",
    )
    parser.add_argument(
        "--as-of",
        type=datetime.fromisoformat,
        default=None,
        help="時点整合の基準日時（JST・naive の ISO 形式。既定: 現在時刻JST）",
    )
    parser.add_argument(
        "--sec-code",
        action="append",
        default=None,
        help="対象銘柄コード（JPX 5桁、複数可）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="結果を JSON で標準出力に出す",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="表示する候補の最大件数（既定 50）",
    )
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> int:
    """候補抽出を実行し、終了コードを返します."""
    session_maker = async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        service = MarginCandidateService(session)
        try:
            report = await service.extract(
                target_date=args.target_date,
                as_of=args.as_of,
                sec_codes=args.sec_code,
            )
        except ValueError as exc:
            logger.error("candidate extraction failed: %s", exc)
            print(f"error: {exc}")
            return 1

        payload = report.to_dict()
        if args.as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        print(
            f"target_date={payload['target_date']} as_of={payload['as_of']} "
            f"candidates={payload['candidate_count']} incomplete={payload['incomplete_count']}"
        )
        for entry in payload["candidates"][: args.limit]:
            print(
                f"  CAND {entry['sec_code']} buy={entry['buy_balance_shares']} "
                f"({entry['buy_balance_change_pct']:+.1%}) "
                f"price={entry['price_change_pct']:+.1%}"
            )
        for entry in payload["incomplete"][: args.limit]:
            print(f"  MISS {entry['sec_code']} missing={','.join(entry['missing'])}")
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    """エントリポイント."""
    logging.basicConfig(level=logging.INFO)
    args = _parse_args(argv)
    return run_batch(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
