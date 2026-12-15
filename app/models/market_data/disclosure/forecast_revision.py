"""業績予想修正モデル（forecast_revision）.

TDnet 業績予想修正開示（``tse-rvfc-*`` Inline XBRL ZIP）の修正前後を、
開示時点（disclosed_at）付きで追記専用に蓄積するテーブルです。
訂正開示は旧レコードを上書きせず、新レコードとして追加します。

修正前（PreviousMember）／修正後（CurrentMember）の予想値を保持し、
配当予想の修正があればその前後、修正理由（ReasonForForecastCorrection /
ReasonForDividendForecastCorrection のテキスト）も保持します。
理由の区分（上方/下方等）は本文から断定せず、数値変化から判定できる
形（前後値）で残します。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# 抽出バージョン。概念マッピングや scale/sign 処理を変更したら上げます。
FORECAST_REVISION_EXTRACT_VERSION = "1"


class ForecastRevision(SerialPKMixin, TimestampMixin, Base):
    """業績予想修正（forecast_revision）.

    テーブル名: forecast_revision
    追記専用です。一意制約は付けません（訂正は新レコードとして追加します）。
    重複排除はリポジトリ側で (disclosure_event_id, extract_version) により行います。
    """

    __tablename__ = "forecast_revision"

    # 親の開示イベント（disclosure_event.id）。必須です。
    disclosure_event_id: Mapped[int] = mapped_column(
        ForeignKey("disclosure_event.id"), nullable=False
    )

    # 証券コード（検算用に保持し、FK 先の sec_code と同一です）
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 開示日時（必須。時点整合の基準。disclosure_event.disclosed_at と同一です）
    disclosed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 対象期の終了日（FiscalYearEnd concept）
    fiscal_year_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # 連結（True）／単体（False）。XBRL の ConsolidatedNonconsolidatedAxis。
    consolidated: Mapped[bool] = mapped_column(Boolean, nullable=False)

    # 会計基準（J-GAAP / IFRS / US-GAAP）。IFRS 専用概念の有無で判定します。
    accounting_standard: Mapped[str] = mapped_column(String(20), nullable=False)

    # --- 修正前予想（PreviousMember、円） ---
    previous_net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    previous_operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    previous_ordinary_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    previous_net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    previous_earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_dividend_annual: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_dividend_year_end: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 修正後予想（CurrentMember、円） ---
    revised_net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    revised_operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    revised_ordinary_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    revised_net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    revised_earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    revised_dividend_annual: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    revised_dividend_year_end: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 前期実績（参考。CurrentMember × ResultMember。取れなければ欠損） ---
    prior_result_net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    prior_result_operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    prior_result_ordinary_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    prior_result_net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    prior_result_earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # レンジ予想の有無（LowerMember / UpperMember の非 nil fact があれば True。
    # 範囲値そのものは保持しません）。
    has_forecast_range: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # 修正理由テキスト（ReasonForForecastCorrection）。全文を保持します。
    revision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 配当予想の修正理由テキスト（ReasonForDividendForecastCorrection）。
    # 配当修正が無い開示では None です。
    dividend_revision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 抽出元参照（取得した XBRL ZIP の URL と ZIP 内文書名）
    source_xbrl_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    source_document: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # 抽出バージョン（概念マッピングの版）
    extract_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        Index("idx_forecast_revision_sec_code", "sec_code"),
        Index("idx_forecast_revision_disclosed_at", "disclosed_at"),
        Index("idx_forecast_revision_event_id", "disclosure_event_id"),
        Index("idx_forecast_revision_asof", "sec_code", "disclosed_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの文字列表現を返します."""
        return (
            f"<ForecastRevision id={self.id!r} sec_code={self.sec_code!r} "
            f"disclosed_at={self.disclosed_at!r} fiscal_year_end={self.fiscal_year_end!r} "
            f"consolidated={self.consolidated!r} standard={self.accounting_standard!r}>"
        )
