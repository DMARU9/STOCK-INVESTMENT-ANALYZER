"""開示抽出の失敗記録モデル（disclosure_extraction_failure）.

決算短信・業績予想修正・自己株式取得の抽出に失敗した開示イベントを、
失敗理由と試行日時つきで追記専用に蓄積するテーブルです。

- pending 判定（未処理抽出）は本テーブルに記録された
  (disclosure_event_id, extract_kind) を除外します。これにより、失敗分が
  古い順の先頭に詰まって新しい分へ進めない詰まりを解消します。
- 再試行したい場合は本テーブルの行を手動で削除（または extract_version を
  変えて再実行）します。既存行の UPDATE はしません（追記専用）。
- 失敗件数は extract_kind / disclosure_event_id で数えられます。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# 抽出の種類（どのバッチ・抽出器で失敗したか）。
EXTRACT_KIND_EARNINGS_SUMMARY = "earnings_summary"
EXTRACT_KIND_FORECAST_REVISION = "forecast_revision"
EXTRACT_KIND_BUYBACK = "buyback"

ALL_EXTRACT_KINDS = (
    EXTRACT_KIND_EARNINGS_SUMMARY,
    EXTRACT_KIND_FORECAST_REVISION,
    EXTRACT_KIND_BUYBACK,
)


class DisclosureExtractionFailure(SerialPKMixin, TimestampMixin, Base):
    """開示抽出の失敗記録（disclosure_extraction_failure）.

    テーブル名: disclosure_extraction_failure
    追記専用です。一意制約は付けません（同一イベントの再試行失敗も
    試行のたびに新しい行として残します）。最新の失敗は
    (disclosure_event_id, extract_kind) ごとの disclosed_at 最大行です。
    """

    __tablename__ = "disclosure_extraction_failure"

    # 失敗した開示イベント（disclosure_event.id）。必須です。
    disclosure_event_id: Mapped[int] = mapped_column(
        ForeignKey("disclosure_event.id"), nullable=False
    )

    # 抽出の種類（earnings_summary / forecast_revision / buyback）
    extract_kind: Mapped[str] = mapped_column(String(30), nullable=False)

    # 失敗時の抽出バージョン（再試行可否の判断用）
    extract_version: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # 失敗理由（例外メッセージ・抽出エラー文言）
    error_message: Mapped[str] = mapped_column(Text, nullable=False)

    # 試行日時（失敗を記録した時刻。UTC）
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 開示日時（親イベントの disclosed_at のコピー。期間集計用）
    disclosed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("idx_disclosure_extraction_failure_event_kind", "disclosure_event_id", "extract_kind"),
        Index("idx_disclosure_extraction_failure_kind", "extract_kind"),
        Index("idx_disclosure_extraction_failure_attempted_at", "attempted_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの簡易文字列表現を返します."""
        return (
            f"<DisclosureExtractionFailure id={self.id!r} "
            f"disclosure_event_id={self.disclosure_event_id!r} "
            f"extract_kind={self.extract_kind!r}>"
        )
