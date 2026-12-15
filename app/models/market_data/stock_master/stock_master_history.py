"""銘柄マスタ履歴モデル（stock_master_history）.

JPX 銘柄マスタの取得スナップショットごとに、銘柄の属性（市場区分・業種・規模・
銘柄名・有効フラグ）を時点付きで追記専用に蓄積するテーブルです。

現行マスタ `stock_master` は取得のたびに再構築されるため、上場廃止銘柄は
行ごと消えてしまいます。この履歴により「過去のいつ・どの銘柄が上場していたか」
を再現でき、生存者バイアス（survivorship bias）を避けたバックテストが可能に
なります。`stock_master` 自体は現行銘柄の参照用として従来どおり保持します。

有効期間は SCD Type 2 形式です。
- `valid_from`: この属性が有効になった取得日（JPX の data_date 由来）。
- `valid_to`: この属性が置き換わった取得日。現在有効な期間は NULL です。

廃止は「JPX 一覧から消えた銘柄」を取得日に検知したことを意味します。
履歴行は原則として上書きせず、変更があれば旧期間を閉じて新期間を追加します
（例外として `valid_to` のみ、後続期間の開始時に閉じます）。
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import Date, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin


class StockMasterHistory(SerialPKMixin, TimestampMixin, Base):
    """銘柄マスタ履歴（stock_master_history）.

    テーブル名: stock_master_history
    追記専用（valid_to を閉じる更新を除く）。一意制約は付けません。
    期間の整合はリポジトリ側で行います。
    """

    __tablename__ = "stock_master_history"

    # 銘柄コード（stock_master.stock_code と同一。FK は付けません:
    # 現行マスタは再構築で再生成されるため、コードを保持して突合します）
    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 銘柄名（当時の表示名）
    stock_name: Mapped[str] = mapped_column(String(100), nullable=False)

    # 市場区分・業種・規模（FK。属性変更履歴として保持します）
    market_category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("market_category_master.id"), nullable=True
    )
    sector_33_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sector_33_master.id"), nullable=True
    )
    sector_17_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sector_17_master.id"), nullable=True
    )
    scale_id: Mapped[Optional[int]] = mapped_column(ForeignKey("scale_master.id"), nullable=True)

    # 有効フラグ（1: JPX 一覧に存在 / 0: 廃止として検知された期間）
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # 有効期間 [valid_from, valid_to)（SCD Type 2）。
    # valid_from は取得日（JPX data_date）で、この属性が初めて観測された日。
    # valid_to が NULL の間が現在有効な期間です。
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    __table_args__ = (
        Index("idx_stock_master_history_stock_code", "stock_code"),
        Index("idx_stock_master_history_valid_period", "valid_from", "valid_to"),
        Index("idx_stock_master_history_asof", "stock_code", "valid_from"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの文字列表現を返します."""
        return (
            f"<StockMasterHistory id={self.id!r} stock_code={self.stock_code!r} "
            f"valid_from={self.valid_from!r} valid_to={self.valid_to!r} "
            f"is_active={self.is_active!r}>"
        )
