"""TDnet 開示イベントモデル（disclosure_event）.

やのしん TDnet WEB-API などから取得した適時開示イベント一覧を
追記専用で蓄積するテーブルです。再取得時は一意制約 (source, source_id)
で重複排除され、既存行は UPDATE / DELETE されません。

分類ルール（表題パターンから付与する category）はコード側に置き、
生の表題（title）を必ず保持します。これにより分類ルールを変更した
場合でも、過去レコードを表題から再分類できます。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# 取得元識別子（source 列の既定値）。やのしん TDnet WEB-API。
SOURCE_YANOSHIN = "yanoshin"

# category の取り得る値（設計上の分類カテゴリ一覧）。
CATEGORY_EARNINGS = "earnings"
CATEGORY_FORECAST_REVISION = "forecast_revision"
CATEGORY_DIVIDEND_REVISION = "dividend_revision"
CATEGORY_BUYBACK_DECISION = "buyback_decision"
CATEGORY_BUYBACK_STATUS = "buyback_status"
CATEGORY_DELISTING = "delisting"
CATEGORY_OTHER = "other"

ALL_CATEGORIES = (
    CATEGORY_EARNINGS,
    CATEGORY_FORECAST_REVISION,
    CATEGORY_DIVIDEND_REVISION,
    CATEGORY_BUYBACK_DECISION,
    CATEGORY_BUYBACK_STATUS,
    CATEGORY_DELISTING,
    CATEGORY_OTHER,
)


class DisclosureEvent(SerialPKMixin, TimestampMixin, Base):
    """TDnet 開示イベント（disclosure_event）を表すモデル.

    テーブル名: disclosure_event
    一意制約: (source, source_id) — 再取得時の重複排除に使用します。
    """

    __tablename__ = "disclosure_event"

    # 証券コード（やのしん API の company_code。4桁コードに変換済み）
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 開示日時（日時分まで有効。やのしん API の pubdate）
    disclosed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 生の表題（必須保持。再分類のため変更・切り捨てをしない）
    title: Mapped[str] = mapped_column(String(500), nullable=False)

    # 表題パターンで分類したカテゴリ（コード側ルールで付与）
    category: Mapped[str] = mapped_column(String(30), nullable=False, default=CATEGORY_OTHER)

    # 取得元識別子（例: yanoshin）
    source: Mapped[str] = mapped_column(String(30), nullable=False, default=SOURCE_YANOSHIN)

    # 取得元での開示一意ID（例: やのしん API の id）
    source_id: Mapped[str] = mapped_column(String(50), nullable=False)

    # 開示文書 URL
    document_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # XBRL URL（取得元に存在する場合のみ）
    xbrl_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # 市場区分（やのしん API の markets_string。例: 東 / 東名）
    market: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # 会社名（やのしん API の company_name。分類・検索補助用に保持）
    company_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    # 取得元の生レコード JSON（将来の再分類・再投入用。nullable）
    raw_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("source", "source_id", name="uq_disclosure_event_source_id"),
        Index("idx_disclosure_event_sec_code", "sec_code"),
        Index("idx_disclosure_event_disclosed_at", "disclosed_at"),
        Index("idx_disclosure_event_category", "category"),
        Index("idx_disclosure_event_source_id", "source", "source_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの簡易文字列表現を返します."""
        return (
            f"<DisclosureEvent id={self.id!r} source={self.source!r} "
            f"source_id={self.source_id!r} sec_code={self.sec_code!r} "
            f"disclosed_at={self.disclosed_at!r} category={self.category!r}>"
        )
