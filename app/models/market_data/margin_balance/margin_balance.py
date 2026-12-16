"""銘柄別信用取引残高（日次）モデル.

JPX が無料公開している「銘柄別信用取引残高」（申込み現在）を、
対象日×銘柄×種別の単位で追記専用に蓄積するテーブルです。

時点整合の考え方:
- ``target_date`` は残高の基準日（申込日）、``published_at`` は公表日時です。
  バックテストでは ``published_at <= as_of`` の行だけを使います。
- 同じ対象日でも PDF が差し替え・再公表された場合は既存行を上書きせず、
  新しい ``revision`` の行を追記します（``is_latest`` で最新版を識別）。
- 同一 (target_date, sec_code, balance_type, revision) 内の再取得は
  冪等です（リポジトリ側で重複投入を排除します）。

値の単位は PDF と同じ「1株・1円」です。金額は BigInteger で保持します。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

#: 取得元識別子（JPX 公式のみを使う。株探など蓄積禁止の媒体は使わない）
MARGIN_SOURCE_JPX = "jpx"

#: 信用取引残高の種別
BALANCE_TYPE_MARGIN_TOTAL = "margin_total"
BALANCE_TYPE_MARGIN_NEGOTIABLE = "margin_negotiable"
BALANCE_TYPE_MARGIN_STANDARDIZED = "margin_standardized"

#: 保存する種別の一覧
BALANCE_TYPES = (
    BALANCE_TYPE_MARGIN_TOTAL,
    BALANCE_TYPE_MARGIN_NEGOTIABLE,
    BALANCE_TYPE_MARGIN_STANDARDIZED,
)

#: PDF 解析の抽出バージョン。列位置の解釈を変えたら上げます。
MARGIN_EXTRACT_VERSION = "1"


class MarginBalance(SerialPKMixin, TimestampMixin, Base):
    """銘柄別信用取引残高（日次・追記専用）.

    テーブル名: margin_balance

    一意制約 (target_date, sec_code, balance_type, revision) で
    同一版の再取得を冪等にし、訂正・再公表は revision を上げた新行として
    追加します。既存行の UPDATE / DELETE は行いません
    （``is_latest`` フラグのみ運用で付け替えます）。
    """

    __tablename__ = "margin_balance"

    # 残高の基準日（申込日。JPX の表紙に「YYYY/MM/DD 申込み現在」とある日付）
    target_date: Mapped[date] = mapped_column(Date, nullable=False)

    # 銘柄コード（JPX 表記の5桁。例: 13010、137A0）
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 新証券コード（ISIN。例: JP3257200000）
    isin_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # 種別（BALANCE_TYPES のいずれか）
    balance_type: Mapped[str] = mapped_column(String(40), nullable=False)

    # 信用買い残（株数・金額）
    margin_buy_shares: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    margin_buy_value: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    # 信用売り残（株数・金額）
    margin_sell_shares: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    margin_sell_value: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )

    # 公表日時（時点整合の基準。PDF 上部の公表日時。不明時は取得日時）
    published_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 取得日時
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 取得元（jpx のみ）
    source: Mapped[str] = mapped_column(
        String(30), nullable=False, default=MARGIN_SOURCE_JPX, server_default=text("'jpx'")
    )

    # 取得元 URL（生 PDF の URL）
    source_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # 生データの保存先（PDF パス）
    raw_path: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # 版（1=初回公表。再公表・訂正のたびに+1）
    revision: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )

    # 最新版か（同じ target_date×sec_code×balance_type で最新の revision のみ True）
    is_latest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )

    # 抽出バージョン（解析ロジックの版）
    extract_version: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default=MARGIN_EXTRACT_VERSION,
        server_default=text("'1'"),
    )

    __table_args__ = (
        UniqueConstraint(
            "target_date",
            "sec_code",
            "balance_type",
            "revision",
            name="uix_margin_balance_date_code_type_rev",
        ),
        Index("idx_margin_balance_date", "target_date"),
        Index("idx_margin_balance_code_date", "sec_code", "target_date"),
        Index("idx_margin_balance_latest", "target_date", "is_latest"),
    )
