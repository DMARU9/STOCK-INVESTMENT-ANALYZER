"""add_forecast_revision_buyback_tables

業績予想修正（forecast_revision）と自己株式取得開示（buyback_disclosure）の
中身を時点整合・追記専用で蓄積するテーブルを追加します
（追加型のみ。SQLite 3.34 互換。既存テーブル・既存データには影響しません）。

訂正開示は上書きせず新レコードとして追加します（追記専用）。
一意制約は付けず、重複排除は (disclosure_event_id, extract_version) で
リポジトリ側に行います（earnings_summary_snapshot と同じ方式）。

Revision ID: e8f1c2d3a4b5
Revises: d4e8f1a2b3c5
Create Date: 2026-12-15 18:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8f1c2d3a4b5"
down_revision: Union[str, Sequence[str], None] = "d4e8f1a2b3c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """forecast_revision と buyback_disclosure テーブルを作成する（追加型のみ）."""
    op.create_table(
        "forecast_revision",
        sa.Column("disclosure_event_id", sa.Integer(), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("disclosed_at", sa.DateTime(), nullable=False),
        sa.Column("fiscal_year_end", sa.Date(), nullable=True),
        sa.Column("consolidated", sa.Boolean(), nullable=False),
        sa.Column("accounting_standard", sa.String(length=20), nullable=False),
        sa.Column("previous_net_sales", sa.BigInteger(), nullable=True),
        sa.Column("previous_operating_income", sa.BigInteger(), nullable=True),
        sa.Column("previous_ordinary_income", sa.BigInteger(), nullable=True),
        sa.Column("previous_net_income", sa.BigInteger(), nullable=True),
        sa.Column("previous_earnings_per_share", sa.Float(), nullable=True),
        sa.Column("previous_dividend_annual", sa.Float(), nullable=True),
        sa.Column("previous_dividend_year_end", sa.Float(), nullable=True),
        sa.Column("revised_net_sales", sa.BigInteger(), nullable=True),
        sa.Column("revised_operating_income", sa.BigInteger(), nullable=True),
        sa.Column("revised_ordinary_income", sa.BigInteger(), nullable=True),
        sa.Column("revised_net_income", sa.BigInteger(), nullable=True),
        sa.Column("revised_earnings_per_share", sa.Float(), nullable=True),
        sa.Column("revised_dividend_annual", sa.Float(), nullable=True),
        sa.Column("revised_dividend_year_end", sa.Float(), nullable=True),
        sa.Column("prior_result_net_sales", sa.BigInteger(), nullable=True),
        sa.Column("prior_result_operating_income", sa.BigInteger(), nullable=True),
        sa.Column("prior_result_ordinary_income", sa.BigInteger(), nullable=True),
        sa.Column("prior_result_net_income", sa.BigInteger(), nullable=True),
        sa.Column("prior_result_earnings_per_share", sa.Float(), nullable=True),
        sa.Column("has_forecast_range", sa.Boolean(), nullable=False),
        sa.Column("revision_reason", sa.Text(), nullable=True),
        sa.Column("dividend_revision_reason", sa.Text(), nullable=True),
        sa.Column("source_xbrl_url", sa.String(length=1000), nullable=True),
        sa.Column("source_document", sa.String(length=500), nullable=True),
        sa.Column("extract_version", sa.String(length=20), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["disclosure_event_id"], ["disclosure_event.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("forecast_revision", schema=None) as batch_op:
        batch_op.create_index("idx_forecast_revision_sec_code", ["sec_code"])
        batch_op.create_index("idx_forecast_revision_disclosed_at", ["disclosed_at"])
        batch_op.create_index("idx_forecast_revision_event_id", ["disclosure_event_id"])
        batch_op.create_index(
            "idx_forecast_revision_asof",
            ["sec_code", "disclosed_at"],
        )

    op.create_table(
        "buyback_disclosure",
        sa.Column("disclosure_event_id", sa.Integer(), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("disclosed_at", sa.DateTime(), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("authorized_shares", sa.BigInteger(), nullable=True),
        sa.Column("authorized_amount_yen", sa.BigInteger(), nullable=True),
        sa.Column("authorized_period_start", sa.Date(), nullable=True),
        sa.Column("authorized_period_end", sa.Date(), nullable=True),
        sa.Column("authorized_ratio_pct", sa.Float(), nullable=True),
        sa.Column("period_shares", sa.BigInteger(), nullable=True),
        sa.Column("period_amount_yen", sa.BigInteger(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("cumulative_shares", sa.BigInteger(), nullable=True),
        sa.Column("cumulative_amount_yen", sa.BigInteger(), nullable=True),
        sa.Column("cumulative_asof", sa.Date(), nullable=True),
        sa.Column("progress_ratio", sa.Float(), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=False),
        sa.Column("cancellation_shares", sa.BigInteger(), nullable=True),
        sa.Column("issued_shares_after", sa.BigInteger(), nullable=True),
        sa.Column("cancellation_date", sa.Date(), nullable=True),
        sa.Column("acquisition_method", sa.String(length=500), nullable=True),
        sa.Column("source_document_url", sa.String(length=1000), nullable=True),
        sa.Column("source_section", sa.String(length=200), nullable=True),
        sa.Column("extract_version", sa.String(length=20), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["disclosure_event_id"], ["disclosure_event.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("buyback_disclosure", schema=None) as batch_op:
        batch_op.create_index("idx_buyback_disclosure_sec_code", ["sec_code"])
        batch_op.create_index("idx_buyback_disclosure_disclosed_at", ["disclosed_at"])
        batch_op.create_index("idx_buyback_disclosure_event_id", ["disclosure_event_id"])
        batch_op.create_index(
            "idx_buyback_disclosure_asof",
            ["sec_code", "disclosed_at"],
        )


def downgrade() -> None:
    """forecast_revision と buyback_disclosure テーブルを削除する."""
    op.drop_table("buyback_disclosure")
    op.drop_table("forecast_revision")
