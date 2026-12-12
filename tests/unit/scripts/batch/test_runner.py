"""`scripts.batch.runner` の障害耐性テスト.

1 つのジョブが失敗しても残りのジョブが実行され、
最後に非ゼロ終了コードで失敗が分かることを検証する。
"""

from unittest.mock import patch

from scripts.batch import runner


def _run_main(argv, run_job_side_effect):
    """引数付きで main を実行し、run_job をモックした結果を返す."""
    with patch.object(runner, "run_job", side_effect=run_job_side_effect) as rj:
        with patch("sys.argv", ["runner", *argv]):
            rc = runner.main()
    return rc, rj


def test_default_runs_all_jobs_when_one_fails():
    """1 ジョブが失敗しても残りのジョブを実行し、終了コードは非ゼロになる."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7):
        calls.append(module)
        if module == "scripts.batch.batch_fetch_stock_master":
            return 1, False
        return 0, False

    rc, _ = _run_main([], fake_run_job)

    assert calls == list(runner.JOBS)
    assert rc == 1


def test_default_returns_zero_when_all_jobs_succeed():
    """全ジョブ成功時は終了コード 0."""
    rc, rj = _run_main([], lambda module, edinet_pending_days=7: (0, False))

    assert rc == 0
    assert rj.call_count == len(runner.JOBS)


def test_stop_on_first_error_option_keeps_old_behavior():
    """--stop-on-first-error 指定時は最初の失敗で残りを止める."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7):
        calls.append(module)
        return (1 if len(calls) == 1 else 0), False

    rc, _ = _run_main(["--stop-on-first-error"], fake_run_job)

    assert calls == [runner.JOBS[0]]
    assert rc == 1


def test_dry_run_does_not_execute_jobs():
    """--dry-run ではジョブを実行せず終了コード 0."""
    rc, rj = _run_main(["--dry-run"], lambda module, edinet_pending_days=7: (0, False))

    assert rc == 0
    rj.assert_not_called()


def test_job_list_keeps_expected_order():
    """ジョブ構成と順序が変わっていないことを確認する."""
    assert list(runner.JOBS) == [
        "scripts.batch.batch_fetch_stock_master",
        "scripts.batch.batch_fetch_stock_prices",
        "scripts.batch.batch_fetch_nikkei225",
        "scripts.batch.batch_fetch_edinet_data",
        "scripts.batch.batch_run_screening",
        "scripts.batch.batch_run_relative_strength",
    ]
