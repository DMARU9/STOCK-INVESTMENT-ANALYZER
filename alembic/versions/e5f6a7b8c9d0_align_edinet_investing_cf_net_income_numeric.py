"""EDINET 金額2列の型をモデル定義 NUMERIC(20, 2) に揃える是正マイグレーション.

b80f4c3567f7（PR13）で追加された次の2列は NUMERIC(20, 0) で作成されており、
モデル定義の Numeric(20, 2) と不一致だった（`alembic check` で検出）:
- edinet_cash_flow_statement.investing_cf
- edinet_profit_and_loss.net_income

本マイグレーションは両列を NUMERIC(20, 2) へ変更する（追加のみ・既存の
マイグレーションは変更しない）。他の金額列もすべて (20, 2) で揃っているため、
モデル側の (20, 2) を正とする。

SQLite の NUMERIC は型宣言に依存せず格納方法が決まる（INTEGER/REAL/TEXT の
型親和性で保存し、値の丸めは行わない）ため、既存データへの実質的な影響はない。
PostgreSQL 等では列型の変更のみで、既存値の scale 0 → 2 は値の拡張（末尾に
0 が付く）であり情報は失われない。

Revision ID: e5f6a7b8c9d0
Revises: c9d0e1f2a3b4
Create Date: 2026-12-20 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "c9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """2列を NUMERIC(20, 2) へ揃える（SQLite では batch モードで再作成）."""
    with op.batch_alter_table("edinet_cash_flow_statement", schema=None) as batch_op:
        batch_op.alter_column(
            "investing_cf",
            existing_type=sa.Numeric(precision=20, scale=0),
            type_=sa.Numeric(precision=20, scale=2),
            existing_nullable=True,
        )

    with op.batch_alter_table("edinet_profit_and_loss", schema=None) as batch_op:
        batch_op.alter_column(
            "net_income",
            existing_type=sa.Numeric(precision=20, scale=0),
            type_=sa.Numeric(precision=20, scale=2),
            existing_nullable=True,
        )


def downgrade() -> None:
    """元の NUMERIC(20, 0) に戻す."""
    with op.batch_alter_table("edinet_profit_and_loss", schema=None) as batch_op:
        batch_op.alter_column(
            "net_income",
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=0),
            existing_nullable=True,
        )

    with op.batch_alter_table("edinet_cash_flow_statement", schema=None) as batch_op:
        batch_op.alter_column(
            "investing_cf",
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=0),
            existing_nullable=True,
        )
