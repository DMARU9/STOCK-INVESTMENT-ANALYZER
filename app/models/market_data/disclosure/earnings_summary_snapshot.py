"""決算短信サマリー・スナップショットモデル（earnings_summary_snapshot）.

JPX 恒久アーカイブの決算短信サマリー XBRL から抽出した数値を、
開示時点（disclosed_at）付きで追記専用に蓄積するテーブルです。
訂正開示が来ても旧レコードは上書きせず、新レコードを追加します。

金額系の実績・財政・予想（売上等）は XBRL の表示単位（百万円等）を
-scale 変換して「円」に正規化し、EPS・BPS・1株配当は円単位で保持します。
自己資本比率（CapitalAdequacyRatio、scale=-2）は分数で保持します
（例: 42.0% -> 0.42。既存 EDINET の equity_ratio と同じ規約です）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# quarter の取り得る値（設計 4-2）。
QUARTER_1Q = "1Q"
QUARTER_2Q = "2Q"
QUARTER_3Q = "3Q"
QUARTER_FY = "FY"

ALL_QUARTERS = (QUARTER_1Q, QUARTER_2Q, QUARTER_3Q, QUARTER_FY)

# accounting_standard の取り得る値。XBRL から直接は読めず、
# 使用概念（IFRS 専用概念の有無）で判定します（抽出器参照）。
STANDARD_J_GAAP = "J-GAAP"
STANDARD_IFRS = "IFRS"
STANDARD_US_GAAP = "US-GAAP"

ALL_ACCOUNTING_STANDARDS = (STANDARD_J_GAAP, STANDARD_IFRS, STANDARD_US_GAAP)

# 抽出バージョン。概念マッピングや scale/sign 処理を変更したら上げます。
EXTRACT_VERSION = "1"


class EarningsSummarySnapshot(SerialPKMixin, TimestampMixin, Base):
    """決算短信サマリー時点整合スナップショット（earnings_summary_snapshot）.

    テーブル名: earnings_summary_snapshot
    追記専用です。一意制約は付けません（訂正は新レコードとして追加します）。
    重複排除はリポジトリ側で (disclosure_event_id, extract_version) により行います。
    """

    __tablename__ = "earnings_summary_snapshot"

    # 親の開示イベント（disclosure_event.id）。必須です。
    disclosure_event_id: Mapped[int] = mapped_column(
        ForeignKey("disclosure_event.id"), nullable=False
    )

    # 証券コード（4桁。検算用に保持し、FK 先の sec_code と同一です）
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 開示日時（必須。時点整合の基準。disclosure_event.disclosed_at と同一です）
    disclosed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 決算期の終了日（FiscalYearEnd concept）
    fiscal_year_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # 対象四半期／本決算（1Q / 2Q / 3Q / FY）
    quarter: Mapped[str] = mapped_column(String(10), nullable=False)

    # 連結（True）／単体（False）
    consolidated: Mapped[bool] = mapped_column(Boolean, nullable=False)

    # 会計基準（J-GAAP / IFRS / US-GAAP）
    accounting_standard: Mapped[str] = mapped_column(String(20), nullable=False)

    # --- 実績（累計期間、円） ---
    net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    ordinary_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 財政状態（時点、円。比率は % 表示のまま） ---
    total_assets: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    owners_equity: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    capital_adequacy_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    net_assets_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cash_and_equivalents: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    # --- 予想（次期通期、円） ---
    forecast_net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 予想（2Q累計、円。2Qの短信でのみ存在します） ---
    forecast_2q_net_sales: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_2q_operating_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_2q_net_income: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    forecast_2q_earnings_per_share: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 予想（1株配当、円） ---
    forecast_dividend_interim: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    forecast_dividend_year_end: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- 株式数（株） ---
    issued_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    treasury_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    # 抽出元参照（取得した XBRL ZIP の URL と ZIP 内サマリー文書名）
    source_xbrl_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    source_document: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # 抽出バージョン（概念マッピングの版）
    extract_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        Index("idx_earnings_summary_sec_code", "sec_code"),
        Index("idx_earnings_summary_disclosed_at", "disclosed_at"),
        Index("idx_earnings_summary_event_id", "disclosure_event_id"),
        Index(
            "idx_earnings_summary_asof",
            "sec_code",
            "consolidated",
            "quarter",
            "disclosed_at",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの簡易文字列表現を返します."""
        return (
            f"<EarningsSummarySnapshot id={self.id!r} sec_code={self.sec_code!r} "
            f"disclosed_at={self.disclosed_at!r} quarter={self.quarter!r} "
            f"consolidated={self.consolidated!r} standard={self.accounting_standard!r}>"
        )
