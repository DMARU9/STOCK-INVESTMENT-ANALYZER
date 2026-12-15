"""add_disclosure_event_table

やのしん TDnet WEB-API の適時開示イベント一覧を追記専用で蓄積する
disclosure_event テーブルを追加します（追加型のみ。SQLite 3.34 互換）。

一意制約 (source, source_id) で再取得時の重複排除を行い、
既存行は UPDATE / DELETE しません。

Revision ID: 4727794a868d
Revises: b80f4c3567f7
Create Date: 2026-12-15 15:43:42.793056

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4727794a868d"
down_revision: Union[str, Sequence[str], None] = "b80f4c3567f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """disclosure_event テーブルを作成する（追加型のみ）."""
    op.create_table(
        "disclosure_event",
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("disclosed_at", sa.DateTime(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("source_id", sa.String(length=50), nullable=False),
        sa.Column("document_url", sa.String(length=1000), nullable=True),
        sa.Column("xbrl_url", sa.String(length=1000), nullable=True),
        sa.Column("market", sa.String(length=50), nullable=True),
        sa.Column("company_name", sa.String(length=200), nullable=True),
        sa.Column("raw_json", sa.Text(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "source_id", name="uq_disclosure_event_source_id"),
    )
    with op.batch_alter_table("disclosure_event", schema=None) as batch_op:
        batch_op.create_index("idx_disclosure_event_sec_code", ["sec_code"])
        batch_op.create_index("idx_disclosure_event_disclosed_at", ["disclosed_at"])
        batch_op.create_index("idx_disclosure_event_category", ["category"])
        batch_op.create_index("idx_disclosure_event_source_id", ["source", "source_id"])


def downgrade() -> None:
    """disclosure_event テーブルを削除する."""
    op.drop_table("disclosure_event")
