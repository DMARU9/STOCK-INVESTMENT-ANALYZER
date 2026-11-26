"""Story 3.1: スクリーニング条件・結果の Pydantic スキーマ.

条件 DTO は PER / PBR / ROE / 期間を保持し、API・Service・Repository が
共通して利用する。結果は 5 項目 envelope（items / total / limit / offset /
next_cursor）で返し、上限は 100 に固定する。数値の欠損は ``None`` で保持し、
描画側が ``—`` へ変換する（``0`` / ``N/A`` / 空欄で埋めない）。
"""

from __future__ import annotations

import math
from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PAGE_SIZE = 100

# Story 3.2: ソートはホワイトリストのカラムのみを SQL へ渡す。
SORT_KEYS = ("symbol", "period_end_date", "price", "per", "pbr", "roe")
DEFAULT_SORT_KEY = "symbol"
DEFAULT_SORT_DIR = "asc"


def normalize_sort(sort_by: object, sort_dir: object) -> tuple[str, str]:
    """ソートキー／方向を検証し、(key, direction) を返す.

    ホワイトリスト外のキーはペアごと既定（symbol / asc）へフォールバックする。
    方向は `desc` のみ受け付け、それ以外は `asc` とする（500 にしない）。
    """
    if sort_by not in SORT_KEYS:
        return DEFAULT_SORT_KEY, DEFAULT_SORT_DIR
    direction = "desc" if sort_dir == "desc" else "asc"
    return str(sort_by), direction


def _finite_float(value: object) -> Optional[float]:
    """有限の float へ変換する。不正値・NaN / Infinity は None を返す。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


class ScreeningCondition(BaseModel):
    """スクリーニング条件 DTO.

    PER / PBR は上下限、ROE は下限のみを保持する（未指定は None）。
    期間は ``period_from`` / ``period_to`` の ISO 日付文字列で受け取る。
    指定された条件は Repository の SQL 式中で適用され、Python 側の
    後フィルタリングは行わない。
    """

    model_config = ConfigDict(extra="forbid")

    per_min: Optional[float] = Field(default=None, description="PER 下限")
    per_max: Optional[float] = Field(default=None, description="PER 上限")
    pbr_min: Optional[float] = Field(default=None, description="PBR 下限")
    pbr_max: Optional[float] = Field(default=None, description="PBR 上限")
    roe_min: Optional[float] = Field(default=None, description="ROE 下限（%）")
    period_from: Optional[date] = Field(default=None, description="期間開始日（ISO）")
    period_to: Optional[date] = Field(default=None, description="期間終了日（ISO）")

    @field_validator(
        "per_min",
        "per_max",
        "pbr_min",
        "pbr_max",
        "roe_min",
        mode="before",
    )
    @classmethod
    def _coerce_finite(cls, value: object) -> Optional[float]:
        """文字列クエリを有限 float へ正規化する。"""
        result = _finite_float(value)
        if result is None and value not in (None, ""):
            raise ValueError("must be a finite number")
        return result

    @model_validator(mode="after")
    def validate_ranges(self) -> "ScreeningCondition":
        """下限 <= 上限、開始日 <= 終了日を検証する。

        不正な組み合わせは黙って落とさず 422 として拒否する（ROE 指定を
        「未指定扱い」にしない制約）。
        """
        if self.per_min is not None and self.per_max is not None:
            if self.per_min > self.per_max:
                raise ValueError("per_min must be <= per_max")
        if self.pbr_min is not None and self.pbr_max is not None:
            if self.pbr_min > self.pbr_max:
                raise ValueError("pbr_min must be <= pbr_max")
        if self.period_from is not None and self.period_to is not None:
            if self.period_from > self.period_to:
                raise ValueError("period_from must be <= period_to")
        return self

    def describe(self) -> list[str]:
        """条件一覧を日本語テキストで返す（0件状態の再表示用）。"""
        described: list[str] = []
        if self.per_min is not None or self.per_max is not None:
            low = f"{self.per_min:.2f}" if self.per_min is not None else "指定なし"
            high = f"{self.per_max:.2f}" if self.per_max is not None else "指定なし"
            described.append(f"PER: {low} 〜 {high}")
        if self.pbr_min is not None or self.pbr_max is not None:
            low = f"{self.pbr_min:.2f}" if self.pbr_min is not None else "指定なし"
            high = f"{self.pbr_max:.2f}" if self.pbr_max is not None else "指定なし"
            described.append(f"PBR: {low} 〜 {high}")
        if self.roe_min is not None:
            described.append(f"ROE: {self.roe_min:.2f} 以上")
        if self.period_from is not None or self.period_to is not None:
            low = self.period_from.isoformat() if self.period_from else "指定なし"
            high = self.period_to.isoformat() if self.period_to else "指定なし"
            described.append(f"期間: {low} 〜 {high}")
        return described


class ScreeningResultItem(BaseModel):
    """1 銘柄のスクリーニング結果 DTO（ORM を直接返さない）。"""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    symbol: str = Field(description="銘柄コード")
    name: Optional[str] = Field(default=None, description="銘柄名")
    period_end_date: Optional[str] = Field(default=None, description="決算期（YYYY-MM-DD）")
    price: Optional[float] = Field(default=None, description="最新価格（adj_close 優先）")
    eps: Optional[float] = Field(default=None, description="1株当たり利益")
    bps: Optional[float] = Field(default=None, description="1株当たり純資産")
    roe: Optional[float] = Field(default=None, description="ROE")
    per: Optional[float] = Field(default=None, description="PER（価格 ÷ EPS）")
    pbr: Optional[float] = Field(default=None, description="PBR（価格 ÷ BPS）")

    @model_validator(mode="before")
    @classmethod
    def _sanitize_numbers(cls, values: object) -> object:
        """NaN / Infinity は None へ正規化し、JSON シリアライズ事故を防ぐ。"""
        if not isinstance(values, dict):
            return values
        cleaned = dict(values)
        for key in ("price", "eps", "bps", "roe", "per", "pbr"):
            number = _finite_float(cleaned.get(key))
            cleaned[key] = number
        return cleaned


class ScreeningRunResponse(BaseModel):
    """一覧のページネーション envelope（上限100・offset 方式）。"""

    model_config = ConfigDict(extra="forbid")

    items: list[ScreeningResultItem] = Field(default_factory=list)
    total: int = Field(default=0, ge=0, description="ページング前の全件数")
    limit: int = Field(default=MAX_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0)
    next_cursor: Optional[str] = Field(
        default=None, description="次ページの offset（offset 方式のため文字列）"
    )


__all__ = [
    "DEFAULT_SORT_DIR",
    "DEFAULT_SORT_KEY",
    "MAX_PAGE_SIZE",
    "SORT_KEYS",
    "ScreeningCondition",
    "ScreeningResultItem",
    "ScreeningRunResponse",
    "normalize_sort",
]
