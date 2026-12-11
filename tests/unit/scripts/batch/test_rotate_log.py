"""`scripts.batch.rotate_log` のローテーションテスト."""

import gzip

from scripts.batch import rotate_log as rotate_module


def _write(path, size):
    path.write_bytes(b"x" * size)


def test_does_nothing_below_threshold(tmp_path):
    """閾値以下ならファイルをそのまま残す."""
    log_file = tmp_path / "cron_batch.log"
    _write(log_file, 10)

    result = rotate_module.rotate_log(log_file, max_bytes=100, keep=3)

    assert result is None
    assert log_file.exists()
    assert list(tmp_path.glob("*.gz")) == []


def test_rotates_above_threshold_and_compresses(tmp_path):
    """閾値超過なら日時付きで退避し、gzip 圧縮して元ファイルを消す."""
    log_file = tmp_path / "cron_batch.log"
    _write(log_file, 200)

    result = rotate_module.rotate_log(log_file, max_bytes=100, keep=3)

    assert result is not None
    assert result.suffix == ".gz"
    assert not log_file.exists()
    # 圧縮ファイルの中身が元の内容と一致する
    with gzip.open(result, "rb") as f:
        assert f.read() == b"x" * 200
    # 中間ファイル（gzip 前）は残さない
    assert list(tmp_path.glob("cron_batch.log.*.gz")) == [result]


def test_keeps_only_latest_generations(tmp_path):
    """世代は最新から keep 個だけ残す."""
    log_file = tmp_path / "cron_batch.log"
    old_generations = [tmp_path / f"cron_batch.log.2026010{i}-000000.gz" for i in range(1, 4)]
    for gz in old_generations:
        gz.write_bytes(b"old")
    _write(log_file, 200)

    result = rotate_module.rotate_log(log_file, max_bytes=100, keep=2)

    remaining = sorted(tmp_path.glob("cron_batch.log.*.gz"))
    assert len(remaining) == 2
    assert result in remaining
    # 新しい世代ほど残る（最古の 2 個が消える）
    assert old_generations[0] not in remaining
    assert old_generations[1] not in remaining
    assert old_generations[2] in remaining


def test_missing_file_is_noop(tmp_path):
    """対象が無くてもエラーにしない."""
    assert rotate_module.rotate_log(tmp_path / "missing.log", max_bytes=1, keep=1) is None


def test_main_rotates_via_cli(tmp_path):
    """CLI 経由でローテーションできる."""
    log_file = tmp_path / "cron_batch.log"
    _write(log_file, 200)

    rc = rotate_module.main(["--log-file", str(log_file), "--max-bytes", "100", "--keep", "1"])

    assert rc == 0
    assert len(list(tmp_path.glob("cron_batch.log.*.gz"))) == 1
