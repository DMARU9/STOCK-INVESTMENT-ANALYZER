"""as-of クエリサービス（時点整合の読み取り層）.

バックテストが「その時点で知り得た情報だけ」を引けるよう、PR-A〜E で
蓄積した追記専用テーブルに対する as-of 取得を横断的に提供します。

時点の扱い:
- 開示系（開示イベント・決算短信・業績修正・自己株式）は ``disclosed_at <= as_of``
- 大量保有は ``submitted_at <= as_of``
- 銘柄マスタ履歴は有効期間 [valid_from, valid_to) を ``as_of`` の日付で判定

訂正は新行として追記されるため、訂正公表前は旧値、公表後は訂正値が
返ります。公表日時の未来の行は一切返しません（look-ahead bias 防止）。

本サービスは読み取り専用です。既存テーブル・抽出には触れません。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import (
    BuybackDisclosure,
    DisclosureEvent,
    EarningsSummarySnapshot,
    ForecastRevision,
    LargeShareholdingEvent,
)
from app.models.market_data.stock_master import (
    MarketCategoryMaster,
    ScaleMaster,
    Sector17Master,
    Sector33Master,
    StockMasterHistory,
)
from app.repositories.market_data.disclosure.buyback_disclosure_repository import (
    BuybackDisclosureRepository,
)
from app.repositories.market_data.disclosure.disclosure_event_repository import (
    DisclosureEventRepository,
)
from app.repositories.market_data.disclosure.earnings_summary_snapshot_repository import (
    EarningsSummarySnapshotRepository,
)
from app.repositories.market_data.disclosure.forecast_revision_repository import (
    ForecastRevisionRepository,
)
from app.repositories.market_data.disclosure.large_shareholding_event_repository import (
    LargeShareholdingEventRepository,
)
from app.repositories.market_data.stock_master.stock_master_history_repository import (
    StockMasterHistoryRepository,
)


@dataclass
class AsOfSnapshot:
    """指定時点で知り得た開示系スナップショット（横断ビュー）.

    Attributes:
        sec_code: 証券コード（4桁）
        as_of: 基準日時
        disclosure_events: 公表済み開示イベント（新しい順）
        earnings_summaries: 公表済み決算短信スナップショット（新しい順）
        forecast_revisions: 公表済み業績修正（新しい順）
        buybacks: 公表済み自己株式開示（新しい順）
        large_shareholdings: 提出済み大量保有報告（新しい順）
    """

    sec_code: str
    as_of: datetime
    disclosure_events: List[DisclosureEvent] = field(default_factory=list)
    earnings_summaries: List[EarningsSummarySnapshot] = field(default_factory=list)
    forecast_revisions: List[ForecastRevision] = field(default_factory=list)
    buybacks: List[BuybackDisclosure] = field(default_factory=list)
    large_shareholdings: List[LargeShareholdingEvent] = field(default_factory=list)


@dataclass
class UniverseAsOf:
    """指定時点で有効だった銘柄マスタ履歴（過去時点ユニバース）.

    Attributes:
        as_of: 基準日
        active_only: True の場合は上場中（is_active=1）の銘柄のみ
        stocks: 有効期間内の履歴行（stock_code 昇順）
        market_category_names: market_category_id -> 名称（参照可能な分のみ）
        sector_33_names: sector_33_id -> 名称（参照可能な分のみ）
        sector_17_names: sector_17_id -> 名称（参照可能な分のみ）
        scale_names: scale_id -> 名称（参照可能な分のみ）
    """

    as_of: date
    active_only: bool
    stocks: List[StockMasterHistory] = field(default_factory=list)
    market_category_names: dict[int, str] = field(default_factory=dict)
    sector_33_names: dict[int, str] = field(default_factory=dict)
    sector_17_names: dict[int, str] = field(default_factory=dict)
    scale_names: dict[int, str] = field(default_factory=dict)


class AsOfQueryService:
    """as-of クエリの横断サービス（読み取り専用）.

    各リポジトリの ``get_asof`` / ``list_asof`` を束ね、バックテスト用の
    一括取得を提供します。セッションのみを受け取り、内部でリポジトリを
    生成します（既存サービスの DI 規約に合わせています）。
    """

    def __init__(self, session: AsyncSession) -> None:
        """セッションを受け取りリポジトリ群を初期化します."""
        self._session = session
        self._disclosure_events = DisclosureEventRepository(session)
        self._earnings = EarningsSummarySnapshotRepository(session)
        self._forecast_revisions = ForecastRevisionRepository(session)
        self._buybacks = BuybackDisclosureRepository(session)
        self._large_shareholdings = LargeShareholdingEventRepository(session)
        self._stock_history = StockMasterHistoryRepository(session)

    # ------------------------------------------------------------------
    # 開示イベント
    # ------------------------------------------------------------------

    async def list_disclosure_events_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        category: Optional[str] = None,
        limit: int = 100,
    ) -> List[DisclosureEvent]:
        """指定時点で公表済みの開示イベントを返します（新しい順）."""
        return await self._disclosure_events.list_asof(
            sec_code, as_of=as_of, category=category, limit=limit
        )

    async def get_latest_disclosure_event_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        category: Optional[str] = None,
    ) -> Optional[DisclosureEvent]:
        """指定時点で公表済みの最新開示イベントを返します（無い場合は None）."""
        rows = await self._disclosure_events.list_asof(
            sec_code, as_of=as_of, category=category, limit=1
        )
        return rows[0] if rows else None

    # ------------------------------------------------------------------
    # 決算短信サマリー
    # ------------------------------------------------------------------

    async def get_earnings_summary_asof(
        self,
        sec_code: str,
        *,
        consolidated: bool,
        quarter: str,
        as_of: datetime,
    ) -> Optional[EarningsSummarySnapshot]:
        """指定時点で知り得た最新の決算短信スナップショットを返します."""
        return await self._earnings.get_asof(
            sec_code, consolidated=consolidated, quarter=quarter, as_of=as_of
        )

    async def list_earnings_summaries_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        consolidated: Optional[bool] = None,
        quarter: Optional[str] = None,
        limit: int = 100,
    ) -> List[EarningsSummarySnapshot]:
        """指定時点で公表済みの決算短信スナップショットを返します（新しい順）."""
        return await self._earnings.list_asof(
            sec_code,
            as_of=as_of,
            consolidated=consolidated,
            quarter=quarter,
            limit=limit,
        )

    # ------------------------------------------------------------------
    # 業績予想修正
    # ------------------------------------------------------------------

    async def get_forecast_revision_asof(
        self,
        sec_code: str,
        *,
        consolidated: bool,
        as_of: datetime,
    ) -> Optional[ForecastRevision]:
        """指定時点で知り得た最新の業績予想修正を返します."""
        return await self._forecast_revisions.get_asof(
            sec_code, consolidated=consolidated, as_of=as_of
        )

    async def list_forecast_revisions_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        consolidated: Optional[bool] = None,
        limit: int = 100,
    ) -> List[ForecastRevision]:
        """指定時点で公表済みの業績予想修正を返します（新しい順）."""
        return await self._forecast_revisions.list_asof(
            sec_code, as_of=as_of, consolidated=consolidated, limit=limit
        )

    # ------------------------------------------------------------------
    # 自己株式取得開示
    # ------------------------------------------------------------------

    async def get_buyback_asof(
        self, sec_code: str, *, as_of: datetime
    ) -> Optional[BuybackDisclosure]:
        """指定時点で知り得た最新の自己株式開示を返します."""
        return await self._buybacks.get_asof(sec_code, as_of=as_of)

    async def get_latest_buyback_decision_asof(
        self, sec_code: str, *, as_of: datetime
    ) -> Optional[BuybackDisclosure]:
        """指定時点で知り得た最新の取得枠決定（kind=decision）を返します."""
        return await self._buybacks.get_latest_decision_asof(sec_code, as_of=as_of)

    async def list_buybacks_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        kind: Optional[str] = None,
        limit: int = 100,
    ) -> List[BuybackDisclosure]:
        """指定時点で公表済みの自己株式開示を返します（新しい順）."""
        return await self._buybacks.list_asof(
            sec_code, as_of=as_of, kind=kind, limit=limit
        )

    # ------------------------------------------------------------------
    # 大量保有報告書
    # ------------------------------------------------------------------

    async def get_large_shareholding_asof(
        self, sec_code: str, *, as_of: datetime
    ) -> Optional[LargeShareholdingEvent]:
        """指定時点で提出済みの最新の大量保有報告を返します."""
        return await self._large_shareholdings.get_asof(sec_code, as_of=as_of)

    async def list_large_shareholdings_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        report_kind: Optional[str] = None,
        limit: int = 100,
    ) -> List[LargeShareholdingEvent]:
        """指定時点で提出済みの大量保有報告を返します（新しい順）."""
        return await self._large_shareholdings.list_asof(
            sec_code, as_of=as_of, report_kind=report_kind, limit=limit
        )

    async def list_latest_large_shareholdings_by_filer_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        limit: int = 100,
    ) -> List[LargeShareholdingEvent]:
        """指定時点で提出者ごとの最新の大量保有報告を返します."""
        return await self._large_shareholdings.list_latest_by_filer_asof(
            sec_code, as_of=as_of, limit=limit
        )

    # ------------------------------------------------------------------
    # 銘柄マスタ（過去時点ユニバース）
    # ------------------------------------------------------------------

    async def get_stock_asof(
        self, stock_code: str, *, as_of: date
    ) -> Optional[StockMasterHistory]:
        """指定時点で有効だった銘柄の属性を返します（無い場合は None）."""
        return await self._stock_history.get_asof(stock_code, as_of=as_of)

    async def list_universe_asof(
        self, *, as_of: date, active_only: bool = True
    ) -> UniverseAsOf:
        """指定時点で有効だった銘柄一覧を名称付きで返します.

        市場区分・業種・規模の名称は現在のマスタから参照します（履歴側に
        名称は保持していないため、参照できない ID は dict に含めません）。
        """
        stocks = await self._stock_history.list_universe_asof(
            as_of=as_of, active_only=active_only
        )
        return UniverseAsOf(
            as_of=as_of,
            active_only=active_only,
            stocks=stocks,
            market_category_names=await self._lookup_names(
                MarketCategoryMaster,
                {s.market_category_id for s in stocks if s.market_category_id is not None},
            ),
            sector_33_names=await self._lookup_names(
                Sector33Master,
                {s.sector_33_id for s in stocks if s.sector_33_id is not None},
            ),
            sector_17_names=await self._lookup_names(
                Sector17Master,
                {s.sector_17_id for s in stocks if s.sector_17_id is not None},
            ),
            scale_names=await self._lookup_names(
                ScaleMaster,
                {s.scale_id for s in stocks if s.scale_id is not None},
            ),
        )

    async def list_stock_codes_asof(
        self, *, as_of: date, active_only: bool = True
    ) -> List[str]:
        """指定時点で上場していた銘柄コード一覧を返します."""
        return await self._stock_history.list_stock_codes_asof(
            as_of=as_of, active_only=active_only
        )

    async def _lookup_names(self, model: type, ids: set[int]) -> dict[int, str]:
        """マスタ ID の名称を引きます（空集合の場合は空 dict）."""
        if not ids:
            return {}
        id_col = model.id  # type: ignore[attr-defined]
        name_col = model.name  # type: ignore[attr-defined]
        result = await self._session.execute(select(id_col, name_col).where(id_col.in_(ids)))
        return {int(row_id): str(name) for row_id, name in result.all()}

    # ------------------------------------------------------------------
    # 横断スナップショット
    # ------------------------------------------------------------------

    async def get_snapshot_asof(
        self, sec_code: str, *, as_of: datetime, limit: int = 100
    ) -> AsOfSnapshot:
        """指定時点で知り得た開示系スナップショットを横断的に返します.

        開示イベント・決算短信・業績修正・自己株式・大量保有をすべて
        as_of 時点で公表済みの行のみで返します。未来の行は含まれません。
        """
        return AsOfSnapshot(
            sec_code=sec_code,
            as_of=as_of,
            disclosure_events=await self.list_disclosure_events_asof(
                sec_code, as_of=as_of, limit=limit
            ),
            earnings_summaries=await self.list_earnings_summaries_asof(
                sec_code, as_of=as_of, limit=limit
            ),
            forecast_revisions=await self.list_forecast_revisions_asof(
                sec_code, as_of=as_of, limit=limit
            ),
            buybacks=await self.list_buybacks_asof(sec_code, as_of=as_of, limit=limit),
            large_shareholdings=await self.list_large_shareholdings_asof(
                sec_code, as_of=as_of, limit=limit
            ),
        )
