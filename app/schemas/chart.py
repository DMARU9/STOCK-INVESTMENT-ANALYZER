"""チャート用 Pydantic スキーマ.

価格時系列の単一契約 (``OHLCVPoint``) と件数上限付き envelope
(``OHLCVResponse``) を定義する。ORM を直接レスポンスへ渡さず、
全画面がこのスキーマを通して価格データをやり取りする。
"""

from __future__ import annotations

from datetime import date, datetime
import math
from typing import ClassVar, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import ConfigDict, Field, field_serializer, field_validator, model_validator

from app.schemas.core.base import BaseSchema

MAX_CHART_LIMIT = 100
_JST = ZoneInfo("Asia/Tokyo")
#  intraday 系は JST の YYYY-MM-DDTHH:MM（秒以下切捨て）、日足系は YYYY-MM-DD
INTRADAY_TIMEFRAMES = frozenset({"1m", "5m", "15m", "30m", "1h"})
DAILY_TIMEFRAMES = frozenset({"1d", "1wk", "1mo"})
_TIME_FORMATS = frozenset({"daily", "intraday"})


def _to_jst_date_string(
    value: Union[str, date, datetime],
    *,
    time_format: str = "daily",
) -> str:
    """入力時刻を JST の表示文字列へ正規化する.

    timezone-aware な値は JST へ変換し、timezone-naive な値は既に JST と
    みなす（DB 保存側の規約に合わせる）。

    Args:
        value (Union[str, date, datetime]): 正規化する時刻
        time_format (str): ``"daily"`` なら ``YYYY-MM-DD``、
            ``"intraday"`` なら ``YYYY-MM-DDTHH:MM``（秒以下は切捨て）

    Returns:
        str: JST の表示形式文字列

    Raises:
        ValueError: 時刻として解釈できない値、または不正な time_format が渡された場合
    """
    if time_format not in _TIME_FORMATS:
        raise ValueError(f"Invalid time format: {time_format!r}")
    if isinstance(value, datetime):
        jst = value.astimezone(_JST) if value.tzinfo is not None else value.replace(tzinfo=_JST)
        return jst.strftime("%Y-%m-%dT%H:%M" if time_format == "intraday" else "%Y-%m-%d")
    if isinstance(value, date):
        # date には時刻成分が無いため、intraday でも 00:00 として扱う
        return value.strftime("%Y-%m-%dT00:00" if time_format == "intraday" else "%Y-%m-%d")
    if isinstance(value, str):
        parsed: date | datetime | None = None
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = date.fromisoformat(value.strip())
            except ValueError as exc:
                raise ValueError(f"Invalid time value: {value!r}") from exc
        return _to_jst_date_string(parsed, time_format=time_format)
    raise ValueError(f"Invalid time value: {value!r}")


def _time_format_for_timeframe(timeframe: str) -> str:
    """時間軸から表示形式（``daily`` / ``intraday``）を返す.

    Args:
        timeframe (str): 時間軸（1m/5m/15m/30m/1h/1d/1wk/1mo）

    Returns:
        str: ``"intraday"`` または ``"daily"``

    Raises:
        ValueError: 未知の時間軸が渡された場合
    """
    if timeframe in INTRADAY_TIMEFRAMES:
        return "intraday"
    if timeframe in DAILY_TIMEFRAMES:
        return "daily"
    raise ValueError(f"Invalid timeframe: {timeframe!r}")


def _is_canonical_time(value: str) -> bool:
    """正規化済みの表示形式かどうかを判定する.

    Args:
        value (str): 判定する時刻文字列

    Returns:
        bool: ``YYYY-MM-DD`` または ``YYYY-MM-DDTHH:MM`` なら True
    """
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat() == value
        if len(value) == 16:
            return datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M") == value
    except ValueError:
        return False
    return False


class _OHLCVSchemaBase(BaseSchema):
    """チャート用スキーマの基底クラス.

    ``BaseSchema`` の設定（``from_attributes`` / ``extra='forbid'`` /
    ``validate_assignment``）を引き継ぐ。

    Note:
        ``id`` / ``created_at`` / ``updated_at`` を ``ClassVar[None]`` で
        上書きするのは、継承元 ``BaseSchema`` の必須（だが価格 DTO には不要な）
        3 フィールドをクラス定数化してモデルフィールドから除外するため。
        下記の no-op シリアライザは、継承元 ``BaseSchema`` の
        ``@field_serializer("created_at", "updated_at")`` が消えた
        フィールドを参照して Pydantic の生成エラーになるのを防ぐための
        上書きであり、それ以外の目的では使わない。
    """

    id: ClassVar[None] = None
    created_at: ClassVar[None] = None
    updated_at: ClassVar[None] = None

    @field_serializer("created_at", "updated_at", check_fields=False)
    def _serialize_datetimes(self, v=None, _info=None):
        """継承元シリアライザを無効化する（フィールドは既に除外済み）."""
        return None


