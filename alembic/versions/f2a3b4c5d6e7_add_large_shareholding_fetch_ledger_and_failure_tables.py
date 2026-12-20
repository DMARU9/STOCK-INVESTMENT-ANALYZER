"""add_large_shareholding_fetch_ledger_and_failure_tables

大量保有の遡及取得バッチを長期実行に対応させるための台帳テーブルを追加します
（追加型のみ。既存テーブル・既存データには影響しません）。

- large_shareholding_fetch_ledger: 処理済みの提出日を日付単位で記録し、
  再実行時にスキップできるようにします（target_date は一意）。
- large_shareholding_fetch_failure: 書類単位の取得・抽出失敗を追記専用で
  記録し、失敗件数を後から数えられるようにします。

Revision ID: f2a3b4c5d6e7
Revises: e5f6a7b8c9d0
Create Date: 2026-12-20 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """台帳・失敗記録テーブルを作成する（追加型のみ）."""
    op.create_table(
        "large_shareholding_fetch_ledger",
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("documents_total", sa.Integer(), nullable=False),
        sa.Column("documents_processed", sa.Integer(), nullable=False),
        sa.Column("records_inserted", sa.Integer(), nullable=False),
        sa.Column("records_skipped_duplicate", sa.Integer(), nullable=False),
        sa.Column("documents_failed", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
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
        sa.UniqueConstraint("target_date", name="uq_large_shareholding_fetch_ledger_target_date"),
    )
    with op.batch_alter_table("large_shareholding_fetch_ledger", schema=None) as batch_op:
        batch_op.create_index("idx_large_shareholding_fetch_ledger_status", ["status"])

    op.create_table(
        "large_shareholding_fetch_failure",
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("doc_id", sa.String(length=50), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=True),
        sa.Column("error_type", sa.String(length=50), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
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
    with op.batch_alter_table("large_shareholding_fetch_failure", schema=None) as batch_op:
        batch_op.create_index("idx_large_shareholding_fetch_failure_doc", ["doc_id"])
        batch_op.create_index("idx_large_shareholding_fetch_failure_date", ["target_date"])
        batch_op.create_index("idx_large_shareholding_fetch_failure_error_type", ["error_type"])
        batch_op.create_index("idx_large_shareholding_fetch_failure_attempted_at", ["attempted_at"])


def downgrade() -> None:
    """追加したテーブルを削除する（既存テーブルには触れない）."""
    op.drop_table("large_shareholding_fetch_failure")
    op.drop_table("large_shareholding_fetch_ledger")
