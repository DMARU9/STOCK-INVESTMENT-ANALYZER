"""自己株式取得開示モデル（buyback_disclosure）.

TDnet 自己株式関連開示（取得枠決定・取得状況・取得終了・消却）の
中身を、開示時点（disclosed_at）付きで追記専用に蓄積するテーブルです。
訂正開示は旧レコードを上書きせず、新レコードとして追加します。

自己株式開示には XBRL が存在しないため（2026-12-15 実測: 直近500件中
url_xbrl なし）、抽出元は PDF 本文（pdftotext -layout のテキスト）です。
取得枠（上限株数・金額・期間）と取得状況（当該期間・累計）を保持し、
終了・消却が本文にあればその内容も保持します。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# 抽出バージョン。ラベル・単位処理を変更したら上げます。
BUYBACK_EXTRACT_VERSION = "1"

# disclosure_event.category の取り得る値（本テーブルが対象とする分類）。
# disclosure_event.category と同値で、検算用に保持します。
BUYBACK_CATEGORY_DECISION = "buyback_decision"
BUYBACK_CATEGORY_STATUS = "buyback_status"
BUYBACK_CATEGORY_OTHER = "other"

ALL_BUYBACK_CATEGORIES = (
    BUYBACK_CATEGORY_DECISION,
    BUYBACK_CATEGORY_STATUS,
    BUYBACK_CATEGORY_OTHER,
)

# 開示の種類（本文・表題から判定する区分）。
KIND_DECISION = "decision"  # 取得枠の決定（新規決議）
KIND_STATUS = "status"  # 取得状況（当該期間の実績）
KIND_COMPLETION = "completion"  # 取得終了（status を兼ねる場合あり）
KIND_CANCELLATION = "cancellation"  # 自己株式の消却
KIND_OTHER = "other"

ALL_BUYBACK_KINDS = (
    KIND_DECISION,
    KIND_STATUS,
    KIND_COMPLETION,
    KIND_CANCELLATION,
    KIND_OTHER,
)


class BuybackDisclosure(SerialPKMixin, TimestampMixin, Base):
    """自己株式取得開示（buyback_disclosure）.

    テーブル名: buyback_disclosure
    追記専用です。一意制約は付けません（訂正は新レコードとして追加します）。
    重複排除はリポジトリ側で (disclosure_event_id, extract_version) により行います。
    """

    __tablename__ = "buyback_disclosure"

    # 親の開示イベント（disclosure_event.id）。必須です。
    disclosure_event_id: Mapped[int] = mapped_column(
        ForeignKey("disclosure_event.id"), nullable=False
    )

    # 証券コード（検算用に保持し、FK 先の sec_code と同一です）
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 開示日時（必須。時点整合の基準。disclosure_event.disclosed_at と同一です）
    disclosed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 親イベントの分類（buyback_decision / buyback_status / other の検算用コピー）
    category: Mapped[str] = mapped_column(
        String(30), nullable=False, default=BUYBACK_CATEGORY_OTHER
    )

    # 開示の種類（decision / status / completion / cancellation / other）
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default=KIND_OTHER)

    # --- 取得枠（本文 (2)(3)(4) の上限。単位は円に正規化） ---
    authorized_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    authorized_amount_yen: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    authorized_period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    authorized_period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    # 発行済株式総数（自己株式を除く）に対する割合（%表示のまま。例: 4.1）
    authorized_ratio_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 当該期間の取得実績（本文の「取得状況」節） ---
    period_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    period_amount_yen: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # --- 累計取得実績（本文の「累計」節。取れれば進捗率も保持） ---
    cumulative_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    cumulative_amount_yen: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    cumulative_asof: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    # 累計株数 ÷ 枠株数（枠が取れる場合のみ算出。0〜1 の分数）
    progress_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 取得終了（本文に終了の明記があれば True） ---
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # --- 消却（消却開示の場合のみ。削除された累計ではなく当該消却数） ---
    cancellation_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    issued_shares_after: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    cancellation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # 取得方法（本文 (5) を保持。複数行は改行連結。取れなければ None）
    acquisition_method: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # 抽出元参照（PDF URL と抽出器が読んだ節の見出し）
    source_document_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    source_section: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    # 抽出バージョン（ラベル・単位処理の版）
    extract_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        Index("idx_buyback_disclosure_sec_code", "sec_code"),
        Index("idx_buyback_disclosure_disclosed_at", "disclosed_at"),
        Index("idx_buyback_disclosure_event_id", "disclosure_event_id"),
        Index("idx_buyback_disclosure_asof", "sec_code", "disclosed_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの文字列表現を返します."""
        return (
            f"<BuybackDisclosure id={self.id!r} sec_code={self.sec_code!r} "
            f"disclosed_at={self.disclosed_at!r} kind={self.kind!r} "
            f"category={self.category!r}>"
        )
