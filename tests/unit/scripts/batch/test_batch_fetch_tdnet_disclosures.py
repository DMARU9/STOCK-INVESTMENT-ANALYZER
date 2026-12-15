"""Unit tests for scripts.batch.batch_fetch_tdnet_disclosures."""

from __future__ import annotations

import pytest

from scripts.batch.batch_fetch_tdnet_disclosures import _parse_args


def test_parse_args_recent_defaults():
    """recent モードの既定値を検証する."""
    args = _parse_args(["--mode", "recent"])
    assert args.mode == "recent"
    assert args.limit == 10000


def test_parse_args_date_requires_date():
    """date モードで --date が必須であることを検証する."""
    with pytest.raises(SystemExit):
        _parse_args(["--mode", "date"])


def test_parse_args_backfill_requires_range():
    """backfill モードで開始・終了日が必須であることを検証する."""
    with pytest.raises(SystemExit):
        _parse_args(["--mode", "backfill", "--start-date", "2010-01-01"])


def test_parse_args_backfill_rejects_reversed_range():
    """backfill モードで逆転した日付レンジを拒否することを検証する."""
    with pytest.raises(SystemExit):
        _parse_args(
            [
                "--mode",
                "backfill",
                "--start-date",
                "2010-01-31",
                "--end-date",
                "2010-01-01",
            ]
        )
