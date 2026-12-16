"""`scripts.batch.batch_fetch_margin_balance` の異常終了まわりのテスト.

公表ページに対象日が無い場合は警告で正常終了せず、異常終了することを検証する。
"""

from __future__ import annotations

import asyncio

import pytest

from app.services.data_synchronization.market_data.margin_balance import (
    JpxMarginAvailabilityError,
)
from scripts.batch import batch_fetch_margin_balance as mod


class _FakeService:
    """sync() で常に公表ページ欠落を送出するサービス."""

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def sync(self, dates=None, force=False):
        raise JpxMarginAvailabilityError(
            message="requested date(s) not available on JPX page: [2026-01-01]"
        )


def test_unavailable_date_exits_with_error_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """明示指定日が公表ページに無い場合は終了コード 3 で異常終了する."""
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(mod, "MarginBalanceSyncService", _FakeService)
    args = mod._parse_args(["--date", "2026-01-01"])
    code = asyncio.run(mod._run(args))
    assert code == mod.EXIT_UNAVAILABLE
    assert code != 0
