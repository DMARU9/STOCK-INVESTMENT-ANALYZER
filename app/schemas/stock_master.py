"""銘柄検索のスキーマ定義.

検索候補 DTO とページネーション envelope を定義する。ORM を直接返さず、
API の `response_model` 契約を固定する。
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class StockSearchCandidate(BaseModel):
    """検索候補 1 件分の DTO.

    Attributes:
        code (str): 銘柄コード
        name (str): 銘柄名
    """

    model_config = ConfigDict(from_attributes=True)

    code: str = Field(description="銘柄コード")
    name: str = Field(description="銘柄名")


class StockSearchResponse(BaseModel):
    """検索結果のページネーション envelope.

    Attributes:
        items (list[StockSearchCandidate]): 候補一覧
        total (int): 総件数
        limit (int): 取得上限
        offset (int): 取得開始位置
        next_cursor (Optional[str]): 次ページのカーソル（offset 方式のため常に None）
    """

    items: list[StockSearchCandidate]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    next_cursor: Optional[str] = None


__all__ = ["StockSearchCandidate", "StockSearchResponse"]
