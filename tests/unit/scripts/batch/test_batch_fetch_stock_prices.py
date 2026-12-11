"""`scripts.batch.batch_fetch_stock_prices` の遡及取得まわりのテスト.

CLI 引数の解釈と、API へ渡すリクエストボディの組み立て
（period か start/end のどちらか一方だけになること）を検証する。
"""

from unittest.mock import MagicMock, patch

import pytest

from scripts.batch import batch_fetch_stock_prices as mod


def _parse(argv):
    """sys.argv を差し替えて引数をパースする."""
    with patch("sys.argv", ["batch_fetch_stock_prices", *argv]):
        return mod._parse_args()


def test_parse_args_default_uses_days():
    """デフォルトは --days ベース（start/end なし）."""
    args = _parse([])
    assert args.start is None
    assert args.end is None
    assert args.days == 7


def test_parse_args_accepts_start_end():
    """--start / --end が受け付けられる."""
    args = _parse(["--start", "2026-04-19", "--end", "2026-12-10", "--timeframe", "1h"])
    assert args.start == "2026-04-19"
    assert args.end == "2026-12-10"
    assert args.timeframe == "1h"


def test_parse_args_rejects_end_without_start():
    """--end 単独指定はエラー."""
    with pytest.raises(SystemExit):
        _parse(["--end", "2026-12-10"])


def _run_payload(argv):
    """_run を呼び、API へ POST された payload を返す."""
    client = MagicMock()
    client.post.return_value = MagicMock(
        json=MagicMock(
            return_value={"total": 0, "success": 0, "failed": 0, "errors": [], "elapsed_time": 0}
        )
    )
    with patch("sys.argv", ["batch_fetch_stock_prices", *argv]):
        args = mod._parse_args()
    mod._run(
        client=client,
        days=args.days,
        timeframe=args.timeframe,
        batch_size=args.batch_size,
        start=args.start,
        end=args.end,
    )
    _, kwargs = client.post.call_args
    return kwargs["json"]


def test_run_uses_period_without_range():
    """start/end なしなら period を送る."""
    payload = _run_payload(["--days", "30", "--timeframe", "1d"])
    assert payload["period"] == "30d"
    assert "start" not in payload
    assert "end" not in payload


def test_run_uses_range_instead_of_period():
    """start/end ありなら period を送らず start/end を送る."""
    payload = _run_payload(["--start", "2026-04-19", "--end", "2026-12-10", "--timeframe", "1d"])
    assert payload["start"] == "2026-04-19"
    assert payload["end"] == "2026-12-10"
    assert "period" not in payload
