"""JPX 恒久アーカイブ取得サービス.

やのしん一覧の ``url_xbrl`` / ``document_url`` からファイル名を取り出し、
JPX 恒久 URL ``https://www2.jpx.co.jp/disc/{code5}/{filename}`` で
決算短信 XBRL ZIP を取得します。ratelimit とバックオフを守り、
生 XBRL は設定した保存先に保存します（容量が許す範囲）。

設計（backtest-data-foundation-design.md 第5節・7節）:
- 最低 0.5 秒間隔で取得する（既定）。
- 403 / 429 が返ったらバックオフして停止します（無理に続行しません）。
- 生 XBRL 保存先は設定可能（``EARNINGS_XBRL_RAW_DIR``）。未設定（空文字）の
  場合は保存しません。
- 遡及取得の実実行は本基盤では行いません（コードとテストのみ）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse

import aiohttp

logger = logging.getLogger(__name__)

JPX_ARCHIVE_BASE_URL = "https://www2.jpx.co.jp/disc"
TRUSTED_JPX_HOST = "www2.jpx.co.jp"

# 取得間隔（秒）の下限。設計の決めごと「最低0.5秒間隔」。
MIN_INTERVAL_SECONDS = 0.5
DEFAULT_TIMEOUT_SECONDS = 60
DEFAULT_MAX_BYTES = 60 * 1024 * 1024

# 403/429 時のバックオフ（秒）。指数で伸ばし、最大で停止します。
BACKOFF_SECONDS = (5.0, 15.0, 45.0)

FetchBytes = Callable[[str], Awaitable[tuple[int, bytes]]]

SleepFunc = Callable[[float], Awaitable[None]]


def normalize_sec_code5(sec_code: str) -> str:
    """4桁証券コードをやのしん形式の5桁（末尾0）コードに変換します.

    例: ``7203`` -> ``72030``。既に5桁の場合はそのまま返します。
    """
    code = sec_code.strip()
    if len(code) == 4 and code.isdigit():
        return code + "0"
    return code


# 恒久アーカイブから取得できる文書の拡張子（XBRL ZIP と自己株式取得 PDF）。
ARCHIVE_DOCUMENT_SUFFIXES = (".zip", ".xbrl", ".xml", ".pdf")


def extract_archive_filename(url: str) -> Optional[str]:
    """やのしん/TDnet URLから恒久アーカイブのファイル名を取り出します.

    ``https://webapi.yanoshin.jp/rd.php?https://www.release.tdnet.info/inbs/xxx.zip``
    のようなラッパーURLにも対応します。XBRL ZIP のほか、自己株式取得開示の
    PDF も対象です。

    Args:
        url: 取得元の文書 URL

    Returns:
        ファイル名（例: ``081220261113580375.zip``）。取れない場合は None
    """
    if not url:
        return None
    target = url.strip()
    # やのしん rd.php ラッパー: ? 以降が実URL
    if "?" in target:
        query = target.split("?", 1)[1]
        if query.startswith("http"):
            target = query
    parsed = urlparse(target)
    path = parsed.path.rstrip("/")
    filename = path.rsplit("/", 1)[-1] if path else ""
    if filename.lower().endswith(ARCHIVE_DOCUMENT_SUFFIXES):
        return filename
    return None


def extract_xbrl_filename(url: str) -> Optional[str]:
    """やのしん/TDnet URLから XBRL ZIP ファイル名を取り出します.

    PDF は対象外です（決算短信・業績修正の XBRL 取得用）。

    Args:
        url: 取得元の XBRL URL

    Returns:
        ファイル名（例: ``081220261113580375.zip``）。取れない場合は None
    """
    filename = extract_archive_filename(url)
    if filename is None or filename.lower().endswith(".pdf"):
        return None
    return filename


def build_jpx_archive_url(sec_code: str, filename: str) -> str:
    """JPX恒久アーカイブ URL を構築します.

    Args:
        sec_code: 4桁または5桁証券コード
        filename: XBRL ZIP ファイル名

    Returns:
        ``https://www2.jpx.co.jp/disc/{code5}/{filename}``
    """
    return f"{JPX_ARCHIVE_BASE_URL}/{normalize_sec_code5(sec_code)}/{filename}"


def build_jpx_archive_url_from_source_url(sec_code: str, source_url: str) -> Optional[str]:
    """取得元 URL から JPX恒久 URL を構築します（取れない場合は None）."""
    filename = extract_xbrl_filename(source_url)
    if not filename:
        return None
    return build_jpx_archive_url(sec_code, filename)


def build_jpx_archive_document_url_from_source_url(
    sec_code: str, source_url: str
) -> Optional[str]:
    """取得元 URL から JPX恒久 URL を構築します（PDF も対象。取れない場合は None）."""
    filename = extract_archive_filename(source_url)
    if not filename:
        return None
    return build_jpx_archive_url(sec_code, filename)


class JpxArchiveFetchError(RuntimeError):
    """JPX恒久アーカイブの取得失敗（403/429含む）."""


class JpxRateLimitError(JpxArchiveFetchError):
    """403/429 によるレート制限（バックオフ停止対象）."""


async def _default_fetch_bytes(url: str) -> tuple[int, bytes]:
    """既定の取得実装（aiohttp）.

    Returns:
        (HTTPステータス, レスポンスバイト列)
    """
    timeout = aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT_SECONDS)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; STOCK-INVESTMENT-ANALYZER/0.1)"}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(url) as response:
            body = await response.read()
            return response.status, body


class JpxArchiveService:
    """JPX恒久アーカイブから決算短信 XBRL ZIPを取得するサービス.

    最低間隔を守り、403/429 の場合はバックオフして ``JpxRateLimitError``
    を上げます（呼び出し側は停止する想定です）。
    """

    def __init__(
        self,
        *,
        min_interval_seconds: float = MIN_INTERVAL_SECONDS,
        max_bytes: int = DEFAULT_MAX_BYTES,
        fetch_bytes: Optional[FetchBytes] = None,
        sleep: Optional[SleepFunc] = None,
        raw_dir: Optional[Path] = None,
        now: Optional[Callable[[], float]] = None,
    ):
        """サービスを初期化します.

        Args:
            min_interval_seconds: 取得間隔の下限（秒）。0.5未満にはしません。
            max_bytes: 受け付け上限バイト数（超過時は取得失敗として扱います）
            fetch_bytes: テスト注入用フェッチ関数（既定は aiohttp）
            sleep: テスト注入用 sleep（既定は asyncio.sleep）
            raw_dir: 生 XBRL の保存先。None の場合は保存しません
            now: テスト注入用時計（既定は time.monotonic）
        """
        self.min_interval_seconds = max(float(min_interval_seconds), MIN_INTERVAL_SECONDS)
        self.max_bytes = max_bytes
        self._fetch_bytes = fetch_bytes or _default_fetch_bytes
        self._sleep = sleep or asyncio.sleep
        self.raw_dir = raw_dir
        self._now = now or time.monotonic
        self._last_fetch_at: Optional[float] = None

    async def _throttle(self) -> None:
        """前回取得からの間隔が最低間隔以上になるよう待機します."""
        if self._last_fetch_at is None:
            return
        elapsed = self._now() - self._last_fetch_at
        wait = self.min_interval_seconds - elapsed
        if wait > 0:
            await self._sleep(wait)

    async def fetch_archive_zip(self, sec_code: str, source_url: str) -> tuple[bytes, str, str]:
        """JPX恒久アーカイブから XBRL ZIP を取得します.

        Args:
            sec_code: 証券コード（4桁）
            source_url: やのしん/TDnet の XBRL URL（ファイル名の抽出に使用）

        Returns:
            (ZIPバイト列, 取得元JPX URL, ZIP内ファイル名)

        Raises:
            JpxArchiveFetchError: URLを構築できない／HTTPエラー等
            JpxRateLimitError: 403/429（バックオフ後も続く場合）
        """
        jpx_url = build_jpx_archive_url_from_source_url(sec_code, source_url)
        if jpx_url is None:
            raise JpxArchiveFetchError(
                f"Cannot build JPX archive URL from source URL: {source_url!r}"
            )
        filename = extract_xbrl_filename(source_url) or ""

        last_error: Optional[Exception] = None
        for attempt in range(len(BACKOFF_SECONDS) + 1):
            await self._throttle()
            self._last_fetch_at = self._now()
            try:
                status, body = await self._fetch_bytes(jpx_url)
            except Exception as exc:  # noqa: BLE001 - 取得失敗として包みます
                last_error = exc
                logger.warning("JPX archive fetch failed (url=%s): %s", jpx_url, exc)
                if attempt < len(BACKOFF_SECONDS):
                    await self._sleep(BACKOFF_SECONDS[attempt])
                    continue
                raise JpxArchiveFetchError(f"Failed to fetch {jpx_url}: {exc}") from exc

            if status in (403, 429):
                logger.warning(
                    "JPX archive rate limited status=%s url=%s attempt=%s",
                    status,
                    jpx_url,
                    attempt,
                )
                if attempt < len(BACKOFF_SECONDS):
                    await self._sleep(BACKOFF_SECONDS[attempt])
                    continue
                raise JpxRateLimitError(f"JPX archive rate limited (status={status}): {jpx_url}")
            if status != 200:
                raise JpxArchiveFetchError(f"JPX archive fetch failed status={status}: {jpx_url}")
            if len(body) > self.max_bytes:
                raise JpxArchiveFetchError(
                    f"JPX archive response too large ({len(body)} bytes): {jpx_url}"
                )
            if not body:
                raise JpxArchiveFetchError(f"Empty JPX archive response: {jpx_url}")
            return body, jpx_url, filename

        # 到達しないはずですが、型のために残します。
        raise JpxArchiveFetchError(f"Failed to fetch {jpx_url}: {last_error}")

    async def fetch_and_save_raw(
        self, sec_code: str, source_url: str, *, disclosed_at: Optional[datetime] = None
    ) -> tuple[bytes, str, str, Optional[Path]]:
        """XBRL ZIPを取得し、設定された保存先があれば生ファイルを保存します.

        Args:
            sec_code: 証券コード
            source_url: 取得元 XBRL URL
            disclosed_at: 保存ファイル名の判別補助（未使用時は保存名に含めません）

        Returns:
            (ZIPバイト列, JPX URL, ファイル名, 保存先パス or None)
        """
        body, jpx_url, filename = await self.fetch_archive_zip(sec_code, source_url)
        saved_path: Optional[Path] = None
        if self.raw_dir is not None:
            saved_path = self.save_raw_zip(sec_code, filename, body)
        return body, jpx_url, filename, saved_path

    def save_raw_zip(self, sec_code: str, filename: str, body: bytes) -> Path:
        """生 XBRL ZIP を保存先に書き出します.

        年/月/証券コードの階層に分け、同一ファイル名の再保存は上書きせず
        既存を保持します（生ファイルは再取得可能ですが、無駄な再書き込みを避けます）。

        Args:
            sec_code: 証券コード
            filename: ZIP ファイル名
            body: ZIP バイト列

        Returns:
            保存先パス
        """
        if self.raw_dir is None:  # pragma: no cover - fetch_and_save_raw で判定済み
            raise JpxArchiveFetchError("raw_dir is not configured")
        safe_name = Path(filename).name or "archive.zip"
        dest_dir = self.raw_dir / normalize_sec_code5(sec_code)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / safe_name
        if not dest.exists():
            dest.write_bytes(body)
        return dest
