"""LargeShareholdingEvent リポジトリ実装（追記専用）.

訂正版（書類種別コード 360）が来ても旧レコードは上書きせず、新レコードを
追加します。同一 (doc_id, filer_name, extract_version) の再投入は重複として
排除します（一意制約は付けず、リポジトリ側で存在確認します。SQLite 3.34
互換のため RETURNING は不使用）。
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import LargeShareholdingEvent
from app.repositories.core.base import BaseRepository


class LargeShareholdingEventRepository(BaseRepository[LargeShareholdingEvent]):
    """LargeShareholdingEvent 用リポジトリ（追記専用）.

    既存行の UPDATE / DELETE は禁止します。訂正は新レコードの追記で表現します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=LargeShareholdingEvent)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "LargeShareholdingEventRepository is append-only: update() is not allowed"
        )
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError(
            "LargeShareholdingEventRepository is append-only: delete() is not allowed"
        )
        return False

    async def find_by_doc_and_filer(
        self, doc_id: str, filer_name: str, extract_version: str
    ) -> Optional[LargeShareholdingEvent]:
        """書類＋提出者＋抽出バージョンで既存レコードを検索します."""
        result = await self.session.execute(
            select(LargeShareholdingEvent).where(
                LargeShareholdingEvent.doc_id == doc_id,
                LargeShareholdingEvent.filer_name == filer_name,
                LargeShareholdingEvent.extract_version == extract_version,
            )
        )
        return result.scalar_one_or_none()

    async def exists_for_doc_and_filer(
        self, doc_id: str, filer_name: str, extract_version: str
    ) -> bool:
        """同一書類・提出者・抽出バージョンのレコードが存在するか."""
        existing = await self.find_by_doc_and_filer(doc_id, filer_name, extract_version)
        return existing is not None

    async def find_by_doc_id_and_version(
        self, doc_id: str, extract_version: str
    ) -> List[LargeShareholdingEvent]:
        """書類＋抽出バージョンの全提出者レコードを返します."""
        result = await self.session.execute(
            select(LargeShareholdingEvent).where(
                LargeShareholdingEvent.doc_id == doc_id,
                LargeShareholdingEvent.extract_version == extract_version,
            )
        )
        return list(result.scalars().all())

    async def insert_ignoring_duplicates(
        self, records: List[LargeShareholdingEvent]
    ) -> List[LargeShareholdingEvent]:
        """新規レコードのみを追記し、実際に挿入された行を返します.

        同一 (doc_id, filer_name, extract_version) が既に存在する場合は
        そのまま保持します（UPDATE しません）。
        """
        if not records:
            return []

        inserted: List[LargeShareholdingEvent] = []
        seen_in_batch: set[tuple[str, str, str]] = set()
        for record in records:
            key = (record.doc_id, record.filer_name, record.extract_version)
            if key in seen_in_batch:
                continue
            if await self.exists_for_doc_and_filer(key[0], key[1], key[2]):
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
        as_of: datetime,
    ) -> Optional[LargeShareholdingEvent]:
        """指定時点で知り得た最新の大量保有報告を返します（as-of クエリ）.

        submitted_at <= as_of の条件で sec_code が一致する行のうち、
        submitted_at が最大のものを返します。
        """
        result = await self.session.execute(
            select(LargeShareholdingEvent)
            .where(
                LargeShareholdingEvent.sec_code == sec_code,
                LargeShareholdingEvent.submitted_at <= as_of,
            )
            .order_by(LargeShareholdingEvent.submitted_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_sec_code(
        self, sec_code: str, *, limit: int = 100
    ) -> List[LargeShareholdingEvent]:
        """銘柄の全大量保有報告を提出日時の降順で返します."""
        result = await self.session.execute(
            select(LargeShareholdingEvent)
            .where(LargeShareholdingEvent.sec_code == sec_code)
            .order_by(LargeShareholdingEvent.submitted_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_by_filer_name(
        self, filer_name: str, *, limit: int = 100
    ) -> List[LargeShareholdingEvent]:
        """提出者名の全大量保有報告を提出日時の降順で返します."""
        result = await self.session.execute(
            select(LargeShareholdingEvent)
            .where(LargeShareholdingEvent.filer_name == filer_name)
            .order_by(LargeShareholdingEvent.submitted_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        report_kind: Optional[str] = None,
        limit: int = 100,
    ) -> List[LargeShareholdingEvent]:
        """指定時点で提出済みの大量保有報告を返します（as-of クエリ）.

        submitted_at <= as_of の条件で、sec_code が一致する行を提出日時の
        降順で返します。訂正版（report_kind=correction）の提出前の時点では
        旧値のみが返り、訂正提出後は訂正行も含まれます（最新1件は get_asof）。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに提出されたもの）
            report_kind: 指定時は報告書区分で絞り込みます
            limit: 最大取得件数

        Returns:
            as_of 時点で提出済みの大量保有報告一覧（新しい順）
        """
        stmt = select(LargeShareholdingEvent).where(
            LargeShareholdingEvent.sec_code == sec_code,
            LargeShareholdingEvent.submitted_at <= as_of,
        )
        if report_kind is not None:
            stmt = stmt.where(LargeShareholdingEvent.report_kind == report_kind)
        stmt = stmt.order_by(LargeShareholdingEvent.submitted_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_latest_by_filer_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        limit: int = 100,
    ) -> List[LargeShareholdingEvent]:
        """指定時点で提出者ごとの最新保有報告を返します（as-of クエリ）.

        submitted_at <= as_of の条件で、sec_code が一致する行を提出者ごとに
        最新1件ずつ返します。訂正版は提出者の最新行として扱います
        （訂正前の時点では旧値が、訂正後は訂正値が返ります）。

        Args:
            sec_code: 証券コード（4桁）
            as_of: 基準日時（この時点までに提出されたもの）
            limit: 最大取得件数（提出者数ではなく行数として扱います）

        Returns:
            提出者ごとの最新行（提出日時の降順）
        """
        rows = await self.list_asof(sec_code, as_of=as_of, limit=limit)
        latest_by_filer: dict[str, LargeShareholdingEvent] = {}
        for row in rows:
            latest_by_filer.setdefault(row.filer_name, row)
        return list(latest_by_filer.values())
