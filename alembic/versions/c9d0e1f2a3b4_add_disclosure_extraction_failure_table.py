"""add_disclosure_extraction_failure_table

開示抽出（決算短信・業績予想修正・自己株式取得）に失敗した開示イベントを、
失敗理由・試行日時つきで追記専用に蓄積するテーブルを追加します
（追加型のみ。既存テーブル・既存データには影響しません）。

pending 判定は本テーブルの (disclosure_event_id, extract_kind) を除外する
ため、失敗分が古い順の先頭に詰まって新しい分へ進めない詰まりを解消します。

Revision ID: c9d0e1f2a3b4
Revises: d4e5f6a7b8c9
Create Date: 2026-12-20 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """disclosure_extraction_failure テーブルを作成する（追加型のみ）."""
    op.create_table(
        "disclosure_extraction_failure",
        sa.Column("disclosure_event_id", sa.Integer(), nullable=False),
        sa.Column("extract_kind", sa.String(length=30), nullable=False),
        sa.Column("extract_version", sa.String(length=20), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.Column("disclosed_at", sa.DateTime(), nullable=True),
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
    with op.batch_alter_table("disclosure_extraction_failure", schema=None) as batch_op:
        batch_op.create_index(
            "idx_disclosure_extraction_failure_event_kind",
            ["disclosure_event_id", "extract_kind"],
        )
        batch_op.create_index(
            "idx_disclosure_extraction_failure_kind", ["extract_kind"]
        )
        batch_op.create_index(
            "idx_disclosure_extraction_failure_attempted_at", ["attempted_at"]
        )


def downgrade() -> None:
    """追加したテーブルを削除する（既存テーブルには触れない）."""
    op.drop_table("disclosure_extraction_failure")
