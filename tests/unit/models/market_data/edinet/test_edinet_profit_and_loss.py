"""Unit tests for Edinet profit and loss model."""

from importlib import import_module
from pathlib import Path

from sqlalchemy import Numeric

mod = import_module("app.models.market_data.edinet.edinet_profit_and_loss")
model = mod.EdinetProfitAndLoss

PROJECT_ROOT = Path(__file__).resolve().parents[5]


def test_edinet_profit_and_loss_exported():
    """edinet_profit_and_loss モジュールのエクスポート確認."""
    assert "EdinetProfitAndLoss" in getattr(mod, "__all__", [])


def test_roe_column_matches_migration():
    """ROE 保存列が Alembic migration と ORM で一致する（ROE_COLUMN）。"""
    column = model.__table__.columns["roe"]
    assert isinstance(column.type, Numeric)
    assert (column.type.precision, column.type.scale) == (20, 6)
    assert column.nullable is True

    migrations = list((PROJECT_ROOT / "alembic" / "versions").glob("*.py"))
    sources = "\n".join(path.read_text(encoding="utf-8") for path in migrations)
    assert 'add_column(sa.Column("roe", sa.Numeric(20, 6), nullable=True))' in sources
    assert '"edinet_profit_and_loss"' in sources
