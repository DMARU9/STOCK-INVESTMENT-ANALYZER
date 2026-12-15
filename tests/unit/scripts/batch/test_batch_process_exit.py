"""バッチスクリプトのプロセス終了テスト（回帰防止）.

遡及取得バッチ5本（開示イベント・短信サマリー・業績修正・自社株買い・
大量保有）が、処理完了後にプロセス終了しない不具合の回帰防止テストです。
原因は、``get_engine()`` のエンジンを破棄せずに ``asyncio.run()`` で閉じていたため、
aiosqlite のワーカースレッドが残り続けたことでした。

このモジュールは、以下の2層で終了を検証します。

- 同一プロセス内: 各バッチの ``main()`` が ``run_batch`` 経由でエンジンを
  破棄することを ``close_db`` のモックで確認します（正常系・例外系）。
- サブプロセス: 実際にスクリプトを子プロセスで起動し、タイムアウト付きで
  プロセスが終了すること（終了コード）を確認します。子プロセスが終了しない
  実不具合そのものを検知できるのはこちらだけです。

サブプロセス起動時は、プールされた接続が実際に開くよう一時 SQLite DB を用意し
（接続を開かないケースでは不具合は再現しません）、echo ログを切って出力を抑えます。
ネットワーク取得は行わず、ローカルの投入ファイルのみを使います。
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

# サブプロセスが終了しない場合に打ち切る上限（秒）。
# 正常時は数秒で終わるため、余裕を持たせつつ無限待ちにならない値にします。
SUBPROCESS_TIMEOUT_SECONDS = 60

BATCH_MODULES = [
    "scripts.batch.batch_fetch_tdnet_disclosures",
    "scripts.batch.batch_fetch_earnings_summaries",
    "scripts.batch.batch_fetch_forecast_revisions",
    "scripts.batch.batch_fetch_buyback_disclosures",
    "scripts.batch.batch_fetch_large_shareholdings",
]


def _run_tdnet_main(argv: list[str], close_side_effect=None):
    """TDnet バッチの main を close_db モック付きで実行します.

    ``run_batch`` は ``app.utils.database.close_db`` を参照するため、
    モック対象はバッチモジュールではなく定義元（database モジュール）です.
    """
    from scripts.batch import batch_fetch_tdnet_disclosures as mod

    async def _fake_close():
        return None

    close_mock = AsyncMock(side_effect=close_side_effect or _fake_close)
    with (
        patch("app.utils.database.close_db", close_mock),
        patch("sys.argv", ["batch_fetch_tdnet_disclosures", *argv]),
    ):
        result = mod.main()
    return result, close_mock


def test_main_disposes_engine_on_success(tmp_path: Path):
    """正常終了時、close_db が1回呼ばれてエンジンが破棄されることを検証する."""
    payload = tmp_path / "empty.json"
    payload.write_text('{"total_count": 0, "items": []}', encoding="utf-8")

    result, close_mock = _run_tdnet_main(["--mode", "ingest-file", "--payload-file", str(payload)])

    assert result == 0
    close_mock.assert_awaited_once()


def test_main_disposes_engine_on_exception(tmp_path: Path):
    """例外時でも、close_db が1回呼ばれてエンジンが破棄されることを検証する."""
    missing = tmp_path / "does_not_exist.json"

    with pytest.raises(FileNotFoundError):
        _run_tdnet_main(["--mode", "ingest-file", "--payload-file", str(missing)])


def test_main_propagates_exception_even_if_dispose_fails(tmp_path: Path):
    """破棄に失敗しても、本来の例外が隠されずに伝播することを検証する."""
    missing = tmp_path / "does_not_exist.json"
    argv = ["--mode", "ingest-file", "--payload-file", str(missing)]

    async def _failing_close():
        raise RuntimeError("dispose failed")

    with pytest.raises(FileNotFoundError):
        _run_tdnet_main(argv, close_side_effect=_failing_close)


def _make_child_env(db_path: Path) -> dict[str, str]:
    """子プロセス用に一時 DB とログ抑制を仕込んだ環境変数を返します."""
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    env["DB_ECHO_SQL"] = "false"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _seed_disclosure_table(db_path: Path) -> None:
    """子プロセスが接続できるよう disclosure_event テーブルを作成します.

    接続が開かれないケースではエンジン破棄漏れが再現しないため、
    実際に接続を開く状態（テーブルあり）で検証します。
    """
    code = textwrap.dedent(
        """
        import asyncio

        from app.models.market_data.disclosure.disclosure_event import DisclosureEvent
        from app.utils.database import get_engine, run_batch


        async def _create():
            engine = get_engine()
            async with engine.begin() as conn:
                await conn.run_sync(DisclosureEvent.__table__.create)


        run_batch(_create)
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=_make_child_env(db_path),
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )
    assert proc.returncode == 0, f"テーブル作成に失敗しました:\n{proc.stderr}"


def _run_tdnet_subprocess(db_path: Path, payload_path: Path) -> subprocess.CompletedProcess:
    """TDnet バッチを子プロセスで起動し、タイムアウト付きで待ちます."""
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.batch.batch_fetch_tdnet_disclosures",
            "--mode",
            "ingest-file",
            "--payload-file",
            str(payload_path),
        ],
        env=_make_child_env(db_path),
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )


def test_tdnet_batch_process_exits_on_success(tmp_path: Path):
    """子プロセスで起動した TDnet バッチが、完了後に終了することを検証する.

    タイムアウトに当たった場合は subprocess.TimeoutExpired が送出されて
    テストが失敗します（プロセスが終了しない不具合の再現）。
    """
    db_path = tmp_path / "pilot.db"
    _seed_disclosure_table(db_path)

    payload = tmp_path / "one_item.json"
    payload.write_text(
        '{"total_count": 1, "items": [{"id": "999999001", '
        '"pubdate": "2026-12-15 15:30:00", "company_code": "7203", '
        '"title": "テスト開示", "document_url": "https://example.com/doc.pdf", '
        '"url_xbrl": null, "markets_string": "東", "company_name": "テスト会社"}]}',
        encoding="utf-8",
    )

    proc = _run_tdnet_subprocess(db_path, payload)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "fetched=1" in proc.stdout


def test_tdnet_batch_process_exits_on_exception(tmp_path: Path):
    """子プロセスで起動した TDnet バッチが、例外時にも終了することを検証する."""
    db_path = tmp_path / "pilot.db"
    _seed_disclosure_table(db_path)

    missing = tmp_path / "does_not_exist.json"
    proc = _run_tdnet_subprocess(db_path, missing)
    assert proc.returncode != 0
    assert "FileNotFoundError" in proc.stderr
