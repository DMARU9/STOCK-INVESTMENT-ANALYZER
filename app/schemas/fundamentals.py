"""ファンダメンタル表示／比較用の Pydantic スキーマ.

7 指標（EPS / BPS / 売上 / 営業利益 / 純利益 / ROE / 自己資本比率）を
欠損時は `None` で保持する単一契約。ORM を直接レスポンスへ渡さず、
JSON API とフラグメントの両方がこの DTO を通して描画する。

`FinancialQueryService` の None→0 変換は経由しない（Story 2.4 Always 制約）。
"""

from __future__ import annotations

import math
from typing import Optional

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_FUNDAMENTALS_LIMIT = 100
NUMERIC_METRICS = (
    "eps",
    "bps",
    "net_sales",
    "operating_income",
    "net_income",
    "roe",
    "equity_ratio",
)


class FundamentalPoint(BaseModel):
    """1 銘柄分のファンダメンタル指標.

    7 指標はすべて `Optional[float]` で、未保存時は `None`（JSON の `null`）。
    描画側は `None` を em dash に変換し、`0` へ置き換えない。

    Attributes:
        symbol (str): 銘柄コード
        eps (Optional[float]): 1株当たり利益
        bps (Optional[float]): 1株当たり純資産
        net_sales (Optional[float]): 売上高
        operating_income (Optional[float]): 営業利益
        net_income (Optional[float]): 純利益（EDINET モデルに列が無いため通常は欠損）
        roe (Optional[float]): 自己資本利益率
        equity_ratio (Optional[float]): 自己資本比率
        period_end_date (Optional[str]): 採用した決算期（YYYY-MM-DD）
    """

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    symbol: str = Field(description="銘柄コード")
    eps: Optional[float] = Field(default=None, description="1株当たり利益")
    bps: Optional[float] = Field(default=None, description="1株当たり純資産")
    net_sales: Optional[float] = Field(default=None, description="売上高")
    operating_income: Optional[float] = Field(default=None, description="営業利益")
    net_income: Optional[float] = Field(default=None, description="純利益")
    roe: Optional[float] = Field(default=None, description="自己資本利益率（ROE）")
    equity_ratio: Optional[float] = Field(default=None, description="自己資本比率")
    period_end_date: Optional[str] = Field(default=None, description="決算期（YYYY-MM-DD）")

    @model_validator(mode="before")
    @classmethod
    def _reject_nan_and_infinity(cls, values: object) -> object:
        """NaN / Infinity は None へ正規化し、誤った数値として返さない."""
        if not isinstance(values, dict):
            return values
        cleaned = dict(values)
        for key in NUMERIC_METRICS:
            value = cleaned.get(key)
            if value is None or isinstance(value, bool):
                continue
            if isinstance(value, (float, Decimal)):
                try:
                    number = float(value)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not math.isfinite(number):
                    cleaned[key] = None
            elif isinstance(value, str):
                stripped = value.strip().lower()
                if stripped in (
                    "nan",
                    "+nan",
                    "-nan",
                    "inf",
                    "+inf",
                    "-inf",
                    "infinity",
                    "+infinity",
                    "-infinity",
                ):
                    cleaned[key] = None
        return cleaned


class FundamentalComparison(BaseModel):
    """ファンダメンタル一覧のページネーション envelope.

    単一銘柄取得・複数銘柄比較のどちらもこの envelope で返す。
    順序はリクエスト順（比較Listでは利用者の追加順）を保持する.

    Attributes:
        items (list[FundamentalPoint]): 指標一覧
        total (int): ページング前の件数
        limit (int): 取得上限（最大100）
        offset (int): 取得開始位置
        next_cursor (Optional[str]): 次ページのカーソル（offset 方式のため常に None）
    """

    model_config = ConfigDict(extra="forbid")

    items: list[FundamentalPoint] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    limit: int = Field(default=MAX_FUNDAMENTALS_LIMIT, ge=1, le=MAX_FUNDAMENTALS_LIMIT)
    offset: int = Field(default=0, ge=0)
    next_cursor: Optional[str] = Field(default=None)


class CompareRequest(BaseModel):
    """複数銘柄比較のリクエスト DTO.

    Attributes:
        symbols (list[str]): 比較対象の銘柄コード（最大100件）
    """

    model_config = ConfigDict(extra="forbid")

    symbols: list[str] = Field(default_factory=list, max_length=MAX_FUNDAMENTALS_LIMIT)


__all__ = [
    "MAX_FUNDAMENTALS_LIMIT",
    "FundamentalPoint",
    "FundamentalComparison",
    "CompareRequest",
]
