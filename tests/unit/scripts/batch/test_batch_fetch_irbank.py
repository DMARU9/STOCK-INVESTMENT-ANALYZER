"""scripts.batch.batch_fetch_irbank のテスト."""

from __future__ import annotations

from app.services.data_synchronization.market_data.irbank.irbank_client import IrbankAuthError
from scripts.batch import batch_fetch_irbank as mod


def test_main_exits_2_on_auth_error(monkeypatch) -> None:
    def _raise(_):
        raise IrbankAuthError("no key")

    monkeypatch.setattr(mod, "run_batch", _raise)
    try:
        mod.main(["--budget", "1"])
    except SystemExit as e:
        assert e.code == mod.EXIT_AUTH_ERROR
    else:
        raise AssertionError("SystemExit expected")
