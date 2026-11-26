"""screening_results テーブルへのアクセスを提供するリポジトリ."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.edinet.edinet_balance_sheet import EdinetBalanceSheet
from app.models.market_data.edinet.edinet_document import EdinetDocument
from app.models.market_data.edinet.edinet_profit_and_loss import EdinetProfitAndLoss
from app.models.market_data.stock_price.stock_data import Stocks1d
from app.models.market_data.stock_master.stock_code_mapping import StockCodeMapping
from app.models.market_data.stock_master.stock_master import StockMaster
from app.exceptions.validation import FieldValidationError
from app.models.screening import ScreeningResult
from app.repositories.core.base import BaseRepository
from app.schemas.screening import (
    MAX_PAGE_SIZE,
    ScreeningCondition,
    normalize_sort,
)
from app.utils.validation import validate_pagination

logger = logging.getLogger(__name__)


class ScreeningResultRepository(BaseRepository[ScreeningResult]):
    """ScreeningResult モデル用のデータアクセスを提供します."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, model=ScreeningResult)

    async def upsert(self, data: Dict[str, Any]) -> ScreeningResult:
        """複数カラムで一意に upsert を行い、保存済レコードを返します."""
        if not data:
            raise ValueError("data is required for upsert")

        table = self.model.__table__
        insert_stmt = insert(table).values(data)
        update_dict = {
            c.name: getattr(insert_stmt.excluded, c.name)
            for c in table.c
            if c.name not in ("id", "created_at")
        }
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["symbol", "evaluation_year"],
            set_=update_dict,
        )

        try:
            await self.session.execute(stmt)
            await self.session.flush()
            result = await self.find_latest_by_symbol(data["symbol"])
            if result is None:
                raise RuntimeError("upsert succeeded but result not found")
            return result
        except SQLAlchemyError:
            logger.exception("upsert failed for screening_results")
            raise

    async def find_latest_by_symbol(self, symbol: str) -> Optional[ScreeningResult]:
        """指定銘柄の最新スクリーニング結果を返します."""
        stmt = (
            select(self.model)
            .where(self.model.symbol == symbol)
            .order_by(self.model.evaluation_year.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def find_by_symbol(self, symbol: str) -> List[ScreeningResult]:
        """指定銘柄に対して過去スクリーニング結果を全件取得します."""
        stmt = (
            select(self.model)
            .where(self.model.symbol == symbol)
            .order_by(self.model.evaluation_year.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list(
        self,
        *,
        skip: int = 0,
        limit: int = 100,
        min_score: Optional[int] = None,
        status: Optional[str] = None,
        symbols: Optional[List[str]] = None,
        evaluation_year: Optional[int] = None,
    ) -> List[ScreeningResult]:
        """条件を指定してスクリーニング結果をページング取得します.

        `evaluation_year` は SQL の WHERE 句へ追加する（Python 後フィルタ禁止）。
        既存呼び出しの引数順序・既定値は変更しない。
        """
        validate_pagination(skip, limit)

        stmt = select(self.model)
        if status:
            stmt = stmt.where(self.model.status == status)
        if min_score is not None:
            stmt = stmt.where(self.model.total_score >= min_score)
        if symbols:
            stmt = stmt.where(self.model.symbol.in_(symbols))
        if evaluation_year is not None:
            stmt = stmt.where(self.model.evaluation_year == evaluation_year)

        stmt = (
            stmt.order_by(
                self.model.total_score.desc(),
                self.model.evaluation_year.desc(),
            )
            .limit(limit)
            .offset(skip)
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    def _build_screen_query(condition: ScreeningCondition):
        """PER/PBR/ROE/期間を SQL 式中で適用した共通サブクエリを構築する.

        - 最新の EDINET 損益／貸借対照表は ``period_end_date`` の最大値の行のみ。
        - 最新価格は ``Stocks1d`` の ``timestamp`` 最大値の行の ``adj_close``
          （NULL なら ``close``）を使用する。
        - 分母が NULL / 0 の行は SQL 式で条件不一致とする（``COALESCE`` で
          0 を埋めない）。欠損保持のため ``nullif`` と比較で扱う。
        - 期間は EDINET ドキュメントの提出日で絞り込む。
        - 銘柄コードは ``StockCodeMapping`` で英語sec_codeと日本語在庫コードを対応付ける。
        """
        # 期間条件は「最新提出日を選ぶ前」に適用する。後から絞ると、最新日の
        # ドキュメントだけが残り、過去の期間指定が常に 0 件になる。
        latest_doc_stmt = select(
            EdinetDocument.sec_code.label("sec_code"),
            func.max(EdinetDocument.submission_date).label("latest_submission"),
        )
        if condition.period_from is not None:
            latest_doc_stmt = latest_doc_stmt.where(
                EdinetDocument.submission_date >= condition.period_from
            )
        if condition.period_to is not None:
            latest_doc_stmt = latest_doc_stmt.where(
                EdinetDocument.submission_date <= condition.period_to
            )
        latest_doc = latest_doc_stmt.group_by(EdinetDocument.sec_code).subquery("latest_doc")
        doc = select(
            EdinetDocument.id.label("doc_id"),
            EdinetDocument.sec_code.label("sec_code"),
            EdinetDocument.submission_date.label("submission_date"),
        ).subquery("screen_doc")

        # 最新 PER / ROE 行（ documents の最新提出日に紐づく決算期が最新 ）
        latest_pl_period = (
            select(
                EdinetProfitAndLoss.edinet_document_id.label("doc_id"),
                func.max(EdinetProfitAndLoss.period_end_date).label("period_end_date"),
            )
            .group_by(EdinetProfitAndLoss.edinet_document_id)
            .subquery("latest_pl_period")
        )
        latest_pl = (
            select(
                EdinetProfitAndLoss.edinet_document_id.label("doc_id"),
                EdinetProfitAndLoss.period_end_date.label("period_end_date"),
                EdinetProfitAndLoss.eps.label("eps"),
                EdinetProfitAndLoss.roe.label("roe"),
            )
            .join(
                latest_pl_period,
                (EdinetProfitAndLoss.edinet_document_id == latest_pl_period.c.doc_id)
                & (EdinetProfitAndLoss.period_end_date == latest_pl_period.c.period_end_date),
            )
            .subquery("latest_pl")
        )

        latest_bs_period = (
            select(
                EdinetBalanceSheet.edinet_document_id.label("doc_id"),
                func.max(EdinetBalanceSheet.period_end_date).label("period_end_date"),
            )
            .group_by(EdinetBalanceSheet.edinet_document_id)
            .subquery("latest_bs_period")
        )
        latest_bs = (
            select(
                EdinetBalanceSheet.edinet_document_id.label("doc_id"),
                EdinetBalanceSheet.period_end_date.label("period_end_date"),
                EdinetBalanceSheet.bps.label("bps"),
            )
            .join(
                latest_bs_period,
                (EdinetBalanceSheet.edinet_document_id == latest_bs_period.c.doc_id)
                & (EdinetBalanceSheet.period_end_date == latest_bs_period.c.period_end_date),
            )
            .subquery("latest_bs")
        )

        latest_price_ts = (
            select(
                Stocks1d.symbol.label("symbol"),
                func.max(Stocks1d.timestamp).label("latest_ts"),
            )
            .group_by(Stocks1d.symbol)
            .subquery("latest_price_ts")
        )
        latest_price = (
            select(
                Stocks1d.symbol.label("symbol"),
                case(
                    (Stocks1d.adj_close.is_not(None), Stocks1d.adj_close),
                    else_=Stocks1d.close,
                ).label("price"),
            )
            .join(
                latest_price_ts,
                (Stocks1d.symbol == latest_price_ts.c.symbol)
                & (Stocks1d.timestamp == latest_price_ts.c.latest_ts),
            )
            .subquery("latest_price")
        )

        price = latest_price.c.price
        eps = latest_pl.c.eps
        bps = latest_bs.c.bps
        per = price / func.nullif(eps, 0)
        pbr = price / func.nullif(bps, 0)

        base = (
            select(
                StockCodeMapping.stock_code.label("symbol"),
                StockMaster.stock_name.label("name"),
                doc.c.submission_date.label("submission_date"),
                latest_pl.c.period_end_date.label("period_end_date"),
                price.label("price"),
                eps.label("eps"),
                bps.label("bps"),
                latest_pl.c.roe.label("roe"),
                per.label("per"),
                pbr.label("pbr"),
            )
            .select_from(doc)
            .join(
                latest_doc,
                (doc.c.sec_code == latest_doc.c.sec_code)
                & (doc.c.submission_date == latest_doc.c.latest_submission),
            )
            .join(latest_pl, latest_pl.c.doc_id == doc.c.doc_id)
            .join(latest_bs, latest_bs.c.doc_id == doc.c.doc_id)
            .join(StockCodeMapping, StockCodeMapping.sec_code == doc.c.sec_code)
            .outerjoin(StockMaster, StockMaster.stock_code == StockCodeMapping.stock_code)
            .outerjoin(latest_price, latest_price.c.symbol == StockCodeMapping.stock_code)
        )

        # 条件はすべて SQL 式中で適用する（Python 側で後フィルタしない）。
        if condition.per_min is not None:
            base = base.where(per >= condition.per_min)
        if condition.per_max is not None:
            base = base.where(per <= condition.per_max)
        if condition.pbr_min is not None:
            base = base.where(pbr >= condition.pbr_min)
        if condition.pbr_max is not None:
            base = base.where(pbr <= condition.pbr_max)
        if condition.roe_min is not None:
            base = base.where(latest_pl.c.roe >= condition.roe_min)
        if condition.period_from is not None:
            base = base.where(doc.c.submission_date >= condition.period_from)
        if condition.period_to is not None:
            base = base.where(doc.c.submission_date <= condition.period_to)

        return base

    async def run_page(
        self,
        condition: ScreeningCondition,
        *,
        limit: int = MAX_PAGE_SIZE,
        offset: int = 0,
        sort_by: object = None,
        sort_dir: object = None,
    ) -> tuple[List[Dict[str, Any]], int]:
        """指定条件で SQL 側絞り込みを行い ``(rows, total)`` を返す.

        ``total`` はページング前の全件数（暗黙の 100 件切り詰めなし）。
        取得行は DTO 化可能な辞書の列表現で返し、ORM を直接返さない。
        Story 3.2: ORDER BY はホワイトリストのカラム／方向のみを SQL へ渡し、
        タイブレーカー（symbol ASC / period_end_date DESC）で安定ページングする。
        """
        validate_pagination(offset, limit)
        if limit > MAX_PAGE_SIZE:
            raise FieldValidationError(message=f"limit must be <= {MAX_PAGE_SIZE}")
        sort_key, direction = normalize_sort(sort_by, sort_dir)
        base = self._build_screen_query(condition).subquery("screening_page")
        total_stmt = select(func.count()).select_from(base)
        total_result = await self.session.execute(total_stmt)
        total = int(total_result.scalar_one() or 0)

        order_by = [base.c[sort_key].desc() if direction == "desc" else base.c[sort_key].asc()]
        if sort_key != "symbol":
            order_by.append(base.c.symbol.asc())
        if sort_key != "period_end_date":
            order_by.append(base.c.period_end_date.desc())
        rows_stmt = select(base).order_by(*order_by).limit(limit).offset(offset)
        rows_result = await self.session.execute(rows_stmt)
        rows = [dict(row._mapping) for row in rows_result.all()]
        return rows, total

    async def delete_all(self) -> int:
        """テーブル内の全レコードを削除する。

        Returns:
            int: 削除された件数

        Notes:
            トランザクションのコミットは Service 層で行ってください。
        """
        try:
            stmt = delete(self.model)
            result = await self.session.execute(stmt)
            await self.session.flush()
            rc: Any = getattr(result, "rowcount", 0)
            return int(rc or 0)
        except SQLAlchemyError as e:
            logger.exception("delete_all failed: %s", e)
            raise


__all__ = ["ScreeningResultRepository"]
