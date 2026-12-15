"""add_large_shareholding_event_table

EDINET 大量保有報告書・変更報告書（書類種別コード 350）と訂正版（360）の
提出者ごとの報告を、提出日時（submitted_at）付きで追記専用に蓄積する
テーブルを追加します（追加型のみ。SQLite 3.34 互換。既存テーブル・
既存データには影響しません）。

訂正版は上書きせず新レコードとして追加します（追記専用）。
一意制約は付けず、重複排除は (doc_id, filer_name, extract_version) で
リポジトリ側に行います（forecast_revision と同じ方式）。

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-12-15 20:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """large_shareholding_event テーブルを作成する（追加型のみ）."""
    op.create_table(
        "large_shareholding_event",
        sa.Column("doc_id", sa.String(length=50), nullable=False),
        sa.Column("doc_type_code", sa.String(length=10), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("obligation_date", sa.Date(), nullable=True),
        sa.Column("filer_name", sa.String(length=500), nullable=False),
        sa.Column("filer_edinet_code", sa.String(length=20), nullable=True),
        sa.Column("is_corporation", sa.Boolean(), nullable=True),
        sa.Column("holding_ratio", sa.Float(), nullable=True),
        sa.Column("previous_holding_ratio", sa.Float(), nullable=True),
        sa.Column("holding_shares", sa.BigInteger(), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("change_reason", sa.Text(), nullable=True),
        sa.Column("report_kind", sa.String(length=20), nullable=False),
        sa.Column("is_new", sa.Boolean(), nullable=False),
        sa.Column("parent_doc_id", sa.String(length=50), nullable=True),
        sa.Column("doc_description", sa.String(length=500), nullable=True),
        sa.Column("source_document_url", sa.String(length=1000), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("large_shareholding_event", schema=None) as batch_op:
        batch_op.create_index("idx_large_shareholding_doc_id", ["doc_id"])
        batch_op.create_index("idx_large_shareholding_sec_code", ["sec_code"])
        batch_op.create_index("idx_large_shareholding_submitted_at", ["submitted_at"])
        batch_op.create_index("idx_large_shareholding_filer_name", ["filer_name"])
        batch_op.create_index(
            "idx_large_shareholding_asof", ["sec_code", "submitted_at"]
        )


def downgrade() -> None:
    """large_shareholding_event テーブルを削除する."""
    op.drop_table("large_shareholding_event")
