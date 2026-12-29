"""batch/runner.py

日時バッチ用の簡易ランナー。以下を順次実行します:

取得系（常に実行）:
- scripts.batch.batch_fetch_stock_master
- scripts.batch.batch_fetch_stock_prices
- scripts.batch.batch_fetch_nikkei225
- scripts.batch.batch_fetch_edinet_data
- scripts.batch.batch_fetch_tdnet_disclosures
- scripts.batch.batch_fetch_large_shareholdings
- scripts.batch.batch_fetch_margin_balance
- scripts.batch.batch_fetch_earnings_summaries
- scripts.batch.batch_fetch_forecast_revisions
- scripts.batch.batch_fetch_buyback_disclosures

計算系（既定では実行しない。`--enable-compute-jobs` で有効化）:
- scripts.batch.batch_run_screening
- scripts.batch.batch_run_relative_strength

スケジューラ（Windows タスクスケジューラや cron）からこのモジュールを呼び出してください。
例: `poetry run python -m scripts.batch.runner`
"""


from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Sequence

#: 定時バッチの既定ジョブ（取得系のみ）。計算系ジョブは COMPUTE_JOBS に分離。
JOBS: Sequence[str] = [
    "scripts.batch.batch_fetch_stock_master",
    "scripts.batch.batch_fetch_stock_prices",
    "scripts.batch.batch_fetch_nikkei225",
    "scripts.batch.batch_fetch_edinet_data",
    # TDnet 開示イベント。 earnings/forecast/buyback 抽出の前段として必須。
    "scripts.batch.batch_fetch_tdnet_disclosures",
    # 大量保有（ ledger で success 日付をスキップしつつ直近を再確認）。
    "scripts.batch.batch_fetch_large_shareholdings",
    # JPX 銘柄別信用取引残高（日次）。直近5営業日を毎回再確認する追いつき方式。
    "scripts.batch.batch_fetch_margin_balance",
    # 以下は disclosure_event に保存済みの URL から抽出。TDnet 取得の後段。
    "scripts.batch.batch_fetch_earnings_summaries",
    "scripts.batch.batch_fetch_forecast_revisions",
    "scripts.batch.batch_fetch_buyback_disclosures",
]

#: 計算系ジョブ。既定では実行せず、--enable-compute-jobs 指定時のみ JOBS の後ろに追加する。
#: 関連する設定・テーブル・データは残しているので、フラグでいつでも再開できる。
COMPUTE_JOBS: Sequence[str] = [
    "scripts.batch.batch_run_screening",
    "scripts.batch.batch_run_relative_strength",
]


#: EDINET 日次バッチの追いつき日数（既定7日分）。--edinet-pending-days で変更可能。
EDINET_PENDING_DAYS_DEFAULT = 7


def pending_date_range(
    end_date: date, days: int = EDINET_PENDING_DAYS_DEFAULT
) -> tuple[date, date]:
    """直近 `days` 日分（両端含む）の (start, end) を返す.

    日次バッチが前日1日分しか見ないと、1日止まっただけで恒久的に欠落が残る。
    upsert は冪等なので、毎回直近N日を再対象にしても安全に追いつく。
    """
    if days < 1:
        raise ValueError("days must be >= 1")
    return (end_date - timedelta(days=days - 1), end_date)


