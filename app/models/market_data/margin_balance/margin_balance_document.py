"""信用取引残高の取得書類（PDF）管理モデル.

同じ対象日の PDF を再取得・再公表したときに、どの版をいつ取得したかを
追跡するための管理テーブルです。生 PDF の保存先パスとハッシュを保持し、
同一内容の再取得を冪等に排除します。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin


class MarginBalanceDocument(SerialPKMixin, TimestampMixin, Base):
    """対象日ごとの取得済み PDF（版付き）.

    テーブル名: margin_balance_document

    一意制約 (target_date, revision) で同一版の重複登録を防ぎます。
    ``content_sha256`` が既知の内容と一致する場合は新規版を作りません。
    """

    __tablename__ = "margin_balance_document"

    # 残高の基準日
    target_date: Mapped[date] = mapped_column(Date, nullable=False)

    # 版（1=初回。内容が変わった再取得のたびに+1）
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )

    # 取得元 URL
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)

    # 生 PDF の保存先
    raw_path: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # 生 PDF の SHA256（内容比較・冪等判定用）
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    # PDF のバイトサイズ
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 公表日時（PDF から読み取った公表日時。読み取れない場合は取得日時）
    published_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 取得日時
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 解析済みかどうかとメモ（件数・欠損など）
    parsed: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("0")
    )
    parse_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("target_date", "revision", name="uix_margin_balance_document_date_rev"),
        Index("idx_margin_balance_document_date", "target_date"),
        Index("idx_margin_balance_document_sha", "content_sha256"),
    )
