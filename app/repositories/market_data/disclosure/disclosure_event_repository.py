"""DisclosureEvent リポジトリ実装（追記専用）.

一意制約 (source, source_id) で重複排除します。既存行は UPDATE / DELETE
せず、新規行のみ INSERT します（SQLite 3.34 互換のため RETURNING は不使用）。
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import DisclosureEvent
from app.repositories.core.base import BaseRepository

# SQLite の変数上限を避けるため、INSERT は小分けに行います。
_INSERT_CHUNK_SIZE = 500


class DisclosureEventRepository(BaseRepository[DisclosureEvent]):
    """DisclosureEvent 用リポジトリ（追記専用）.

    BaseRepository の update / delete を継承したままにすると呼び出し側が
    既存行を書き換え・削除できてしまうため、明示的に禁止します。
    既存行は UPDATE / DELETE せず、再取得時は新規分のみを追記します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=DisclosureEvent)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError("DisclosureEventRepository is append-only: update() is not allowed")
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError("DisclosureEventRepository is append-only: delete() is not allowed")
        return False

    async def find_by_source_id(self, source: str, source_id: str) -> Optional[DisclosureEvent]:
        """取得元＋取得元IDで開示イベントを検索します.

        Args:
            source: 取得元識別子
            source_id: 取得元での開示一意ID

        Returns:
            見つかった DisclosureEvent（見つからない場合は None）
        """
        result = await self.session.execute(
            select(DisclosureEvent).where(
                DisclosureEvent.source == source,
                DisclosureEvent.source_id == source_id,
            )
        )
        return result.scalar_one_or_none()

    async def insert_ignoring_duplicates(
        self, events: List[DisclosureEvent]
    ) -> List[DisclosureEvent]:
        """新規イベントのみを追記し、実際に挿入された行を返します.

        一意制約 (source, source_id) に衝突する既存行はそのまま
        保持され（UPDATE しない）、新規行のみが挿入されます。

        Args:
            events: 挿入候補のイベント一覧

        Returns:
            実際に挿入されたイベント一覧
        """
        if not events:
            return []

        inserted: List[DisclosureEvent] = []
        # 同一 payload / バッチ内に重複 source_id が含まれても、
        # 実際に新規挿入された行だけを数えるために既存キーを把握します。
        seen_in_batch: set[tuple[str, str]] = set()
        for start in range(0, len(events), _INSERT_CHUNK_SIZE):
            chunk = events[start : start + _INSERT_CHUNK_SIZE]
            # 挿入前に既存キーを把握します（前バッチ分は seen_in_batch に含まれるため二重計上しません）。
            existing_keys = set(seen_in_batch)
            for e in chunk:
                if await self.find_by_source_id(e.source, e.source_id) is not None:
                    existing_keys.add((e.source, e.source_id))
            rows = [
                {
                    "sec_code": e.sec_code,
                    "disclosed_at": e.disclosed_at,
                    "title": e.title,
                    "category": e.category,
                    "source": e.source,
                    "source_id": e.source_id,
                    "document_url": e.document_url,
                    "xbrl_url": e.xbrl_url,
                    "market": e.market,
                    "company_name": e.company_name,
                    "raw_json": e.raw_json,
                }
                for e in chunk
            ]
            stmt = insert(DisclosureEvent).values(rows)
            stmt = stmt.on_conflict_do_nothing(index_elements=["source", "source_id"])
            await self.session.execute(stmt)
            await self.session.flush()
            for event in chunk:
                key = (event.source, event.source_id)
                if key in existing_keys or key in seen_in_batch:
                    continue
                seen_in_batch.add(key)
                existing = await self.find_by_source_id(event.source, event.source_id)
                if existing is not None:
                    inserted.append(existing)
        return inserted

    async def list_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        category: Optional[str] = None,
        limit: int = 100,
    ) -> List[DisclosureEvent]:
        """指定時点で公表済みの開示イベントを返します（as-of クエリ）.

        disclosed_at <= as_of の条件で、sec_code が一致する行を開示日時の
        降順で返します。未来の開示は含まれません（訂正前の時点では訂正行は
        含まれず、訂正公表後は訂正行も含まれます）。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに開示されたもの）
            category: 指定時はこのカテゴリのみを返します
            limit: 最大取得件数

        Returns:
            as_of 時点で公表済みの開示イベント一覧（新しい順）
        """
        stmt = select(DisclosureEvent).where(
            DisclosureEvent.sec_code == sec_code,
            DisclosureEvent.disclosed_at <= as_of,
        )
        if category is not None:
            stmt = stmt.where(DisclosureEvent.category == category)
        stmt = stmt.order_by(DisclosureEvent.disclosed_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_asof_range(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        since: Optional[datetime] = None,
        category: Optional[str] = None,
        limit: int = 1000,
    ) -> List[DisclosureEvent]:
        """指定時点で公表済みの開示イベントを期間指定で返します（as-of クエリ）.

        disclosed_at <= as_of（および since 指定時は disclosed_at > since）の
        条件で、sec_code が一致する行を開示日時の昇順で返します。
        since は前回の基準日時として使う想定で、バックテストの差分取得に
        使えます。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに開示されたもの）
            since: この日時より後の開示のみを返します（None の場合は下限なし）
            category: 指定時はこのカテゴリのみを返します
            limit: 最大取得件数

        Returns:
            as_of 時点で公表済みの開示イベント一覧（古い順）
        """
        stmt = select(DisclosureEvent).where(
            DisclosureEvent.sec_code == sec_code,
            DisclosureEvent.disclosed_at <= as_of,
        )
        if since is not None:
            stmt = stmt.where(DisclosureEvent.disclosed_at > since)
        if category is not None:
            stmt = stmt.where(DisclosureEvent.category == category)
        stmt = stmt.order_by(DisclosureEvent.disclosed_at.asc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
