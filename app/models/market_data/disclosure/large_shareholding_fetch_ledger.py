"""大量保有遡及取得の台帳モデル（large_shareholding_fetch_ledger）.

遡及取得バッチ（scripts/batch/batch_fetch_large_shareholdings）が
「どの提出日まで処理したか」を日付単位で記録する台帳です。
中断後に同じ日付範囲で再実行すると、処理済みの日付はスキップされ、
ZIP の再ダウンロードが発生しません。

日付は upsert（1日1行）します。再実行で成功した日付は status が
success に更新され、失敗件数等もその実行の値で上書きされます。
このほか edinet_document（取得済み書類の台帳）に保存済みの書類は
日単位の判定に関わらず書類単位でもスキップされます。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# 日付単位の処理状態
LEDGER_STATUS_SUCCESS = "success"
LEDGER_STATUS_FAILED = "failed"
LEDGER_STATUS_STOPPED = "stopped"
ALL_LEDGER_STATUSES = (
    LEDGER_STATUS_SUCCESS,
    LEDGER_STATUS_FAILED,
    LEDGER_STATUS_STOPPED,
)


class LargeShareholdingFetchLedger(SerialPKMixin, TimestampMixin, Base):
    """大量保有遡及取得の日付台帳（large_shareholding_fetch_ledger）.

    テーブル名: large_shareholding_fetch_ledger
    一意制約: target_date（1日1行。再実行時は upsert します）。
    """

    __tablename__ = "large_shareholding_fetch_ledger"

    # 処理対象日（提出日）
    target_date: Mapped[date] = mapped_column(Date, nullable=False)

    # 処理状態（success / failed / stopped）。success のみ再実行時にスキップします。
    status: Mapped[str] = mapped_column(String(20), nullable=False)

    # 対象書類数（350/360 かつ取下げでないもの）
    documents_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 処理を試みた書類数
    documents_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 挿入したレコード数
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 重複でスキップしたレコード数
    records_skipped_duplicate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 失敗した書類数（後から数えられる形で保持します）
    documents_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 失敗理由の要約（失敗時のみ）
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # この台帳行を最後に更新した実行の完了時刻（UTC）
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("target_date", name="uq_large_shareholding_fetch_ledger_target_date"),
        Index("idx_large_shareholding_fetch_ledger_status", "status"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの簡易文字列表現を返します."""
        return (
            f"<LargeShareholdingFetchLedger id={self.id!r} "
            f"target_date={self.target_date!r} status={self.status!r}>"
        )
