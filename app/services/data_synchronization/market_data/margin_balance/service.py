"""銘柄別信用取引残高の日次同期サービス.

公表ページに載っている日次 PDF のうち、まだ蓄積していない対象日
（＋直近の再確認対象日）を取得して保存します。

- 初回は「取れる5営業日分を全部取る」ため、公表ページ上の全日付を対象にします。
- 日次バッチでは ``pending_days`` 分の直近日付を毎回再確認します
  （遅延公表・差し替えの追従。SHA256 が同じならスキップされます）。
- 公表ページから日付が1件も取れない場合、明示指定日が公表ページに無い場合は
  ``JpxMarginAvailabilityError`` を送出して異常終了します
  （黙って0件成功にしません。ページ構造の変化・指定ミスを可視化するため）。
- 403/429 が続いた場合は ``JpxMarginRateLimitError`` を送出して中止します。

基準日（today）は JST の日付です。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import List, Optional, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.data_synchronization.market_data.margin_balance.jpx_margin_fetcher import (
    JpxMarginAvailabilityError,
    JpxMarginFetcher,
    JpxMarginPdf,
    JpxMarginRateLimitError,
)
from app.services.data_synchronization.market_data.margin_balance.saver import (
    MarginBalanceSaver,
    MarginDocumentResult,
)
from app.repositories.market_data.margin_balance import MarginBalanceDocumentRepository
from app.utils.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _today_jst() -> date:
    """現在日付（JST）を返します.

    JPX の対象日は JST の申込日基準のため、サーバーのタイムゾーンに
    左右されないよう JST で判定します（UTC の深夜帯で前日扱いにならない）。
    """
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


@dataclass
class MarginSyncSummary:
    """バッチ全体の集計結果."""

    available_dates: List[date] = field(default_factory=list)
    attempted_dates: List[date] = field(default_factory=list)
    results: List[MarginDocumentResult] = field(default_factory=list)

    @property
    def ingested(self) -> List[MarginDocumentResult]:
        """新規に蓄積した日付の結果."""
        return [r for r in self.results if r.status == "ingested"]

    @property
    def unchanged(self) -> List[MarginDocumentResult]:
        """内容が同じでスキップした日付の結果."""
        return [r for r in self.results if r.status == "unchanged"]

    @property
    def failed(self) -> List[MarginDocumentResult]:
        """失敗した日付の結果."""
        return [r for r in self.results if r.status == "failed"]

    def to_dict(self) -> dict:
        """ログ・レポート用の辞書に変換します."""
        return {
            "available_dates": [d.isoformat() for d in self.available_dates],
            "attempted_dates": [d.isoformat() for d in self.attempted_dates],
            "ingested": [
                {
                    "target_date": r.target_date.isoformat(),
                    "revision": r.revision,
                    "issue_count": r.issue_count,
                    "inserted_rows": r.inserted_rows,
                }
                for r in self.ingested
            ],
            "unchanged_dates": [r.target_date.isoformat() for r in self.unchanged],
            "failed": [
                {
                    "target_date": r.target_date.isoformat(),
                    "error": r.error,
                }
                for r in self.failed
            ],
            "warnings": [
                {"target_date": r.target_date.isoformat(), "warnings": r.warnings}
                for r in self.results
                if r.warnings
            ],
        }


def select_target_dates(
    available: Sequence[date],
    existing: Sequence[date],
    pending_days: int,
    today: Optional[date] = None,
) -> List[date]:
    """取得対象の日付を選びます.

    - 未蓄積の日付はすべて対象（初回の「取れる分を全部」）。
    - 蓄積済みでも直近 ``pending_days`` 営業日以内の日付は再確認対象
      （遅延公表・差し替えの追従。内容が同じなら保存側でスキップ）。
    - ``today`` 以降の日付は対象外。

    Args:
        available: 公表ページにある日付
        existing: 蓄積済みの日付
        pending_days: 再確認する営業日数
        today: 基準日（未指定時はシステム日付）

    Returns:
        list[date]: 昇順の対象日
    """
    current = today or _today_jst()
    existing_set = set(existing)
    candidates = sorted(d for d in available if d < current)
    if not candidates:
        return []
    # 公表ページに載る日付は営業日のみ。直近 pending_days 営業日を再確認範囲にする。
    window = max(pending_days, 0)
    if window == 0:
        # 再確認しない設定では未蓄積の日付だけを取得する
        return [d for d in candidates if d not in existing_set]
    pending_since = candidates[-window] if len(candidates) >= window else candidates[0]
    selected = [
        d for d in candidates if d not in existing_set or d >= pending_since
    ]
    return selected


class MarginBalanceSyncService:
    """JPX 信用取引残高の同期サービス."""

    def __init__(
        self,
        session: AsyncSession,
        fetcher: Optional[JpxMarginFetcher] = None,
        saver: Optional[MarginBalanceSaver] = None,
        pending_days: Optional[int] = None,
    ) -> None:
        """初期化.

        Args:
            session: DB セッション
            fetcher: JPX フェッチャー（未指定時は既定設定で生成）
            saver: 保存クラス（未指定時は既定設定で生成）
            pending_days: 再確認する営業日数（未指定時は設定値）
        """
        settings = get_settings()
        self.session = session
        self.fetcher = fetcher or JpxMarginFetcher()
        self.saver = saver or MarginBalanceSaver(session)
        self.pending_days = (
            pending_days if pending_days is not None else int(settings.MARGIN_PENDING_DAYS)
        )
        self.document_repo = MarginBalanceDocumentRepository(session)

    async def sync(
        self,
        dates: Optional[Sequence[date]] = None,
        force: bool = False,
        today: Optional[date] = None,
    ) -> MarginSyncSummary:
        """公表ページの PDF を取得して蓄積します.

        Args:
            dates: 取得する日付を明示指定（未指定時は自動選定）
            force: True なら蓄積済みでも内容確認のため再取得する
            today: 基準日（テスト用。未指定時はシステム日付）

        Returns:
            MarginSyncSummary: 集計結果

        Raises:
            JpxMarginRateLimitError: 403/429 が続いた場合（バッチを止める）
            JpxMarginAvailabilityError: 公表ページから日付が1件も取れない、
                または明示指定日が公表ページに無い場合（黙って成功にしない）
        """
        available_map = await self.fetcher.list_available()
        summary = MarginSyncSummary(available_dates=sorted(available_map))

        if not available_map:
            raise JpxMarginAvailabilityError(
                message=(
                    "no daily PDF dates found on JPX index page; "
                    "the page layout may have changed"
                )
            )

        if dates is not None:
            missing = sorted(d for d in dates if d not in available_map)
            if missing:
                raise JpxMarginAvailabilityError(
                    message=(
                        f"requested date(s) not available on JPX page: {missing}; "
                        f"available: {summary.available_dates}"
                    )
                )
            targets = sorted(set(dates))
        else:
            existing = await self.document_repo.list_target_dates()
            if force:
                targets = sorted(available_map)
            else:
                targets = select_target_dates(
                    summary.available_dates, existing, self.pending_days, today
                )

        for target in targets:
            pdf = available_map[target]
            logger.info("margin_balance: fetching %s from %s", target, pdf.url)
            pdf_bytes = await self._fetch_with_retry(pdf)
            result = await self.saver.save_pdf(
                target_date=target,
                pdf_bytes=pdf_bytes,
                source_url=pdf.url,
            )
            summary.attempted_dates.append(target)
            summary.results.append(result)
        return summary

    async def _fetch_with_retry(self, pdf: JpxMarginPdf) -> bytes:
        """PDF 取得。403/429 はフェッチャー内部でバックオフし、続く場合は中止."""
        try:
            return await self.fetcher.fetch_pdf(pdf.url)
        except JpxMarginRateLimitError:
            logger.error(
                "margin_balance: rate limited at %s; stop the batch", pdf.target_date
            )
            raise
