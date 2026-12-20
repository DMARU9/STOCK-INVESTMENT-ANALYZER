"""大量保有取得の書類単位失敗記録モデル（large_shareholding_fetch_failure）.

大量保有遡及取得バッチで ZIP 取得・抽出に失敗した書類を、
失敗理由と試行日時つきで追記専用に蓄積するテーブルです。

- 失敗件数は doc_id / error_type / target_date で後から数えられます。
- 一意制約は付けません（同一書類の再試行失敗も試行のたびに新しい行として残します）。
- 既存行の UPDATE / DELETE はしません（追記専用）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin


class LargeShareholdingFetchFailure(SerialPKMixin, TimestampMixin, Base):
    """大量保有取得の書類単位失敗記録（large_shareholding_fetch_failure）.

    テーブル名: large_shareholding_fetch_failure
    追記専用です。最新の失敗は (doc_id, target_date) ごとの attempted_at 最大行です。
    """

    __tablename__ = "large_shareholding_fetch_failure"

    # 対象日（提出日）
    target_date: Mapped[date] = mapped_column(Date, nullable=False)

    # 失敗した書類 ID（docID）
    doc_id: Mapped[str] = mapped_column(String(50), nullable=False)

    # 証券コード（一覧から取れる場合のみ）
    sec_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    # 失敗の種別（error_type。例: RateLimitError / ClientResponseError / ExtractionError）
    error_type: Mapped[str] = mapped_column(String(50), nullable=False)

    # 失敗理由（例外メッセージ・抽出エラー文言）
    error_message: Mapped[str] = mapped_column(Text, nullable=False)

    # 試行日時（失敗を記録した時刻。UTC）
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("idx_large_shareholding_fetch_failure_doc", "doc_id"),
        Index("idx_large_shareholding_fetch_failure_date", "target_date"),
        Index("idx_large_shareholding_fetch_failure_error_type", "error_type"),
        Index("idx_large_shareholding_fetch_failure_attempted_at", "attempted_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの簡易文字列表現を返します."""
        return (
            f"<LargeShareholdingFetchFailure id={self.id!r} "
            f"doc_id={self.doc_id!r} error_type={self.error_type!r}>"
        )