def run_job(
    module: str,
    edinet_pending_days: int = EDINET_PENDING_DAYS_DEFAULT,
    enable_compute_jobs: bool = False,
) -> tuple[int, bool]:
    """指定したモジュールを現在の Python 実行環境で `-m` 実行する。

    標準出力 / 標準エラーはログに出す。
    `enable_compute_jobs` が False のとき、株価取得後に走る日別 RS 計算は実行しない。
    戻り値は (プロセスの終了コード, 日別 RS 計算を実行したか)。
    """
    # 一部のバッチは複数回呼び出す（例: 日足と分足を別々に取得）
    # 特別扱い: batch_fetch_stock_prices は timeframe を変えて 1d と 1h を順次実行する
    log_dir = Path(__file__).parent / "log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        logging.exception("Failed to create log directory: %s", log_dir)

    results: list[int] = []
    # フラグ: この run_job が日別 RS 計算を代わりに実行したか
    ran_relative_strength_dates = False

    if module == "scripts.batch.batch_fetch_stock_prices":
        timeframes = ("1d", "1h")
        outputs: list[str] = []
        for tf in timeframes:
            # days は内部で固定（batch_fetch_stock_prices のデフォルト）に任せる
            cmd = [sys.executable, "-m", module, "--timeframe", tf]
            logging.info("Starting job: %s timeframe=%s", module, tf)
            logging.debug("Command: %s", " ".join(cmd))

            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            safe_name = f"{module.replace('.', '_')}_{tf}"
            logfile = log_dir / f"{safe_name}.log"
            now = datetime.now().isoformat()

            try:
                with logfile.open("w", encoding="utf-8") as f:
                    f.write(f"RUN AT: {now}\n")
                    f.write("--- COMMAND ---\n")
                    f.write("%s\n" % (" ".join(cmd)))
                    f.write("--- EXIT CODE ---\n")
                    f.write("%s\n" % proc.returncode)
                    f.write("--- STDOUT ---\n")
                    if proc.stdout:
                        f.write(proc.stdout)
                    f.write("\n--- STDERR ---\n")
                    if proc.stderr:
                        f.write(proc.stderr)
                    f.write("\n")
            except Exception:
                logging.exception("Failed to write job log for %s", safe_name)

            if proc.stdout:
                logging.info(proc.stdout)
            if proc.stderr:
                logging.error(proc.stderr)

            logging.info(
                "Job %s timeframe=%s finished with exit code %d", module, tf, proc.returncode
            )
            results.append(proc.returncode)
            outputs.append(proc.stdout or "")

        # いずれかが失敗していれば非ゼロを返す
        rc_final = 0 if all(rc == 0 for rc in results) else 1

        # stock_prices ジョブの出力から period（例: "7d"）を解析して日数を決定する
        combined_output = "\n".join(outputs)
        import re

        m = re.search(r"period=(\d+)d", combined_output)
        try:
            days_to_trigger = int(m.group(1)) if m else 7
        except Exception:
            days_to_trigger = 7

        # 計算系ジョブが無効なときは、株価取得後の日別 RS 計算を実行しない
        if not enable_compute_jobs:
            logging.info(
                "Skipping RS calculation after stock prices fetch "
                "(compute jobs disabled; use --enable-compute-jobs to run)"
            )
            return (rc_final, ran_relative_strength_dates)

        # stock_prices ジョブ実行後、対象日分の RS 計算を順次実行する
        try:
            for delta in range(1, days_to_trigger + 1):
                target_date = (date.today() - timedelta(days=delta)).isoformat()
                logging.info("Triggering RS calculation for date=%s", target_date)

                rs_cmd = [
                    sys.executable,
                    "-m",
                    "scripts.batch.batch_run_relative_strength",
                    "--target-date",
                    target_date,
                ]

                proc = subprocess.run(
                    rs_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
                )

                safe_name = "scripts_batch_batch_run_relative_strength_" + target_date
                logfile = log_dir / f"{safe_name}.log"
                now = datetime.now().isoformat()

                try:
                    with logfile.open("w", encoding="utf-8") as f:
                        f.write(f"RUN AT: {now}\n")
                        f.write("--- COMMAND ---\n")
                        f.write("%s\n" % (" ".join(rs_cmd)))
                        f.write("--- EXIT CODE ---\n")
                        f.write("%s\n" % proc.returncode)
                        f.write("--- STDOUT ---\n")
                        if proc.stdout:
                            f.write(proc.stdout)
                        f.write("\n--- STDERR ---\n")
                        if proc.stderr:
                            f.write(proc.stderr)
                        f.write("\n")
                except Exception:
                    logging.exception("Failed to write RS job log for %s", target_date)

                if proc.stdout:
                    logging.info(proc.stdout)
                if proc.stderr:
                    logging.error(proc.stderr)

                logging.info(
                    "RS job for date=%s finished with exit code %d", target_date, proc.returncode
                )

                # マーク: 少なくとも1回は RS 日次計算を実行した
                ran_relative_strength_dates = True

        except Exception:
            logging.exception("Failed while triggering RS calculations for stock days")

        return (rc_final, ran_relative_strength_dates)

    # 通常の単発ジョブ実行
    cmd = [sys.executable, "-m", module]

    # EDINET の既定引数を付与
    if module == "scripts.batch.batch_fetch_edinet_data":
        # 追いつき: 前日1日分ではなく直近N日分（既定7日）を毎回対象にする（upsert で冪等）
        start, end = pending_date_range(date.today() - timedelta(days=1), days=edinet_pending_days)
        cmd += ["--start-date", start.isoformat(), "--end-date", end.isoformat()]

    # TDnet: 遡及的に直近7日を backfill（insert_ignoring_duplicates で冪等）。
    # recent のみだと1日休止で恒久的に欠落するため、日付範囲で追いつく。
    if module == "scripts.batch.batch_fetch_tdnet_disclosures":
        start, end = pending_date_range(date.today() - timedelta(days=1), days=7)
        cmd += [
            "--mode",
            "backfill",
            "--start-date",
            start.isoformat(),
            "--end-date",
            end.isoformat(),
        ]

    # 大量保有: ledger の success 日付はスキップしつつ、直近7日を再確認（追いつき）。
    # --no-resume は使わない（ledger による resume 動作を維持）。
    if module == "scripts.batch.batch_fetch_large_shareholdings":
        start, end = pending_date_range(date.today() - timedelta(days=1), days=7)
        cmd += ["--from", start.isoformat(), "--to", end.isoformat()]

    # 開示抽出3本: TDnet 取得済み disclosure_event から未処理分を pending で処理。
    # min-disclosed-date で直近7日（営業日を含む）を開示日下限とし、limit 5000 で取りこぼしを防ぐ。
    if module in (
        "scripts.batch.batch_fetch_earnings_summaries",
        "scripts.batch.batch_fetch_forecast_revisions",
        "scripts.batch.batch_fetch_buyback_disclosures",
    ):
        min_disclosed_date = (date.today() - timedelta(days=7)).isoformat()
        cmd += ["--min-disclosed-date", min_disclosed_date, "--limit", "5000"]

    # RS の既定引数を付与
    if module == "scripts.batch.batch_run_relative_strength":
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        cmd += ["--target-date", yesterday]

    logging.info("Starting job: %s", module)
    logging.debug("Command: %s", " ".join(cmd))

    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    safe_name = module.replace(".", "_")
    logfile = log_dir / f"{safe_name}.log"
    now = datetime.now().isoformat()

    try:
        with logfile.open("w", encoding="utf-8") as f:
            f.write(f"RUN AT: {now}\n")
            f.write("--- COMMAND ---\n")
            f.write("%s\n" % (" ".join(cmd)))
            f.write("--- EXIT CODE ---\n")
            f.write("%s\n" % proc.returncode)
            f.write("--- STDOUT ---\n")
            if proc.stdout:
                f.write(proc.stdout)
            f.write("\n--- STDERR ---\n")
            if proc.stderr:
                f.write(proc.stderr)
            f.write("\n")
    except Exception:
        logging.exception("Failed to write job log for %s", module)

    if proc.stdout:
        logging.info(proc.stdout)
    if proc.stderr:
        logging.error(proc.stderr)

    logging.info("Job %s finished with exit code %d", module, proc.returncode)
    return (proc.returncode, ran_relative_strength_dates)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Batch runner: execute batch modules sequentially")
    parser.add_argument("--dry-run", action="store_true", help="各ジョブを実行せずにログのみ出す")
    parser.add_argument(
        "--stop-on-first-error",
        action="store_true",
        help="ジョブが失敗した時点で残りのジョブを中止する（デフォルトは全ジョブを実行し、最後に非ゼロ終了）",
    )
    parser.add_argument(
        "--edinet-pending-days",
        type=int,
        default=EDINET_PENDING_DAYS_DEFAULT,
        help="EDINET 日次バッチが追いつく日数（既定: 7）。日付範囲を明示指定する入口は従来どおり有効",
    )
    parser.add_argument(
        "--jobs",
        nargs="*",
        help="実行するジョブのモジュール名一覧（デフォルトは組み込みジョブ）",
    )
    parser.add_argument(
        "--enable-compute-jobs",
        action="store_true",
        help="計算系ジョブ（スクリーニング・RS計算）を実行する。既定は取得系のみ実行",
    )
    # stock_days は各バッチ内部の固定設定を利用するため、CLI 引数は不要
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")

    if args.jobs:
        jobs = list(args.jobs)
    else:
        jobs = list(JOBS)
        if args.enable_compute_jobs:
            jobs += list(COMPUTE_JOBS)

    logging.info(
        "Batch runner start. jobs=%s dry_run=%s stop_on_first_error=%s enable_compute_jobs=%s",
        jobs,
        args.dry_run,
        args.stop_on_first_error,
        args.enable_compute_jobs,
    )

    relative_strength_run_by_stock_job = False
    failed_jobs: list[tuple[str, int]] = []

    for module in jobs:
        if args.dry_run:
            logging.info("(dry-run) would run: %s", module)
            continue

        rc, ran_rs_dates = run_job(
            module,
            args.edinet_pending_days,
            enable_compute_jobs=args.enable_compute_jobs,
        )
        if ran_rs_dates:
            relative_strength_run_by_stock_job = True

        if rc != 0:
            failed_jobs.append((module, rc))
            logging.error("Job %s failed with exit code %d", module, rc)
            if args.stop_on_first_error:
                logging.info("Stopping remaining jobs due to failure (--stop-on-first-error)")
                return rc

        # もし既に stock ジョブ側で日別 RS を実行済みであれば、後続の単体 RS ジョブはスキップ
        if (
            module == "scripts.batch.batch_run_relative_strength"
            and relative_strength_run_by_stock_job
        ):
            logging.info(
                "Skipping standalone RS job because dates were already processed by stock job"
            )
            continue

    if failed_jobs:
        logging.error(
            "Batch runner finished with %d failed job(s): %s",
            len(failed_jobs),
            ", ".join(f"{module}(rc={rc})" for module, rc in failed_jobs),
        )
        # 失敗ジョブがあることを終了コードで示す（最初の失敗のコードを返す）
        return failed_jobs[0][1] or 1

    logging.info("All jobs finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
