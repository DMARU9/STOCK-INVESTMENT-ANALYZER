"""DisclosureExtractionFailure リポジトリ実装（追記専用）.

抽出に失敗した開示イベントを失敗理由・試行日時つきで追記します。
既存行の UPDATE / DELETE は禁止します（再試行失敗も新しい行として残します）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import DisclosureExtractionFailure
from app.repositories.core.base import BaseRepository


class DisclosureExtractionFailureRepository(BaseRepository[DisclosureExtractionFailure]):
    """DisclosureExtractionFailure 用リポジトリ（追記専用）.

    既存行の UPDATE / DELETE は禁止します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=DisclosureExtractionFailure)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "DisclosureExtractionFailureRepository is append-only: update() is not allowed"
        )
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "DisclosureExtractionFailureRepository is append-only: delete() is not allowed"
        )
        return False

    async def record_failure(
        self,
        disclosure_event_id: int,
        extract_kind: str,
        error_message: str,
        *,
        extract_version: Optional[str] = None,
        disclosed_at: Optional[datetime] = None,
        attempted_at: Optional[datetime] = None,
    ) -> DisclosureExtractionFailure:
        """失敗を1行追記して返します（commit は呼び出し側で行います）.

        Args:
            disclosure_event_id: 失敗した開示イベントの ID
            extract_kind: 抽出の種類（earnings_summary 等）
            error_message: 失敗理由
            extract_version: 失敗時の抽出バージョン
            disclosed_at: 開示日時（親イベントの値のコピー）
            attempted_at: 試行日時（既定は現在 UTC）

        Returns:
            追記した行
        """
        failure = DisclosureExtractionFailure(
            disclosure_event_id=disclosure_event_id,
            extract_kind=extract_kind,
            extract_version=extract_version,
            error_message=error_message,
            attempted_at=attempted_at or datetime.now(timezone.utc).replace(tzinfo=None),
            disclosed_at=disclosed_at,
        )
        self.session.add(failure)
        await self.session.flush()
        return failure

    async def failed_event_ids(
        self, extract_kind: str, *, extract_version: Optional[str] = None
    ) -> set[int]:
        """失敗記録済みの開示イベント ID 集合を返します（pending 除外用）.

        Args:
            extract_kind: 抽出の種類
            extract_version: 指定時はこのバージョンの失敗のみを対象にします

        Returns:
            失敗記録のある disclosure_event_id の集合
        """
        stmt = select(DisclosureExtractionFailure.disclosure_event_id).where(
            DisclosureExtractionFailure.extract_kind == extract_kind
        )
        if extract_version is not None:
            stmt = stmt.where(
                DisclosureExtractionFailure.extract_version == extract_version
            )
        result = await self.session.execute(stmt.distinct())
        return {int(row[0]) for row in result.all()}

    async def count_by_kind(self) -> dict[str, int]:
        """抽出の種類ごとの失敗件数を返します.

        Returns:
            ``{extract_kind: 件数}``
        """
        result = await self.session.execute(
            select(
                DisclosureExtractionFailure.extract_kind,
                func.count(DisclosureExtractionFailure.id),
            ).group_by(DisclosureExtractionFailure.extract_kind)
        )
        return {str(kind): int(count) for kind, count in result.all()}

    async def list_recent(
        self, *, extract_kind: Optional[str] = None, limit: int = 100
    ) -> List[DisclosureExtractionFailure]:
        """最近の失敗を試行日時の降順で返します."""
        stmt = select(DisclosureExtractionFailure)
        if extract_kind is not None:
            stmt = stmt.where(DisclosureExtractionFailure.extract_kind == extract_kind)
        stmt = stmt.order_by(DisclosureExtractionFailure.attempted_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
