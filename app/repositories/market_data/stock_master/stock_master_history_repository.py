"""StockMasterHistory リポジトリ実装（銘柄マスタ履歴・SCD Type 2）.

JPX 銘柄マスタの取得スナップショットごとに、銘柄の属性を有効期間
[valid_from, valid_to) 付きで追記専用に蓄積します。

- 属性が変わった銘柄は旧期間を閉じて（valid_to を設定）新期間を追加します。
- JPX 一覧から消えた銘柄は、属性を保持したまま `is_active=0` の期間を追加し、
  旧期間を閉じます（上場廃止銘柄を消さずに残すための核となる処理です）。
- 変更のない銘柄は履歴行を追加しません（無変更スナップショットの冪等性を保証）。

`valid_to` を閉じる更新を除き、既存行の UPDATE / DELETE は禁止します。
SQLite 3.34 互換のため RETURNING は不使用です。
"""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.stock_master import (
    IS_ACTIVE,
    IS_INACTIVE,
    StockMasterHistory,
)
from app.repositories.core.base import BaseRepository

# 属性比較に使うフィールド（このいずれかが変わったら新期間を追加します）
_TRACKED_FIELDS = (
    "stock_name",
    "market_category_id",
    "sector_33_id",
    "sector_17_id",
    "scale_id",
    "is_active",
)


