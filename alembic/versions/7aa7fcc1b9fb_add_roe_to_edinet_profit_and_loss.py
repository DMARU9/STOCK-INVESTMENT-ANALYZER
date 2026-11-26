"""add roe to edinet_profit_and_loss

Story 3.1: ROE を SQL 条件で絞り込むための保存列を追加する。
既存列は変更しない（API 契約非破壊）。SQLite でも動くよう batch_alter_table を使う。

Revision ID: 7aa7fcc1b9fb
Revises: b05c0de5acc0
Create Date: 2026-11-26 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7aa7fcc1b9fb"
down_revision: Union[str, Sequence[str], None] = "b05c0de5acc0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the nullable ``roe`` column to edinet_profit_and_loss."""
    with op.batch_alter_table("edinet_profit_and_loss", schema=None) as batch_op:
        batch_op.add_column(sa.Column("roe", sa.Numeric(20, 6), nullable=True))


def downgrade() -> None:
    """Remove the ``roe`` column."""
    with op.batch_alter_table("edinet_profit_and_loss", schema=None) as batch_op:
        batch_op.drop_column("roe")
