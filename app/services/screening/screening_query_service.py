"""Story 3.1: 複合条件スクリーニングの読み取り Service.

条件 DTO を Repository へ渡すだけであり、SQL / AsyncSession / commit は
持たない（レイヤー依存順を遵守）。`ScreeningService` の業種別スコアリング
経路は変更しない。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.repositories.screening import ScreeningResultRepository
from app.schemas.screening import (
    MAX_PAGE_SIZE,
    ScreeningCondition,
    ScreeningResultItem,
    ScreeningRunResponse,
    normalize_sort,
)


class ScreeningQueryService:
    """条件 DTO → Repository 呼び出し → envelope DTO 化のみを行う."""

    def __init__(self, repository: ScreeningResultRepository) -> None:
        """Repository を注入する（SQL は持たない）。"""
        self._repository = repository

    @staticmethod
    def _text(value: Any) -> Optional[str]:
        """日付 / 文字列 / None を文字列表現へ正規化する。"""
        if value is None:
            return None
        return str(value)

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        """Decimal / str / None を有限 float へ正規化する（欠損は None のまま）。"""
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number

    def _to_item(self, row: Dict[str, Any]) -> ScreeningResultItem:
        """Repository の行辞書を DTO 化する（欠損保持・0 埋めなし）。"""
        return ScreeningResultItem(
            symbol=str(row.get("symbol") or ""),
            name=self._text(row.get("name")),
            period_end_date=self._text(row.get("period_end_date")),
            price=self._number(row.get("price")),
            eps=self._number(row.get("eps")),
            bps=self._number(row.get("bps")),
            roe=self._number(row.get("roe")),
            per=self._number(row.get("per")),
            pbr=self._number(row.get("pbr")),
        )

    async def run(
        self,
        condition: ScreeningCondition,
        *,
        limit: int = MAX_PAGE_SIZE,
        offset: int = 0,
        sort_by: object = None,
        sort_dir: object = None,
    ) -> ScreeningRunResponse:
        """条件に一致する銘柄をページングして envelope で返す.

        Story 3.2: sort をホワイトリストで検証して Repository へ転送する。
        """
        sort_key, direction = normalize_sort(sort_by, sort_dir)
        rows: List[Dict[str, Any]]
        total: int
        rows, total = await self._repository.run_page(
            condition, limit=limit, offset=offset, sort_by=sort_key, sort_dir=direction
        )
        next_offset = offset + len(rows)
        next_cursor = str(next_offset) if next_offset < total else None
        return ScreeningRunResponse(
            items=[self._to_item(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
            next_cursor=next_cursor,
        )


__all__ = ["ScreeningQueryService"]
