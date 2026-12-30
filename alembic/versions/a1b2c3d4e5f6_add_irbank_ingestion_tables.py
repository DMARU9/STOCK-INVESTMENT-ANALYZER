"""add_irbank_ingestion_tables

IRBANK 補完取り込み用の新規テーブルを追加します（追加型のみ）。

- jsf_margin_daily: 日証金貸借取引残高（日次）
- jsf_reverse_fee: 逆日歩（日次）
- weekly_margin_balance: 週次信用残高（IRBANK由来、JPX日次とは別）
- dividend_history: 配当実績
- irbank_fetch_ledger: 銘柄×データ種別のローテーション台帳

Revision ID: a1b2c3d4e5f6
Revises: f2a3b4c5d6e7
Create Date: 2026-12-30 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """IRBANK 用テーブルを作成する（既存テーブルは変更しない）."""
    op.create_table(
        "jsf_margin_daily",
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("loan_new", sa.BigInteger(), nullable=True),
        sa.Column("loan_return", sa.BigInteger(), nullable=True),
        sa.Column("loan_balance", sa.BigInteger(), nullable=True),
        sa.Column("stock_new", sa.BigInteger(), nullable=True),
        sa.Column("stock_return", sa.BigInteger(), nullable=True),
        sa.Column("stock_balance", sa.BigInteger(), nullable=True),
        sa.Column("net_balance", sa.BigInteger(), nullable=True),
        sa.Column("loan_ratio", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'irbank'")),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "target_date", name="uq_jsf_margin_daily_code_date"),
    )
    op.create_index("idx_jsf_margin_daily_code_date", "jsf_margin_daily", ["stock_code", "target_date"], unique=False)
    op.create_index("idx_jsf_margin_daily_date", "jsf_margin_daily", ["target_date"], unique=False)

    op.create_table(
        "jsf_reverse_fee",
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("reverse_fee", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("days", sa.Integer(), nullable=True),
        sa.Column("total_fee", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("market", sa.String(length=50), nullable=False, server_default=sa.text("''")),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'irbank'")),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "target_date", "market", name="uq_jsf_reverse_fee_code_date_market"),
    )
    op.create_index("idx_jsf_reverse_fee_code_date", "jsf_reverse_fee", ["stock_code", "target_date"], unique=False)
    op.create_index("idx_jsf_reverse_fee_date", "jsf_reverse_fee", ["target_date"], unique=False)

    op.create_table(
        "weekly_margin_balance",
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("published_date", sa.Date(), nullable=False),
        sa.Column("margin_buy", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell", sa.BigInteger(), nullable=True),
        sa.Column("margin_buy_institutional", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell_institutional", sa.BigInteger(), nullable=True),
        sa.Column("margin_buy_general", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell_general", sa.BigInteger(), nullable=True),
        sa.Column("margin_buy_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("margin_buy_institutional_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell_institutional_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("margin_buy_general_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("margin_sell_general_adjusted", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'irbank'")),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "published_date", name="uq_weekly_margin_balance_code_date"),
    )
    op.create_index("idx_weekly_margin_balance_code_date", "weekly_margin_balance", ["stock_code", "published_date"], unique=False)
    op.create_index("idx_weekly_margin_balance_date", "weekly_margin_balance", ["published_date"], unique=False)

    op.create_table(
        "dividend_history",
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("edinet_code", sa.String(length=20), nullable=True),
        sa.Column("fiscal_period", sa.String(length=30), nullable=False),
        sa.Column("fiscal_year_end", sa.Date(), nullable=True),
        sa.Column("annual_dividend", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("adjusted_dividend", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("payout_ratio", sa.Float(), nullable=True),
        sa.Column("doe", sa.Float(), nullable=True),
        sa.Column("consecutive_increase_years", sa.Integer(), nullable=True),
        sa.Column("source_doc_id", sa.String(length=100), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'irbank'")),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "fiscal_period", name="uq_dividend_history_code_period"),
    )
    op.create_index("idx_dividend_history_code_period", "dividend_history", ["stock_code", "fiscal_period"], unique=False)
    op.create_index("idx_dividend_history_edinet_code", "dividend_history", ["edinet_code"], unique=False)

    op.create_table(
        "irbank_fetch_ledger",
        sa.Column("data_kind", sa.String(length=40), nullable=False),
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("edinet_code", sa.String(length=20), nullable=True),
        sa.Column("last_fetched_at", sa.DateTime(), nullable=True),
        sa.Column("last_status", sa.String(length=20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_record_count", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("data_kind", "stock_code", name="uq_irbank_fetch_ledger_kind_code"),
    )
    op.create_index("idx_irbank_fetch_ledger_kind_status_fetched", "irbank_fetch_ledger", ["data_kind", "last_status", "last_fetched_at"], unique=False)
    op.create_index("idx_irbank_fetch_ledger_kind_fetched", "irbank_fetch_ledger", ["data_kind", "last_fetched_at"], unique=False)


def downgrade() -> None:
    """IRBANK 用テーブルを削除する."""
    op.drop_index("idx_irbank_fetch_ledger_kind_fetched", table_name="irbank_fetch_ledger")
    op.drop_index("idx_irbank_fetch_ledger_kind_status_fetched", table_name="irbank_fetch_ledger")
    op.drop_table("irbank_fetch_ledger")

    op.drop_index("idx_dividend_history_edinet_code", table_name="dividend_history")
    op.drop_index("idx_dividend_history_code_period", table_name="dividend_history")
    op.drop_table("dividend_history")

    op.drop_index("idx_weekly_margin_balance_date", table_name="weekly_margin_balance")
    op.drop_index("idx_weekly_margin_balance_code_date", table_name="weekly_margin_balance")
    op.drop_table("weekly_margin_balance")

    op.drop_index("idx_jsf_reverse_fee_date", table_name="jsf_reverse_fee")
    op.drop_index("idx_jsf_reverse_fee_code_date", table_name="jsf_reverse_fee")
    op.drop_table("jsf_reverse_fee")

    op.drop_index("idx_jsf_margin_daily_date", table_name="jsf_margin_daily")
    op.drop_index("idx_jsf_margin_daily_code_date", table_name="jsf_margin_daily")
    op.drop_table("jsf_margin_daily")
