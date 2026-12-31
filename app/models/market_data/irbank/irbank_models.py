"""IRBANK REST API 由来データのモデル定義.

既存テーブルには混ぜず、IRBANK 由来であることをテーブル名・source で明示する。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

IRBANK_SOURCE = "irbank"


class JsfMarginDaily(SerialPKMixin, TimestampMixin, Base):
    """日証金 貸借取引残高（日次）."""

    __tablename__ = "jsf_margin_daily"

    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    # 残高・新規・返済等は API の項目差異に備えて nullable。金額/株数は大きくなりうる。
    loan_new: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    loan_return: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    loan_balance: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    stock_new: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    stock_return: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    stock_balance: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    net_balance: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    loan_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default=IRBANK_SOURCE, server_default=text("'irbank'"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("stock_code", "target_date", name="uq_jsf_margin_daily_code_date"),
        Index("idx_jsf_margin_daily_code_date", "stock_code", "target_date"),
        Index("idx_jsf_margin_daily_date", "target_date"),
    )


class JsfReverseFee(SerialPKMixin, TimestampMixin, Base):
    """日証金 逆日歩（日次）."""

    __tablename__ = "jsf_reverse_fee"

    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    reverse_fee: Mapped[Optional[float]] = mapped_column(Numeric(18, 4), nullable=True)
    days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_fee: Mapped[Optional[float]] = mapped_column(Numeric(18, 4), nullable=True)
    # 市場区分等が返る場合に備える（他市場分は別カラムで保持）。NULLだとSQLiteのUNIQUEが効かないため空文字で保持。
    market: Mapped[str] = mapped_column(String(50), nullable=False, default="", server_default=text("''"))
    source: Mapped[str] = mapped_column(String(20), nullable=False, default=IRBANK_SOURCE, server_default=text("'irbank'"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("stock_code", "target_date", "market", name="uq_jsf_reverse_fee_code_date_market"),
        Index("idx_jsf_reverse_fee_code_date", "stock_code", "target_date"),
        Index("idx_jsf_reverse_fee_date", "target_date"),
    )


class WeeklyMarginBalance(SerialPKMixin, TimestampMixin, Base):
    """週次信用残高（IRBANK由来）。JPX日次 margin_balance とは別テーブル."""

    __tablename__ = "weekly_margin_balance"

    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)
    published_date: Mapped[date] = mapped_column(Date, nullable=False)
    # 買残・売残（公表値/調整後値、制度/一般/合計）
    margin_buy: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_buy_institutional: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell_institutional: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_buy_general: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell_general: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_buy_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_buy_institutional_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell_institutional_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_buy_general_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    margin_sell_general_adjusted: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default=IRBANK_SOURCE, server_default=text("'irbank'"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("stock_code", "published_date", name="uq_weekly_margin_balance_code_date"),
        Index("idx_weekly_margin_balance_code_date", "stock_code", "published_date"),
        Index("idx_weekly_margin_balance_date", "published_date"),
    )


class DividendHistory(SerialPKMixin, TimestampMixin, Base):
    """配当実績（IRBANK由来）."""

    __tablename__ = "dividend_history"

    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)
    edinet_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    fiscal_period: Mapped[str] = mapped_column(String(30), nullable=False)  # 決算期（例: 2024/03）
    fiscal_year_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    annual_dividend: Mapped[Optional[float]] = mapped_column(Numeric(18, 4), nullable=True)
    adjusted_dividend: Mapped[Optional[float]] = mapped_column(Numeric(18, 4), nullable=True)
    payout_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    doe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    consecutive_increase_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_doc_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default=IRBANK_SOURCE, server_default=text("'irbank'"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("stock_code", "fiscal_period", name="uq_dividend_history_code_period"),
        Index("idx_dividend_history_code_period", "stock_code", "fiscal_period"),
        Index("idx_dividend_history_edinet_code", "edinet_code"),
    )


class IrbankFetchLedger(SerialPKMixin, TimestampMixin, Base):
    """IRBANK 取り込みローテーション台帳（銘柄×データ種別）."""

    __tablename__ = "irbank_fetch_ledger"

    data_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    stock_code: Mapped[str] = mapped_column(String(10), nullable=False)
    # 配当は edinet_code 必須のため保持（他種別は NULL 可）
    edinet_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    last_fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default=text("'pending'"))
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 取得した件数（観測用）
    last_record_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("data_kind", "stock_code", name="uq_irbank_fetch_ledger_kind_code"),
        Index("idx_irbank_fetch_ledger_kind_status_fetched", "data_kind", "last_status", "last_fetched_at"),
        Index("idx_irbank_fetch_ledger_kind_fetched", "data_kind", "last_fetched_at"),
    )
