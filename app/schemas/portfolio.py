"""ポートフォリオ評価額関連スキーマ.

AD-10 の `PortfolioValuation` は 4 フィールドで厳密に定義し、構造化警告は
ラッパー `PortfolioValuationResponse` 側に分離する。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PortfolioValuation(BaseModel):
    """ポートフォリオ評価額（AD-10 の 4 フィールド厳守）."""

    model_config = ConfigDict(from_attributes=True)

    total_valuation: int = Field(..., description="評価額合計（円・整数）")
    excluded_symbols: list[str] = Field(..., description="価格未取得で除外した銘柄コード")
    excluded_count: int = Field(..., description="除外した銘柄数")
    computed_at: datetime = Field(..., description="算出時刻（ISO-8601）")


class ValuationWarning(BaseModel):
    """価格未取得などの構造化警告."""

    code: str = Field(..., description="警告コード")
    message: str = Field(..., description="警告メッセージ")
    affected: list[str] = Field(..., description="影響を受けた銘柄コード")


class PortfolioValuationResponse(BaseModel):
    """評価額と任意の警告をまとめた API レスポンス."""

    valuation: PortfolioValuation = Field(..., description="評価額")
    warning: ValuationWarning | None = Field(default=None, description="構造化警告")


__all__ = ["PortfolioValuation", "ValuationWarning", "PortfolioValuationResponse"]
