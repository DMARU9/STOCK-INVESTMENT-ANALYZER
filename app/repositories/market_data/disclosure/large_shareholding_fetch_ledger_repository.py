"""LargeShareholdingFetchLedger リポジトリ実装（日付台帳・upsert）.

遡及取得バッチの進捗を日付単位で記録します。同じ日付の再実行では
新しい行を増やさず既存行を更新します（1日1行）。
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import LargeShareholdingFetchLedger
from app.repositories.core.base import BaseRepository


class LargeShareholdingFetchLedgerRepository(BaseRepository[LargeShareholdingFetchLedger]):
    """LargeShareholdingFetchLedger 用リポジトリ（日付単位の upsert）."""

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=LargeShareholdingFetchLedger)

    async def get_by_date(self, target_date: date) -> Optional[LargeShareholdingFetchLedger]:
        """指定日の台帳行を返します（無ければ None）."""
        result = await self.session.execute(
            select(LargeShareholdingFetchLedger).where(
                LargeShareholdingFetchLedger.target_date == target_date
            )
        )
        return result.scalar_one_or_none()

    async def processed_dates(self, dates: Sequence[date], *, status: str) -> set[date]:
        """指定した状態で処理済みの日付集合を返します（スキップ判定用）.

        Args:
            dates: 判定対象の日付（対象期間）
            status: 処理済みとみなす状態（既定の運用は success）

        Returns:
            台帳上で ``status`` の日付の集合
        """
        if not dates:
            return set()
        result = await self.session.execute(
            select(LargeShareholdingFetchLedger.target_date).where(
                LargeShareholdingFetchLedger.target_date.in_(list(dates)),
                LargeShareholdingFetchLedger.status == status,
            )
        )
        return {row[0] for row in result.all()}

    async def upsert_day(
        self,
        target_date: date,
        *,
        status: str,
        documents_total: int = 0,
        documents_processed: int = 0,
        records_inserted: int = 0,
        records_skipped_duplicate: int = 0,
        documents_failed: int = 0,
        error_message: Optional[str] = None,
        completed_at: Optional[datetime] = None,
    ) -> LargeShareholdingFetchLedger:
        """日付単位の台帳行を作成または更新します（commit は呼び出し側）.

        Args:
            target_date: 対象日
            status: 処理状態（success / failed / stopped）
            documents_total: 対象書類数
            documents_processed: 処理を試みた書類数
            records_inserted: 挿入したレコード数
            records_skipped_duplicate: 重複でスキップしたレコード数
            documents_failed: 失敗した書類数
            error_message: 失敗理由の要約
            completed_at: 実行完了時刻（既定は現在 UTC・naive）

        Returns:
            作成または更新した行
        """
        row = await self.get_by_date(target_date)
        if row is None:
            row = LargeShareholdingFetchLedger(target_date=target_date, status=status)
            self.session.add(row)
        row.status = status
        row.documents_total = documents_total
        row.documents_processed = documents_processed
        row.records_inserted = records_inserted
        row.records_skipped_duplicate = records_skipped_duplicate
        row.documents_failed = documents_failed
        row.error_message = error_message
        row.completed_at = completed_at or datetime.now(timezone.utc).replace(tzinfo=None)
        await self.session.flush()
        return row

    async def count_by_status(self) -> dict[str, int]:
        """状態ごとの日付件数を返します.

        Returns:
            ``{status: 日付件数}``
        """
        from sqlalchemy import func

        result = await self.session.execute(
            select(
                LargeShareholdingFetchLedger.status,
                func.count(LargeShareholdingFetchLedger.id),
            ).group_by(LargeShareholdingFetchLedger.status)
        )
        return {str(status): int(count) for status, count in result.all()}

    async def list_range(
        self, start_date: date, end_date: date
    ) -> List[LargeShareholdingFetchLedger]:
        """期間内の台帳行を日付の昇順で返します."""
        result = await self.session.execute(
            select(LargeShareholdingFetchLedger)
            .where(
                LargeShareholdingFetchLedger.target_date >= start_date,
                LargeShareholdingFetchLedger.target_date <= end_date,
            )
            .order_by(LargeShareholdingFetchLedger.target_date)
        )
        return list(result.scalars().all())
