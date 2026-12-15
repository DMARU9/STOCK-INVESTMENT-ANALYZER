"""add_earnings_summary_snapshot_table

決算短信サマリー XBRL の時点整合スナップショットを追記専用で蓄積する
earnings_summary_snapshot テーブルを追加します（追加型のみ。SQLite 3.34 互換）。

訂正開示は上書きせず新レコードとして追加します（追記専用）。
一意制約は付けず、重複排除は (disclosure_event_id, extract_version) で
リポジトリ側に行います。

Revision ID: d4e8f1a2b3c5
Revises: 4727794a868d
Create Date: 2026-12-15 17:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e8f1a2b3c5"
down_revision: Union[str, Sequence[str], None] = "4727794a868d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """earnings_summary_snapshot テーブルを作成する（追加型のみ）."""
    op.create_table(
        "earnings_summary_snapshot",
        sa.Column("disclosure_event_id", sa.Integer(), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("disclosed_at", sa.DateTime(), nullable=False),
        sa.Column("fiscal_year_end", sa.Date(), nullable=True),
        sa.Column("quarter", sa.String(length=10), nullable=False),
        sa.Column("consolidated", sa.Boolean(), nullable=False),
        sa.Column("accounting_standard", sa.String(length=20), nullable=False),
        sa.Column("net_sales", sa.BigInteger(), nullable=True),
        sa.Column("operating_income", sa.BigInteger(), nullable=True),
        sa.Column("ordinary_income", sa.BigInteger(), nullable=True),
        sa.Column("net_income", sa.BigInteger(), nullable=True),
        sa.Column("earnings_per_share", sa.Float(), nullable=True),
        sa.Column("total_assets", sa.BigInteger(), nullable=True),
        sa.Column("owners_equity", sa.BigInteger(), nullable=True),
        sa.Column("capital_adequacy_ratio", sa.Float(), nullable=True),
        sa.Column("net_assets_per_share", sa.Float(), nullable=True),
        sa.Column("cash_and_equivalents", sa.BigInteger(), nullable=True),
        sa.Column("forecast_net_sales", sa.BigInteger(), nullable=True),
        sa.Column("forecast_operating_income", sa.BigInteger(), nullable=True),
        sa.Column("forecast_net_income", sa.BigInteger(), nullable=True),
        sa.Column("forecast_earnings_per_share", sa.Float(), nullable=True),
        sa.Column("forecast_2q_net_sales", sa.BigInteger(), nullable=True),
        sa.Column("forecast_2q_operating_income", sa.BigInteger(), nullable=True),
        sa.Column("forecast_2q_net_income", sa.BigInteger(), nullable=True),
        sa.Column("forecast_2q_earnings_per_share", sa.Float(), nullable=True),
        sa.Column("forecast_dividend_interim", sa.Float(), nullable=True),
        sa.Column("forecast_dividend_year_end", sa.Float(), nullable=True),
        sa.Column("issued_shares", sa.BigInteger(), nullable=True),
        sa.Column("treasury_shares", sa.BigInteger(), nullable=True),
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
    with op.batch_alter_table("earnings_summary_snapshot", schema=None) as batch_op:
        batch_op.create_index("idx_earnings_summary_sec_code", ["sec_code"])
        batch_op.create_index("idx_earnings_summary_disclosed_at", ["disclosed_at"])
        batch_op.create_index("idx_earnings_summary_event_id", ["disclosure_event_id"])
        batch_op.create_index(
            "idx_earnings_summary_asof",
            ["sec_code", "consolidated", "quarter", "disclosed_at"],
        )


def downgrade() -> None:
    """earnings_summary_snapshot テーブルを削除する."""
    op.drop_table("earnings_summary_snapshot")
