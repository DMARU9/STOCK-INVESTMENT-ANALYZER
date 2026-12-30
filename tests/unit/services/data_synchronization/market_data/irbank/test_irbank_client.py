"""IrbankClient / キー読み込みのテスト."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.data_synchronization.market_data.irbank.irbank_client import (
    IrbankAuthError,
    load_irbank_api_key,
)


def test_load_irbank_api_key_prefers_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    key_file = tmp_path / "api_key"
    key_file.write_text("file-key\n", encoding="utf-8")
    monkeypatch.setenv("IRBANK_API_KEY", "env-key")

    assert load_irbank_api_key(key_path=key_file) == "env-key"


def test_load_irbank_api_key_falls_back_to_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    key_file = tmp_path / "api_key"
    key_file.write_text("file-key\n", encoding="utf-8")
    monkeypatch.delenv("IRBANK_API_KEY", raising=False)

    assert load_irbank_api_key(key_path=key_file) == "file-key"


def test_load_irbank_api_key_missing_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("IRBANK_API_KEY", raising=False)
    missing = tmp_path / "nope"
    with pytest.raises(IrbankAuthError) as e:
        load_irbank_api_key(key_path=missing)
    # エラーメッセージにキー値は含まれない（キー自体が無い）が、設定方法は示す
    assert "IRBANK_API_KEY" in str(e.value)
