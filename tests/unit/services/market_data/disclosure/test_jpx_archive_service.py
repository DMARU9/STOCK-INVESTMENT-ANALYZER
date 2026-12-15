"""JPX恒久アーカイブ取得サービスの単体テスト（実APIは呼ばない）."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.market_data.disclosure.jpx_archive_service import (
    JpxArchiveFetchError,
    JpxArchiveService,
    JpxRateLimitError,
    build_jpx_archive_url,
    build_jpx_archive_url_from_source_url,
    extract_xbrl_filename,
    normalize_sec_code5,
)


def test_normalize_sec_code5() -> None:
    """4桁コードは末尾0を付けて5桁に、5桁はそのまま."""
    assert normalize_sec_code5("7203") == "72030"
    assert normalize_sec_code5("72030") == "72030"
    assert normalize_sec_code5(" 7522 ") == "75220"


def test_build_jpx_url_from_yanoshin_wrapper() -> None:
    """やのしん rd.php ラッパーURLからJPX恒久URLを組み立てる."""
    source = (
        "https://webapi.yanoshin.jp/rd.php?"
        "https://www.release.tdnet.info/inbs/081220261113580375.zip"
    )
    assert extract_xbrl_filename(source) == "081220261113580375.zip"
    assert build_jpx_archive_url_from_source_url("4260", source) == (
        "https://www2.jpx.co.jp/disc/42600/081220261113580375.zip"
    )
    assert build_jpx_archive_url("7203", "081220261113580375.zip") == (
        "https://www2.jpx.co.jp/disc/72030/081220261113580375.zip"
    )


@pytest.mark.asyncio
async def test_fetch_enforces_min_interval(tmp_path: Path) -> None:
    """取得間隔は最低0.5秒を守る（注入時計・sleepで検証）."""
    sleeps: list[float] = []
    clock = {"t": 100.0}

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["t"] += seconds

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 200, b"PK\x03\x04zip-bytes"

    service = JpxArchiveService(fetch_bytes=fake_fetch, sleep=fake_sleep, now=lambda: clock["t"])
    source = "https://www.release.tdnet.info/inbs/081220261113580375.zip"
    body1, url1, _ = await service.fetch_archive_zip("4260", source)
    body2, url2, _ = await service.fetch_archive_zip("4260", source)
    assert body1 == b"PK\x03\x04zip-bytes"
    assert url2 == url1
    # 2回目の取得前に0.5秒の待機が入る
    assert sleeps == [0.5]


@pytest.mark.asyncio
async def test_fetch_rate_limit_backoff_then_raise(tmp_path: Path) -> None:
    """403/429 はバックオフして最終的にJpxRateLimitErrorを上げる."""
    sleeps: list[float] = []
    clock = {"t": 0.0}

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["t"] += seconds

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 429, b"rate limited"

    service = JpxArchiveService(fetch_bytes=fake_fetch, sleep=fake_sleep, now=lambda: clock["t"])
    source = "https://www.release.tdnet.info/inbs/081220261113580375.zip"
    with pytest.raises(JpxRateLimitError):
        await service.fetch_archive_zip("4260", source)
    # バックオフ（5秒→15秒→45秒）を経て停止する
    assert sleeps == [5.0, 15.0, 45.0]


@pytest.mark.asyncio
async def test_fetch_rate_limit_recovers_after_backoff() -> None:
    """一時的な429はバックオフ後に回復すれば成功する."""
    calls = {"n": 0}

    async def fake_sleep(seconds: float) -> None:
        return None

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        calls["n"] += 1
        if calls["n"] == 1:
            return 403, b"forbidden"
        return 200, b"PK-ok"

    service = JpxArchiveService(fetch_bytes=fake_fetch, sleep=fake_sleep, now=lambda: 0.0)
    source = "https://www.release.tdnet.info/inbs/081220261113580375.zip"
    body, _url, _name = await service.fetch_archive_zip("4260", source)
    assert body == b"PK-ok"


@pytest.mark.asyncio
async def test_fetch_rejects_bad_source_url() -> None:
    """ファイル名を取れないURLは取得失敗として扱う."""
    service = JpxArchiveService()
    with pytest.raises(JpxArchiveFetchError):
        await service.fetch_archive_zip("4260", "https://example.com/no-archive")


@pytest.mark.asyncio
async def test_fetch_and_save_raw_writes_unique_file(tmp_path: Path) -> None:
    """生XBRLの保存先が設定された場合のみZIPを保存し、再保存は上書きしない."""

    async def fake_fetch(url: str) -> tuple[int, bytes]:
        return 200, b"PK\x03\x04raw"

    async def fake_sleep(seconds: float) -> None:
        return None

    service = JpxArchiveService(
        fetch_bytes=fake_fetch, sleep=fake_sleep, raw_dir=tmp_path, now=lambda: 0.0
    )
    source = "https://www.release.tdnet.info/inbs/081220261113580375.zip"
    _body, _url, filename, saved = await service.fetch_and_save_raw("4260", source)
    assert saved is not None
    assert saved == tmp_path / "42600" / "081220261113580375.zip"
    assert saved.read_bytes() == b"PK\x03\x04raw"
    assert filename == "081220261113580375.zip"
    # 同一ファイル名の再取得は既存ファイルを保持する（上書きしない）
    await service.fetch_and_save_raw("4260", source)
    assert saved.read_bytes() == b"PK\x03\x04raw"
