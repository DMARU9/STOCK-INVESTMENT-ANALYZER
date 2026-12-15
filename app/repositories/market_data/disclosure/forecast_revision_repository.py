"""ForecastRevision リポジトリ実装（追記専用）.

訂正開示が来ても旧レコードは上書きせず、新レコードを追加します。
同一 (disclosure_event_id, extract_version) の再投入は重複として排除します
（一意制約は付けず、リポジトリ側で存在確認します。SQLite 3.34 互換のため
RETURNING は不使用）。
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import ForecastRevision
from app.repositories.core.base import BaseRepository


class ForecastRevisionRepository(BaseRepository[ForecastRevision]):
    """ForecastRevision 用リポジトリ（追記専用）.

    既存行の UPDATE / DELETE は禁止します。訂正は新レコードの追記で表現します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=ForecastRevision)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "ForecastRevisionRepository is append-only: update() is not allowed"
        )
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "ForecastRevisionRepository is append-only: delete() is not allowed"
        )
        return False

    async def find_by_event_and_version(
        self, disclosure_event_id: int, extract_version: str
    ) -> Optional[ForecastRevision]:
        """開示イベント＋抽出バージョンで既存レコードを検索します."""
        result = await self.session.execute(
            select(ForecastRevision).where(
                ForecastRevision.disclosure_event_id == disclosure_event_id,
                ForecastRevision.extract_version == extract_version,
            )
        )
        return result.scalar_one_or_none()

    async def exists_for_event_and_version(
        self, disclosure_event_id: int, extract_version: str
    ) -> bool:
        """同一開示＋抽出バージョンのレコードが存在するか."""
        existing = await self.find_by_event_and_version(disclosure_event_id, extract_version)
        return existing is not None

    async def insert_ignoring_duplicates(
        self, records: List[ForecastRevision]
    ) -> List[ForecastRevision]:
        """新規レコードのみを追記し、実際に挿入された行を返します.

        同一 (disclosure_event_id, extract_version) が既に存在する場合は
        そのまま保持します（UPDATE しません）。
        """
        if not records:
            return []

        inserted: List[ForecastRevision] = []
        seen_in_batch: set[tuple[int, str]] = set()
        for record in records:
            key = (record.disclosure_event_id, record.extract_version)
            if key in seen_in_batch:
                continue
            if await self.exists_for_event_and_version(key[0], key[1]):
                continue
            self.session.add(record)
            await self.session.flush()
            seen_in_batch.add(key)
            inserted.append(record)
        return inserted

    async def get_asof(
        self,
        sec_code: str,
        *,
        consolidated: bool,
        as_of: datetime,
    ) -> Optional[ForecastRevision]:
        """指定時点で知り得た最新の業績修正を返します（as-of クエリ）.

        disclosed_at <= as_of の条件で、sec_code / consolidated が一致する行のうち、
        disclosed_at が最大のものを返します。
        """
        result = await self.session.execute(
            select(ForecastRevision)
            .where(
                ForecastRevision.sec_code == sec_code,
                ForecastRevision.consolidated.is_(consolidated),  # noqa: E712
                ForecastRevision.disclosed_at <= as_of,
            )
            .order_by(ForecastRevision.disclosed_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_sec_code(
        self, sec_code: str, *, limit: int = 100
    ) -> List[ForecastRevision]:
        """銘柄の全業績修正を開示日時の降順で返します."""
        result = await self.session.execute(
            select(ForecastRevision)
            .where(ForecastRevision.sec_code == sec_code)
            .order_by(ForecastRevision.disclosed_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        consolidated: Optional[bool] = None,
        limit: int = 100,
    ) -> List[ForecastRevision]:
        """指定時点で公表済みの業績修正を返します（as-of クエリ）.

        disclosed_at <= as_of の条件で、sec_code が一致する行を開示日時の
        降順で返します。訂正公表前の時点では旧値のみが返り、訂正公表後は
        訂正行も含まれます（最新1件は get_asof で取得）。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに開示されたもの）
            consolidated: 指定時は連結/単体で絞り込みます
            limit: 最大取得件数

        Returns:
            as_of 時点で公表済みの業績修正一覧（新しい順）
        """
        stmt = select(ForecastRevision).where(
            ForecastRevision.sec_code == sec_code,
            ForecastRevision.disclosed_at <= as_of,
        )
        if consolidated is not None:
            stmt = stmt.where(ForecastRevision.consolidated.is_(consolidated))  # noqa: E712
        stmt = stmt.order_by(ForecastRevision.disclosed_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
