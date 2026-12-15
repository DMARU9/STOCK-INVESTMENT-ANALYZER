"""add_stock_master_history_table

銘柄マスタ履歴（stock_master_history）テーブルを追加します
（追加型のみ。SQLite 3.34 互換。既存テーブル・既存データには影響しません）。

JPX 銘柄マスタの取得スナップショットごとに、銘柄の属性（市場区分・業種・規模・
銘柄名・有効フラグ）を有効期間 [valid_from, valid_to) 付きで追記専用に蓄積します。
上場廃止銘柄も `is_active=0` の期間として保持し、過去時点のユニバースを再現できる
ようにします（生存者バイアス対策）。現行マスタ `stock_master` は従来どおり保持します。

有効期間は SCD Type 2 形式です。`valid_to` が NULL の間が現在有効な期間です。
`stock_code` には FK を付けません（現行マスタは再構築で再生成されるため）。

Revision ID: f1a2b3c4d5e6
Revises: e8f1c2d3a4b5
Create Date: 2026-12-15 19:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "e8f1c2d3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """stock_master_history テーブルを作成する（追加型のみ）."""
    op.create_table(
        "stock_master_history",
        sa.Column("stock_code", sa.String(length=10), nullable=False),
        sa.Column("stock_name", sa.String(length=100), nullable=False),
        sa.Column("market_category_id", sa.Integer(), nullable=True),
        sa.Column("sector_33_id", sa.Integer(), nullable=True),
        sa.Column("sector_17_id", sa.Integer(), nullable=True),
        sa.Column("scale_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Integer(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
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
        sa.ForeignKeyConstraint(["market_category_id"], ["market_category_master.id"]),
        sa.ForeignKeyConstraint(["sector_33_id"], ["sector_33_master.id"]),
        sa.ForeignKeyConstraint(["sector_17_id"], ["sector_17_master.id"]),
        sa.ForeignKeyConstraint(["scale_id"], ["scale_master.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("stock_master_history", schema=None) as batch_op:
        batch_op.create_index("idx_stock_master_history_stock_code", ["stock_code"])
        batch_op.create_index("idx_stock_master_history_valid_period", ["valid_from", "valid_to"])
        batch_op.create_index("idx_stock_master_history_asof", ["stock_code", "valid_from"])


def downgrade() -> None:
    """stock_master_history テーブルを削除する."""
    op.drop_table("stock_master_history")
