"""PR13: EDINET抽出項目の追加（投資CF・純利益・発行済株式数）.

各テーブルへ nullable 列を1つずつ追加する（追加型のみ。SQLite 3.34 互換）:
- edinet_cash_flow_statement.investing_cf （投資活動によるキャッシュ・フロー）
- edinet_profit_and_loss.net_income （純利益。親会社帰属を優先する定義）
- edinet_balance_sheet.shares_outstanding （発行済株式数・期末）

Revision ID: b80f4c3567f7
Revises: c7e2a1f4d8b3
Create Date: 2026-12-14 23:39:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "b80f4c3567f7"
down_revision = "c7e2a1f4d8b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """追加型マイグレーション（nullable列追加）のみ."""
    op.add_column(
        "edinet_cash_flow_statement",
        sa.Column("investing_cf", sa.Numeric(precision=20, scale=0), nullable=True),
    )
    op.add_column(
        "edinet_profit_and_loss",
        sa.Column("net_income", sa.Numeric(precision=20, scale=0), nullable=True),
    )
    op.add_column(
        "edinet_balance_sheet",
        sa.Column("shares_outstanding", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    """列を削除する（SQLite 3.35+ の DROP COLUMN 前提。3.34 では recreate が必要)."""
    op.drop_column("edinet_balance_sheet", "shares_outstanding")
    op.drop_column("edinet_profit_and_loss", "net_income")
    op.drop_column("edinet_cash_flow_statement", "investing_cf")