class OHLCVPoint(_OHLCVSchemaBase):
    """チャート 1 点分の OHLCV DTO.

    Attributes:
        time (str): JST の ``YYYY-MM-DD``（日足系）または
            ``YYYY-MM-DDTHH:MM``（intraday 系）
        open (float): 始値
        high (float): 高値
        low (float): 安値
        close (float): 終値（``adj_close`` 存在時は調整後終値）
        volume (Optional[int]): 出来高（欠損時は None、0 に置換しない）
    """

    model_config = ConfigDict(
        from_attributes=True,
        validate_assignment=True,
        extra="forbid",
    )

    time: str = Field(description="JST の YYYY-MM-DD または YYYY-MM-DDTHH:MM")
    open: float = Field(description="始値")
    high: float = Field(description="高値")
    low: float = Field(description="安値")
    close: float = Field(description="終値")
    volume: Optional[int] = Field(default=None, description="出来高（欠損時は None）")

    @field_validator("time", mode="before")
    @classmethod
    def normalize_time(cls, value: Union[str, date, datetime]) -> str:
        """入力時刻を JST 表示文字列へ正規化する.

        ``YYYY-MM-DDTHH:MM`` の文字列は intraday の正規形としてそのまま保持し、
        それ以外（date / datetime / ISO タイムスタンプ）は日足の
        ``YYYY-MM-DD`` へ変換する。intraday の ``HH:MM`` をサービスが
        直接渡すため、ここで日付へ丸めない。

        Args:
            value (Union[str, date, datetime]): 入力時刻

        Returns:
            str: JST の ``YYYY-MM-DD`` または ``YYYY-MM-DDTHH:MM`` 形式文字列
        """
        del cls  # validator はインスタンス状態を持たない
        if isinstance(value, str) and len(value) == 16 and _is_canonical_time(value):
            return value
        return _to_jst_date_string(value)

    @field_validator("time")
    @classmethod
    def validate_time_format(cls, value: str) -> str:
        """表示形式が ``YYYY-MM-DD`` または ``YYYY-MM-DDTHH:MM`` であることを検証する."""
        if not _is_canonical_time(value):
            raise ValueError("time must be YYYY-MM-DD (daily) or YYYY-MM-DDTHH:MM (intraday)")
        return value

    @field_validator("open", "high", "low", "close")
    @classmethod
    def validate_finite_price(cls, value: float) -> float:
        """価格が有限値（NaN / Infinity 以外）であることを検証する.

        JSONResponse は allow_nan=False でシリアライズするため、非有限値が
        入ると API が 500 になる。ここで 422 に変換して拒否する。
        """
        if not math.isfinite(value):
            raise ValueError("price must be a finite number")
        return value


class OHLCVResponse(_OHLCVSchemaBase):
    """OHLCV 時系列のページネーション envelope.

    Attributes:
        items (list[OHLCVPoint]): OHLCV ポイント一覧（時刻昇順・重複なし）
        total (int): ページング前の全件数（生レコード数）
        limit (int): 取得上限（最大100）
        offset (int): 取得開始位置
        next_cursor (Optional[str]): 次ページカーソル（offset 方式のため常に None）
    """

    items: list[OHLCVPoint] = Field(default_factory=list, description="OHLCV ポイント一覧")
    total: int = Field(default=0, ge=0, description="全件数")
    limit: int = Field(
        default=MAX_CHART_LIMIT,
        ge=1,
        le=MAX_CHART_LIMIT,
        description="取得上限（最大100）",
    )
    offset: int = Field(default=0, ge=0, description="取得開始位置")
    next_cursor: Optional[str] = Field(default=None, description="次ページカーソル")

    @model_validator(mode="after")
    def validate_items_are_sorted_and_unique(self):
        """Always 制約（時刻昇順・重複なし）を envelope 自身でも守る."""
        times = [item.time for item in self.items]
        if len(times) != len(set(times)):
            raise ValueError("items must have unique time values")
        if times != sorted(times):
            raise ValueError("items must be in ascending time order")
        return self


__all__ = [
    "DAILY_TIMEFRAMES",
    "INTRADAY_TIMEFRAMES",
    "MAX_CHART_LIMIT",
    "OHLCVPoint",
    "OHLCVResponse",
    "_time_format_for_timeframe",
    "_to_jst_date_string",
]
