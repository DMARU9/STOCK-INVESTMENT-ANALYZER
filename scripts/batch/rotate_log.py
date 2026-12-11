"""cron バッチログのローテーション.

cron の追記リダイレクト（``>> logs/cron_batch.log 2>&1``）で開かれたログは、
バッチ実行中にファイルを差し替えても効きません（cron が開いた fd は元の inode を
指し続ける）。そのため「バッチ実行前に、起動ラッパーがサイズを確認して退避する」
方式にします。

- サイズが閾値（既定 50MB）を超えていたら、日時付きの名前でリネームして gzip 圧縮
- cron は次の実行から新しい ``cron_batch.log`` に追記する
- 世代管理: gzip 済みの世代は最新から ``DEFAULT_KEEP`` 個だけ残し、古いものは削除

使い方（crontab の例は docs/operations/oracle-reflect-runbook.md を参照）::

    python -m scripts.batch.rotate_log --log-file ~/logs/cron_batch.log
"""

from __future__ import annotations

import argparse
import gzip
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

# 閾値: 50MB
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
# 世代数: gzip 済みを最新 7 個まで保持（約 7 週間分の履歴）
DEFAULT_KEEP = 7


def _rotated_files(log_file: Path) -> list[Path]:
    """このログのローテーション済み世代（日時付き・新しい順）を返す."""
    pattern = re.compile(re.escape(log_file.name) + r"\.(\d{8}-\d{6})\.gz$")
    files = [
        (m.group(1), p)
        for p in log_file.parent.glob(log_file.name + ".*.gz")
        if (m := pattern.match(p.name))
    ]
    return [p for _, p in sorted(files, reverse=True)]


def rotate_log(
    log_file: Path,
    max_bytes: int = DEFAULT_MAX_BYTES,
    keep: int = DEFAULT_KEEP,
) -> Path | None:
    """ログが閾値を超えていれば退避して圧縮し、世代を整理する.

    Args:
        log_file: ローテーション対象のログファイル
        max_bytes: このサイズを超えたらローテーション
        keep: gzip 済み世代の保持数

    Returns:
        Path | None: 作成した gzip ファイル。ローテーションしなければ None
    """
    if not log_file.is_file() or log_file.stat().st_size <= max_bytes:
        return None

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rotated = log_file.with_name(f"{log_file.name}.{timestamp}")
    log_file.rename(rotated)

    gz_path = rotated.with_name(rotated.name + ".gz")
    with rotated.open("rb") as src, gzip.open(gz_path, "wb") as dst:
        shutil.copyfileobj(src, dst)
    rotated.unlink()

    # 世代管理: 最新から keep 個を残し、古い世代は削除
    for old in _rotated_files(log_file)[keep:]:
        old.unlink()

    return gz_path


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント."""
    parser = argparse.ArgumentParser(description="cron バッチログをサイズ閾値でローテーションする")
    parser.add_argument("--log-file", required=True, help="対象のログファイル")
    parser.add_argument(
        "--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="ローテーション閾値（バイト）"
    )
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP, help="gzip 済み世代の保持数")
    args = parser.parse_args(argv)

    log_file = Path(args.log_file).expanduser()
    try:
        gz_path = rotate_log(log_file, max_bytes=args.max_bytes, keep=args.keep)
    except OSError as exc:
        # ローテーション失敗でバッチ本体を止めない
        print(f"[WARN] log rotation failed for {log_file}: {exc}", file=sys.stderr)
        return 1

    if gz_path is not None:
        print(f"[INFO] rotated {log_file} -> {gz_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
