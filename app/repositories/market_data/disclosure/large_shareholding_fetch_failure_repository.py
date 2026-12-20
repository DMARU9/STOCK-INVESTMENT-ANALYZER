"""LargeShareholdingFetchFailure リポジトリ実装（追記専用）.

取得・抽出に失敗した書類を失敗理由・試行日時つきで追記します。
既存行の UPDATE / DELETE は禁止します（再試行失敗も新しい行として残します）。
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import LargeShareholdingFetchFailure
from app.repositories.core.base import BaseRepository


class LargeShareholdingFetchFailureRepository(BaseRepository[LargeShareholdingFetchFailure]):
    """LargeShareholdingFetchFailure 用リポジトリ（追記専用）.

    既存行の UPDATE / DELETE は禁止します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=LargeShareholdingFetchFailure)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "LargeShareholdingFetchFailureRepository is append-only: update() is not allowed"
        )

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "LargeShareholdingFetchFailureRepository is append-only: delete() is not allowed"
        )

    async def record_failure(
        self,
        target_date: date,
        doc_id: str,
        error_type: str,
        error_message: str,
        *,
        sec_code: Optional[str] = None,
        attempted_at: Optional[datetime] = None,
    ) -> LargeShareholdingFetchFailure:
        """失敗を1行追記して返します（commit は呼び出し側で行います）.

        Args:
            target_date: 対象日（提出日）
            doc_id: 失敗した書類 ID
            error_type: 失敗の種別（例外型名など）
            error_message: 失敗理由
            sec_code: 証券コード（分かる場合のみ）
            attempted_at: 試行日時（既定は現在 UTC・naive）

        Returns:
            追記した行
        """
        failure = LargeShareholdingFetchFailure(
            target_date=target_date,
            doc_id=doc_id,
            sec_code=sec_code,
            error_type=error_type,
            error_message=error_message,
            attempted_at=attempted_at or datetime.now(timezone.utc).replace(tzinfo=None),
        )
        self.session.add(failure)
        await self.session.flush()
        return failure

    async def count_by_error_type(self) -> dict[str, int]:
        """失敗の種別ごとの件数を返します.

        Returns:
            ``{error_type: 件数}``
        """
        result = await self.session.execute(
            select(
                LargeShareholdingFetchFailure.error_type,
                func.count(LargeShareholdingFetchFailure.id),
            ).group_by(LargeShareholdingFetchFailure.error_type)
        )
        return {str(kind): int(count) for kind, count in result.all()}

    async def count_by_date(self, target_date: date) -> int:
        """指定日の失敗件数を返します."""
        result = await self.session.execute(
            select(func.count(LargeShareholdingFetchFailure.id)).where(
                LargeShareholdingFetchFailure.target_date == target_date
            )
        )
        return int(result.scalar_one())

    async def list_recent(
        self, *, target_date: Optional[date] = None, limit: int = 100
    ) -> List[LargeShareholdingFetchFailure]:
        """最近の失敗を試行日時の降順で返します."""
        stmt = select(LargeShareholdingFetchFailure)
        if target_date is not None:
            stmt = stmt.where(LargeShareholdingFetchFailure.target_date == target_date)
        stmt = stmt.order_by(LargeShareholdingFetchFailure.attempted_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
