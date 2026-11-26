"""ファンダメンタル表示用の読み取り Service.

EDINET の既存 Repository（``get_latest_by_sec_codes()``）のみを経由して
指標を DTO 化する。``FinancialQueryService`` の None→0 変換は利用しない
（Story 2.4 の Always / Never 制約）。SQL は Repository が所有し、この
Service は ``AsyncSession`` / commit を直接触らない。

JPX 銘柄コード（例: ``7203.T``）から EDINET 提出企業コード（sec_code）への
解決は ``StockCodeMappingRepository`` を通す。マッピングが存在しない場合は
入力値をそのまま sec_code として扱い、EDINET 側の一致を試みる。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable, List, Optional

from app.repositories.market_data.edinet import (
    EdinetBalanceSheetRepository,
    EdinetDividendMetricsRepository,
    EdinetDocumentRepository,
    EdinetProfitAndLossRepository,
)
from app.repositories.market_data.stock_master.stock_code_mapping_repository import (
    StockCodeMappingRepository,
)
from app.schemas.fundamentals import MAX_FUNDAMENTALS_LIMIT, FundamentalComparison, FundamentalPoint


def _as_float(value: Any) -> Optional[float]:
    """Decimal / str / None を欠損を保持したまま float へ変換する.

    ``None`` は ``0`` に置き換えない（Story 2.4 Never）。NaN / Infinity も
    実数ではないため欠損として扱う。
    """
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _period(value: Any) -> Optional[str]:
    """決算期を ``YYYY-MM-DD`` 文字列へ正規化する（欠損は None）。"""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text or None


class FundamentalViewService:
    """複数銘柄のファンダメンタル指標を DTO として返す読み取り Service."""

    def __init__(
        self,
        balance_repo: EdinetBalanceSheetRepository,
        profit_and_loss_repo: EdinetProfitAndLossRepository,
        dividend_metrics_repo: EdinetDividendMetricsRepository,
        document_repo: EdinetDocumentRepository,
        stock_code_mapping_repo: StockCodeMappingRepository,
    ) -> None:
        """required repositories を受け取る（SQL は持たない）."""
        self._balance_repo = balance_repo
        self._pl_repo = profit_and_loss_repo
        self._metrics_repo = dividend_metrics_repo
        self._document_repo = document_repo
        self._mapping_repo = stock_code_mapping_repo

    async def _resolve_sec_codes(self, symbols: Iterable[str]) -> dict[str, str]:
        """JPX コード→EDINET sec_code の対応表を作る."""
        resolved: dict[str, str] = {}
        for symbol in symbols:
            mapping = await self._mapping_repo.get_by_stock_code(symbol)
            resolved[symbol] = getattr(mapping, "sec_code", None) or symbol if mapping else symbol
        return resolved

    async def _documents_by_id(self, sec_codes: Iterable[str]) -> dict[int, Any]:
        """最新ドキュメントを id→document の辞書で返す（sec_code の逆引き用）."""
        documents = await self._document_repo.get_latest_by_sec_codes(list(sec_codes))
        return {doc.id: doc for doc in documents if getattr(doc, "id", None) is not None}

    async def _record_owner(self, record: Any, documents: dict[int, Any]) -> Optional[str]:
        """レコードが紐づくドキュメントから sec_code を取り出す.

        最新ドキュメント一覧に無い場合（例: より古い提出書類が最新期として
        選ばれた場合）は、既存 Repository の ``get`` で個別に解決する。
        """
        document_id = getattr(record, "edinet_document_id", None)
        document = documents.get(document_id)
        if document is None and document_id is not None:
            document = await self._document_repo.get(document_id)
            if document is not None:
                documents[document_id] = document
        return getattr(document, "sec_code", None) if document else None

    @staticmethod
    def _add_point(
        points: dict[str, FundamentalPoint],
        symbol: str,
        sec_code: str,
        owner: Optional[str],
        **fields: Any,
    ) -> None:
        """sec_code が一致する銘柄の DTO へ欠損を保持したまま値をマージする."""
        if owner != sec_code:
            return
        point = points.get(symbol)
        if point is None:
            point = FundamentalPoint(symbol=symbol)
            points[symbol] = point
        update = {key: _as_float(value) for key, value in fields.items()}
        period = _period(fields.get("period_end_date"))
        # 既に他テーブルから入った値を None で上書きしない。また古い決算期の
        # EPS で新しい決算期の値を上書きしない（複数テーブルに eps が存在するため）。
        for key, value in update.items():
            if value is None:
                continue
            if (
                key == "eps"
                and point.eps is not None
                and point.period_end_date is not None
                and period is not None
                and period < point.period_end_date
            ):
                continue
            setattr(point, key, value)
        # 最も新しい決算期を採用する。
        if period and (point.period_end_date is None or period > point.period_end_date):
            point.period_end_date = period

    async def get_comparison(
        self, symbols: list[str], *, limit: int = MAX_FUNDAMENTALS_LIMIT, offset: int = 0
    ) -> FundamentalComparison:
        """複数銘柄の指標をリクエスト順で返す（None→0 変換なし）."""
        # 上限を守りつつ、順序と重複を保持する（比較列は利用者の追加順）。
        unique = list(dict.fromkeys(symbols))
        total = len(unique)
        page = unique[offset : offset + limit]
        if not page:
            return FundamentalComparison(items=[], total=total, limit=limit, offset=offset)

        sec_by_symbol = await self._resolve_sec_codes(page)
        sec_codes = list(dict.fromkeys(sec_by_symbol.values()))
        documents = await self._documents_by_id(sec_codes)

        balance, profits, metrics = await self._load_records(sec_codes)

        points: dict[str, FundamentalPoint] = {}
        for symbol in page:
            sec_code = sec_by_symbol[symbol]
            points[symbol] = FundamentalPoint(symbol=symbol)

        for record in balance:
            owner = await self._record_owner(record, documents)
            for symbol, sec_code in sec_by_symbol.items():
                self._add_point(
                    points,
                    symbol,
                    sec_code,
                    owner,
                    bps=getattr(record, "bps", None),
                    equity_ratio=getattr(record, "equity_ratio", None),
                    period_end_date=getattr(record, "period_end_date", None),
                )

        for record in profits:
            owner = await self._record_owner(record, documents)
            for symbol, sec_code in sec_by_symbol.items():
                self._add_point(
                    points,
                    symbol,
                    sec_code,
                    owner,
                    net_sales=getattr(record, "net_sales", None),
                    operating_income=getattr(record, "operating_income", None),
                    eps=getattr(record, "eps", None),
                    period_end_date=getattr(record, "period_end_date", None),
                )

        for owner, record in metrics:
            for symbol, sec_code in sec_by_symbol.items():
                self._add_point(
                    points,
                    symbol,
                    sec_code,
                    owner,
                    eps=getattr(record, "eps", None),
                    period_end_date=getattr(record, "period_end_date", None),
                )

        return FundamentalComparison(
            items=[points[symbol] for symbol in page],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def _load_records(self, sec_codes: List[str]) -> tuple[list[Any], list[Any], list[Any]]:
        """最新レコードを既存 Repository 経由で取得する（SQL は持たない）."""
        balance = await self._balance_repo.get_latest_by_sec_codes(sec_codes)
        profits = await self._pl_repo.get_latest_by_sec_codes(sec_codes)
        # 配当メトリクス Repository には一括取得が無いため、既存の
        # find_latest_by_sec_code() を抬起対象コード数（最大100）だけ呼ぶ。
        metrics = []
        for sec_code in sec_codes:
            record = await self._metrics_repo.find_latest_by_sec_code(sec_code)
            if record is not None:
                # 呼び出し元 sec_code が確定しているため、ドキュメント逆引き不要。
                metrics.append((sec_code, record))
        return list(balance), list(profits), metrics

    async def get_one(self, symbol: str) -> FundamentalComparison:
        """単一銘柄の指標を envelope で返す（比較 API と同じ DTO）."""
        return await self.get_comparison([symbol], limit=1, offset=0)


__all__ = ["FundamentalViewService"]