class StockMasterHistoryRepository(BaseRepository[StockMasterHistory]):
    """StockMasterHistory 用リポジトリ（SCD Type 2・追記専用）.

    `valid_to` を閉じる更新（`close_period`）を除き、UPDATE / DELETE は禁止します。
    訂正・属性変更は新期間の追記で表現します。
    """

    def __init__(self, session: AsyncSession):
        """セッションを受け取りリポジトリを初期化します."""
        super().__init__(session, model=StockMasterHistory)

    async def update(self, record_id: int, data: dict) -> None:  # type: ignore[override]
        """追記専用のため UPDATE を禁止します（valid_to を閉じる内部更新を除く）.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError("StockMasterHistoryRepository is append-only: update() is not allowed")
        return None

    async def delete(self, record_id: int) -> bool:  # type: ignore[override]
        """追記専用のため DELETE を禁止します.

        Raises:
            RuntimeError: 常に
        """
        raise RuntimeError("StockMasterHistoryRepository is append-only: delete() is not allowed")
        return False

    # ------------------------------------------------------------------
    # 期間管理（内部用）
    # ------------------------------------------------------------------

    async def get_open_period(self, stock_code: str) -> Optional[StockMasterHistory]:
        """現在有効な期間（valid_to が NULL）を取得します.

        同一銘柄に複数の開放期間が存在する場合は valid_from が最大のものを返します
        （整合が崩れた場合の防御的な挙動です）。
        """
        result = await self.session.execute(
            select(StockMasterHistory)
            .where(
                StockMasterHistory.stock_code == stock_code,
                StockMasterHistory.valid_to.is_(None),
            )
            .order_by(StockMasterHistory.valid_from.desc(), StockMasterHistory.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def close_period(
        self, record: StockMasterHistory, *, closed_on: date
    ) -> StockMasterHistory:
        """期間を閉じます（valid_to の設定のみ。期間管理のための唯一の更新です）.

        Args:
            record: 閉じる履歴行
            closed_on: 閉じる日（通常は新期間の valid_from と同日）

        Returns:
            更新された履歴行
        """
        record.valid_to = closed_on
        self.session.add(record)
        await self.session.flush()
        return record

    # ------------------------------------------------------------------
    # バッチ追記（取得スナップショットの反映）
    # ------------------------------------------------------------------

    async def record_snapshot(
        self,
        records: List[StockMasterHistory],
        *,
        as_of: date,
    ) -> List[StockMasterHistory]:
        """取得スナップショットを履歴へ反映します（差分のみ追記）.

        各記録について、現在有効な期間と属性を比較し、次を行います。
        - 初めて観測された銘柄: 新期間を追加します。
        - 属性が変わった銘柄: 旧期間を閉じて新期間を追加します。
        - 属性が変わらない銘柄: 何もしません（冪等）。
        - スナップショットに含まれない銘柄（`as_of` 時点で有効だったもの）:
          `is_active=0`（廃止）として検知し、旧期間を閉じて廃止期間を追加します。

        Args:
            records: 当該取得で観測された銘柄の属性一覧（is_active=1 前提）
            as_of: 取得日（JPX の data_date）。期間の境界に使います。

        Returns:
            実際に追加された履歴行のリスト
        """
        inserted: List[StockMasterHistory] = []
        observed_codes: set[str] = set()

        for record in records:
            observed_codes.add(record.stock_code)
            open_period = await self.get_open_period(record.stock_code)

            if open_period is None:
                # 初観測（または廃止期間の後に再上場した銘柄もここに含まれます）
                new_row = self._new_row(record, as_of)
                self.session.add(new_row)
                await self.session.flush()
                inserted.append(new_row)
                continue

            if self._attributes_differ(open_period, record):
                await self.close_period(open_period, closed_on=as_of)
                new_row = self._new_row(record, as_of)
                self.session.add(new_row)
                await self.session.flush()
                inserted.append(new_row)
            # 属性が同じ場合は何もしない（冪等）

        # スナップショットに含まれない銘柄を廃止として検知します
        open_rows = await self._get_all_open_periods()
        for open_row in open_rows:
            if open_row.stock_code in observed_codes:
                continue
            if open_row.is_active == IS_INACTIVE:
                # 既に廃止期間が開いている銘柄は再検知しません
                continue
            await self.close_period(open_row, closed_on=as_of)
            delisted_row = StockMasterHistory(
                stock_code=open_row.stock_code,
                stock_name=open_row.stock_name,
                market_category_id=open_row.market_category_id,
                sector_33_id=open_row.sector_33_id,
                sector_17_id=open_row.sector_17_id,
                scale_id=open_row.scale_id,
                is_active=IS_INACTIVE,
                valid_from=as_of,
                valid_to=None,
            )
            self.session.add(delisted_row)
            await self.session.flush()
            inserted.append(delisted_row)

        return inserted

    def _new_row(self, source: StockMasterHistory, valid_from: date) -> StockMasterHistory:
        """観測レコードから新しい履歴行を生成します."""
        return StockMasterHistory(
            stock_code=source.stock_code,
            stock_name=source.stock_name,
            market_category_id=source.market_category_id,
            sector_33_id=source.sector_33_id,
            sector_17_id=source.sector_17_id,
            scale_id=source.scale_id,
            is_active=source.is_active,
            valid_from=valid_from,
            valid_to=None,
        )

    @staticmethod
    def _attributes_differ(existing: StockMasterHistory, candidate: StockMasterHistory) -> bool:
        """追跡属性のいずれかが異なるかを判定します."""
        return any(
            getattr(existing, field) != getattr(candidate, field) for field in _TRACKED_FIELDS
        )

    async def _get_all_open_periods(self) -> List[StockMasterHistory]:
        """valid_to が NULL の全期間を取得します（銘柄ごとに最新期間のみ）."""
        result = await self.session.execute(
            select(StockMasterHistory).where(StockMasterHistory.valid_to.is_(None))
        )
        rows = list(result.scalars().all())
        # 銘柄ごとに valid_from が最大（同値は id が最大）の一行だけを残します
        latest: dict[str, StockMasterHistory] = {}
        for row in rows:
            current = latest.get(row.stock_code)
            if current is None or (row.valid_from, row.id or 0) >= (
                current.valid_from,
                current.id or 0,
            ):
                latest[row.stock_code] = row
        return list(latest.values())

    # ------------------------------------------------------------------
    # as-of クエリ（過去時点の再現）
    # ------------------------------------------------------------------

    async def get_asof(self, stock_code: str, *, as_of: date) -> Optional[StockMasterHistory]:
        """指定時点で有効だった銘柄の属性を返します（as-of クエリ）.

        valid_from <= as_of < valid_to（valid_to が NULL の場合は無条件）の
        期間を返します。該当しない場合は None です。
        """
        result = await self.session.execute(
            select(StockMasterHistory)
            .where(
                StockMasterHistory.stock_code == stock_code,
                StockMasterHistory.valid_from <= as_of,
                or_(
                    StockMasterHistory.valid_to.is_(None),
                    StockMasterHistory.valid_to > as_of,
                ),
            )
            .order_by(StockMasterHistory.valid_from.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_universe_asof(
        self, *, as_of: date, active_only: bool = True
    ) -> List[StockMasterHistory]:
        """指定時点で上場していた銘柄一覧を返します（過去時点ユニバース）.

        Args:
            as_of: 対象日
            active_only: True の場合は当時上場していた銘柄（is_active=1）のみ。
                False の場合は廃止期間中の銘柄も含めます。

        Returns:
            as_of 時点で有効だった履歴行の一覧（stock_code 昇順）
        """
        stmt = select(StockMasterHistory).where(
            StockMasterHistory.valid_from <= as_of,
            or_(
                StockMasterHistory.valid_to.is_(None),
                StockMasterHistory.valid_to > as_of,
            ),
        )
        if active_only:
            stmt = stmt.where(StockMasterHistory.is_active == IS_ACTIVE)
        stmt = stmt.order_by(StockMasterHistory.stock_code.asc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_stock_codes_asof(self, *, as_of: date, active_only: bool = True) -> List[str]:
        """指定時点で上場していた銘柄コード一覧を返します."""
        rows = await self.list_universe_asof(as_of=as_of, active_only=active_only)
        return [row.stock_code for row in rows]

    async def list_history_by_stock_code(
        self, stock_code: str, *, limit: int = 100
    ) -> List[StockMasterHistory]:
        """銘柄の全履歴を valid_from の降順で返します."""
        result = await self.session.execute(
            select(StockMasterHistory)
            .where(StockMasterHistory.stock_code == stock_code)
            .order_by(StockMasterHistory.valid_from.desc(), StockMasterHistory.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_open_periods(self) -> int:
        """現在有効な期間（valid_to が NULL）の件数を返します."""
        result = await self.session.execute(
            select(func.count())
            .select_from(StockMasterHistory)
            .where(StockMasterHistory.valid_to.is_(None))
        )
        return int(result.scalar_one())

    async def exists_asof(self, stock_code: str, *, as_of: date) -> bool:
        """指定時点で銘柄が上場していたか（is_active=1 の期間が有効か）を確認します."""
        row = await self.get_asof(stock_code, as_of=as_of)
        return row is not None and row.is_active == IS_ACTIVE
