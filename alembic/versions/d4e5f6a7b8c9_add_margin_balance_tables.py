"""add margin_balance and margin_balance_document tables

JPX「銘柄別信用取引残高」（日次）を蓄積する margin_balance と、
取得済み PDF を管理する margin_balance_document を追加します
（追加型のみ。既存テーブル・既存データには影響しません）。

margin_balance は (target_date, sec_code, balance_type, revision) の
一意制約で同一版の再取得を冪等にし、訂正・再公表は revision を上げた
新行として追記します（既存行の UPDATE / DELETE は行いません）。

Revision ID: d4e5f6a7b8c9
Revises: a2b3c4d5e6f7
Create Date: 2026-12-16 09:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "a2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """margin_balance / margin_balance_document テーブルを作成する（追加型のみ）."""
    op.create_table(
        "margin_balance",
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("sec_code", sa.String(length=10), nullable=False),
        sa.Column("isin_code", sa.String(length=20), nullable=True),
        sa.Column("balance_type", sa.String(length=40), nullable=False),
        sa.Column("margin_buy_shares", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("margin_buy_value", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("margin_sell_shares", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("margin_sell_value", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(length=30), server_default=sa.text("'jpx'"), nullable=False),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("raw_path", sa.String(length=1000), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("is_latest", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("extract_version", sa.String(length=10), server_default=sa.text("'1'"), nullable=False),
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
        sa.UniqueConstraint(
            "target_date",
            "sec_code",
            "balance_type",
            "revision",
            name="uix_margin_balance_date_code_type_rev",
        ),
    )
    with op.batch_alter_table("margin_balance", schema=None) as batch_op:
        batch_op.create_index("idx_margin_balance_date", ["target_date"])
        batch_op.create_index("idx_margin_balance_code_date", ["sec_code", "target_date"])
        batch_op.create_index("idx_margin_balance_latest", ["target_date", "is_latest"])

    op.create_table(
        "margin_balance_document",
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("source_url", sa.String(length=1000), nullable=False),
        sa.Column("raw_path", sa.String(length=1000), nullable=True),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("parsed", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("parse_note", sa.Text(), nullable=True),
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
        sa.UniqueConstraint(
            "target_date", "revision", name="uix_margin_balance_document_date_rev"
        ),
    )
    with op.batch_alter_table("margin_balance_document", schema=None) as batch_op:
        batch_op.create_index(
            "idx_margin_balance_document_date", ["target_date"]
        )
        batch_op.create_index(
            "idx_margin_balance_document_sha", ["content_sha256"]
        )


def downgrade() -> None:
    """追加したテーブルを削除する（既存テーブルには触れない）."""
    op.drop_table("margin_balance_document")
    op.drop_table("margin_balance")
