"""`scripts.batch.runner` の障害耐性・既定ジョブ構成のテスト.

1 つのジョブが失敗しても残りのジョブが実行され、
最後に非ゼロ終了コードで失敗が分かることを検証する。
既定では計算系ジョブ（スクリーニング・RS計算）が実行されないことも検証する。
"""

from unittest.mock import patch

from scripts.batch import runner

FETCH_JOBS = [
    "scripts.batch.batch_fetch_stock_master",
    "scripts.batch.batch_fetch_stock_prices",
    "scripts.batch.batch_fetch_nikkei225",
    "scripts.batch.batch_fetch_edinet_data",
    "scripts.batch.batch_fetch_tdnet_disclosures",
    "scripts.batch.batch_fetch_large_shareholdings",
    "scripts.batch.batch_fetch_margin_balance",
    "scripts.batch.batch_fetch_earnings_summaries",
    "scripts.batch.batch_fetch_forecast_revisions",
    "scripts.batch.batch_fetch_buyback_disclosures",
]
COMPUTE_JOBS = [
    "scripts.batch.batch_run_screening",
    "scripts.batch.batch_run_relative_strength",
]


def _run_main(argv, run_job_side_effect):
    """引数付きで main を実行し、run_job をモックした結果を返す."""
    with patch.object(runner, "run_job", side_effect=run_job_side_effect) as rj:
        with patch("sys.argv", ["runner", *argv]):
            rc = runner.main()
    return rc, rj


def test_default_runs_all_jobs_when_one_fails():
    """1 ジョブが失敗しても残りのジョブを実行し、終了コードは非ゼロになる."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7, enable_compute_jobs=False):
        calls.append(module)
        if module == "scripts.batch.batch_fetch_stock_master":
            return 1, False
        return 0, False

    rc, _ = _run_main([], fake_run_job)

    assert calls == list(runner.JOBS)
    assert rc == 1


def test_default_returns_zero_when_all_jobs_succeed():
    """全ジョブ成功時は終了コード 0."""
    rc, rj = _run_main(
        [],
        lambda module, edinet_pending_days=7, enable_compute_jobs=False: (0, False),
    )

    assert rc == 0
    assert rj.call_count == len(runner.JOBS)


def test_stop_on_first_error_option_keeps_old_behavior():
    """--stop-on-first-error 指定時は最初の失敗で残りを止める."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7, enable_compute_jobs=False):
        calls.append(module)
        return (1 if len(calls) == 1 else 0), False

    rc, _ = _run_main(["--stop-on-first-error"], fake_run_job)

    assert calls == [runner.JOBS[0]]
    assert rc == 1


def test_dry_run_does_not_execute_jobs():
    """--dry-run ではジョブを実行せず終了コード 0."""
    rc, rj = _run_main(
        ["--dry-run"],
        lambda module, edinet_pending_days=7, enable_compute_jobs=False: (0, False),
    )

    assert rc == 0
    rj.assert_not_called()


def test_job_list_keeps_expected_order():
    """取得系ジョブの構成と順序が変わっていないことを確認する."""
    assert list(runner.JOBS) == FETCH_JOBS


def test_default_jobs_exclude_compute_jobs():
    """既定ジョブに計算系（スクリーニング・RS計算）が含まれないことを確認する."""
    assert list(runner.COMPUTE_JOBS) == COMPUTE_JOBS
    for module in COMPUTE_JOBS:
        assert module not in runner.JOBS


def test_default_run_does_not_execute_compute_jobs():
    """既定実行では計算系ジョブが呼ばれないことを確認する."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7, enable_compute_jobs=False):
        calls.append((module, enable_compute_jobs))
        return 0, False

    rc, _ = _run_main([], fake_run_job)

    assert rc == 0
    assert [module for module, _ in calls] == FETCH_JOBS
    assert all(not enable for _, enable in calls)


def test_enable_compute_jobs_runs_compute_jobs_after_fetch():
    """--enable-compute-jobs 指定時は取得系の後ろに計算系ジョブが実行される."""
    calls = []

    def fake_run_job(module, edinet_pending_days=7, enable_compute_jobs=False):
        calls.append((module, enable_compute_jobs))
        return 0, False

    rc, _ = _run_main(["--enable-compute-jobs"], fake_run_job)

    assert rc == 0
    assert [module for module, _ in calls] == FETCH_JOBS + COMPUTE_JOBS
    assert all(enable for _, enable in calls)


def test_stock_prices_job_skips_rs_calculation_when_compute_disabled():
    """計算系無効時は、株価取得後の日別 RS 計算が実行されない."""
    with patch.object(runner.subprocess, "run") as mock_run:
        mock_run.return_value.returncode = 0
        mock_run.return_value.stdout = "period=7d"
        mock_run.return_value.stderr = ""

        rc, ran_rs = runner.run_job(
            "scripts.batch.batch_fetch_stock_prices", enable_compute_jobs=False
        )

    assert rc == 0
    assert ran_rs is False
    # 1d と 1h の株価取得のみ実行され、RS計算の呼び出しは無い
    called_modules = [call.args[0][2] for call in mock_run.call_args_list]
    assert called_modules == [
        "scripts.batch.batch_fetch_stock_prices",
        "scripts.batch.batch_fetch_stock_prices",
    ]


def test_stock_prices_job_runs_rs_calculation_when_compute_enabled():
    """計算系有効時は、従来どおり株価取得後に日別 RS 計算が実行される."""
    with patch.object(runner.subprocess, "run") as mock_run:
        mock_run.return_value.returncode = 0
        mock_run.return_value.stdout = "period=2d"
        mock_run.return_value.stderr = ""

        rc, ran_rs = runner.run_job(
            "scripts.batch.batch_fetch_stock_prices", enable_compute_jobs=True
        )

    assert rc == 0
    assert ran_rs is True
    called_modules = [call.args[0][2] for call in mock_run.call_args_list]
    assert called_modules.count("scripts.batch.batch_run_relative_strength") == 2
