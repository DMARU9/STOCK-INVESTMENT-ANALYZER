"""EarningsSummarySnapshot リポジトリ実装（追記専用）.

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

from app.models.market_data.disclosure import EarningsSummarySnapshot
from app.repositories.core.base import BaseRepository


class EarningsSummarySnapshotRepository(BaseRepository[EarningsSummarySnapshot]):
    """EarningsSummarySnapshot 用リポジトリ（追記専用）.

    BaseRepository の update / delete を継承したままにすると呼び出し側が
    既存行を書き換え・削除できてしまうため、明示的に禁止します。
    訂正は新レコードの追記で表現します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=EarningsSummarySnapshot)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "EarningsSummarySnapshotRepository is append-only: update() is not allowed"
        )
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "EarningsSummarySnapshotRepository is append-only: delete() is not allowed"
        )
        return False

    async def find_by_event_and_version(
        self, disclosure_event_id: int, extract_version: str
    ) -> Optional[EarningsSummarySnapshot]:
        """開示イベント＋抽出バージョンで既存スナップショットを検索します.

        Args:
            disclosure_event_id: 親の開示イベントID
            extract_version: 抽出バージョン

        Returns:
            見つかったスナップショット（見つからない場合は None）
        """
        result = await self.session.execute(
            select(EarningsSummarySnapshot).where(
                EarningsSummarySnapshot.disclosure_event_id == disclosure_event_id,
                EarningsSummarySnapshot.extract_version == extract_version,
            )
        )
        return result.scalar_one_or_none()

    async def exists_for_event_and_version(
        self, disclosure_event_id: int, extract_version: str
    ) -> bool:
        """同一開示＋抽出バージョンのスナップショットが存在するか."""
        existing = await self.find_by_event_and_version(disclosure_event_id, extract_version)
        return existing is not None

    async def insert_ignoring_duplicates(
        self, snapshots: List[EarningsSummarySnapshot]
    ) -> List[EarningsSummarySnapshot]:
        """新規スナップショットのみを追記し、実際に挿入された行を返します.

        同一 (disclosure_event_id, extract_version) が既に存在する場合は
        そのまま保持します（UPDATE しない）。訂正開示は別の
        disclosure_event_id を持つため、新規行として追加されます。

        Args:
            snapshots: 挿入候補のスナップショット一覧

        Returns:
            実際に挿入されたスナップショット一覧
        """
        if not snapshots:
            return []

        inserted: List[EarningsSummarySnapshot] = []
        seen_in_batch: set[tuple[int, str]] = set()
        for snapshot in snapshots:
            key = (snapshot.disclosure_event_id, snapshot.extract_version)
            if key in seen_in_batch:
                continue
            if await self.exists_for_event_and_version(key[0], key[1]):
                continue
            self.session.add(snapshot)
            await self.session.flush()
            seen_in_batch.add(key)
            inserted.append(snapshot)
        return inserted

    async def get_asof(
        self,
        sec_code: str,
        *,
        consolidated: bool,
        quarter: str,
        as_of: datetime,
    ) -> Optional[EarningsSummarySnapshot]:
        """指定時点で知り得た最新スナップショットを返します（as-of クエリ）.

        disclosed_at <= as_of の条件で、sec_code / consolidated / quarter が
        一致する行のうち、disclosed_at が最大のものを返します。
        訂正後の時点では訂正値のスナップショットが返り、訂正前の時点では
        旧スナップショットが返ります（上書きされないことが保証されます）。

        Args:
            sec_code: 証券コード（4桁）
            consolidated: 連結/単体
            quarter: 1Q / 2Q / 3Q / FY
            as_of: 基準日時（この時点までに開示されたもの）

        Returns:
            該当スナップショット（無い場合は None）
        """
        result = await self.session.execute(
            select(EarningsSummarySnapshot)
            .where(
                EarningsSummarySnapshot.sec_code == sec_code,
                EarningsSummarySnapshot.consolidated.is_(consolidated),  # noqa: E712
                EarningsSummarySnapshot.quarter == quarter,
                EarningsSummarySnapshot.disclosed_at <= as_of,
            )
            .order_by(EarningsSummarySnapshot.disclosed_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_sec_code(
        self, sec_code: str, *, limit: int = 100
    ) -> List[EarningsSummarySnapshot]:
        """銘柄の全スナップショットを開示日時の降順で返します.

        Args:
            sec_code: 証券コード（4桁）
            limit: 最大取得件数

        Returns:
            スナップショット一覧（新しい順）
        """
        result = await self.session.execute(
            select(EarningsSummarySnapshot)
            .where(EarningsSummarySnapshot.sec_code == sec_code)
            .order_by(EarningsSummarySnapshot.disclosed_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        consolidated: Optional[bool] = None,
        quarter: Optional[str] = None,
        limit: int = 100,
    ) -> List[EarningsSummarySnapshot]:
        """指定時点で公表済みのスナップショットを返します（as-of クエリ）.

        disclosed_at <= as_of の条件で、sec_code が一致する行を開示日時の
        降順で返します。訂正公表前の時点では旧値のスナップショットのみが
        返り、訂正公表後は訂正行も含まれます（最新1件は get_asof で取得）。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに開示されたもの）
            consolidated: 指定時は連結/単体で絞り込みます
            quarter: 指定時は四半期区分（1Q / 2Q / 3Q / FY）で絞り込みます
            limit: 最大取得件数

        Returns:
            as_of 時点で公表済みのスナップショット一覧（新しい順）
        """
        stmt = select(EarningsSummarySnapshot).where(
            EarningsSummarySnapshot.sec_code == sec_code,
            EarningsSummarySnapshot.disclosed_at <= as_of,
        )
        if consolidated is not None:
            stmt = stmt.where(EarningsSummarySnapshot.consolidated.is_(consolidated))  # noqa: E712
        if quarter is not None:
            stmt = stmt.where(EarningsSummarySnapshot.quarter == quarter)
        stmt = stmt.order_by(EarningsSummarySnapshot.disclosed_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
