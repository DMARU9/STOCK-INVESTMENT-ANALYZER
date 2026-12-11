"""drop intraday, weekly and monthly stock price tables

1分足・5分足・15分足・30分足・週足・月足テーブルを廃止します。
保持するのは日足 (stocks_1d) と時間足 (stocks_1h) のみです。

Revision ID: c7e2a1f4d8b3
Revises: b05c0de5acc0
Create Date: 2026-12-11 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7e2a1f4d8b3"
down_revision: Union[str, Sequence[str], None] = "b05c0de5acc0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DROPPED_TABLES: Sequence[str] = (
    "stocks_1m",
    "stocks_5m",
    "stocks_15m",
    "stocks_30m",
    "stocks_1wk",
    "stocks_1mo",
)


def _create_stock_price_table(table: str) -> None:
    """廃止した株価テーブルを空で再作成する（downgrade 用）."""
    op.create_table(
        table,
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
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
        sa.Column("open", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("high", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("low", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("close", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("adj_close", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["symbol"], ["stock_master.stock_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "timestamp", name=f"uix_{table}_symbol_timestamp"),
    )
    with op.batch_alter_table(table, schema=None) as batch_op:
        batch_op.create_index(f"idx_{table}_timestamp", ["timestamp"], unique=False)


def upgrade() -> None:
    """Upgrade schema: 分足・週足・月足テーブルを削除する."""
    for table in DROPPED_TABLES:
        op.drop_table(table)


def downgrade() -> None:
    """Downgrade schema: 削除したテーブルを空で再作成する（データは復元しない）."""
    for table in DROPPED_TABLES:
        _create_stock_price_table(table)
