"""JPX 銘柄別信用取引残高 PDF の取得フェッチャー.

JPX 公式サイトの公表ページから利用可能な PDF を列挙し、
``YYYYMMDD_mtall.pdf`` をダウンロードします。

- 取得間隔の最小値を守ります（既定 1 秒、``MARGIN_MIN_INTERVAL_SECONDS``）。
- 403 / 429 は指数バックオフで再試行し、それでも失敗した場合は停止用の
  例外（``JpxMarginRateLimitError``）を送出します。呼び出し側はバッチを
  止めてください。
- ネットワークエラー・5xx はリトライ後に ``JpxMarginFetchError`` を送出します。
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date
from typing import Dict, Optional

import aiohttp

from app.exceptions.external_api import JPXAPIError
from app.utils.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

#: 公表ページ（銘柄別信用取引残高）
JPX_MARGIN_INDEX_URL = "https://www.jpx.co.jp/markets/statistics-equities/margin/01.html"

#: 日次 PDF のリンクパターン（相対 URL とファイル名）
_MTALL_HREF_RE = re.compile(r'href="([^"]*?(\d{8})_mtall\.pdf)"')
#: リンク行の「YYYY年M月D日申込分」ラベル
_ROW_LABEL_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日申込分")

#: 取得間隔の絶対下限（秒）。設定・引数でこれ未満を指定されても守ります。
MIN_FETCH_INTERVAL_SECONDS = 1.0

#: 既定のタイムアウト（秒）
DEFAULT_TIMEOUT_SECONDS = 60.0
#: 既定のリトライ回数（403/429・5xx・ネットワークエラー）
DEFAULT_MAX_RETRIES = 3
#: バックオフの初期待機（秒）。リトライごとに倍にします。
DEFAULT_BACKOFF_SECONDS = 5.0
#: User-Agent（JPX は素性が分かる UA を推奨）
USER_AGENT = "stock-investment-analyzer/0.1 (+margin-balance-collector)"


class JpxMarginFetchError(JPXAPIError):
    """JPX 信用取引残高 PDF の取得失敗."""

    default_message = "JPX margin balance fetch failed"
    default_error_code = "JPX_MARGIN_FETCH_ERROR"


class JpxMarginRateLimitError(JpxMarginFetchError):
    """403/429 が続き中止すべき状態（バックオフ後も拒否された）."""

    default_message = "JPX margin balance fetch rate limited"
    default_error_code = "JPX_MARGIN_RATE_LIMITED"


class JpxMarginAvailabilityError(JpxMarginFetchError):
    """公表ページに日付が無い・指定日が無い等、取得前提が崩れている状態.

    黙って0件成功にせず、呼び出し側（バッチ）を異常終了させるために使います。
    """

    default_message = "JPX margin balance PDF is unavailable"
    default_error_code = "JPX_MARGIN_UNAVAILABLE"


@dataclass(frozen=True)
class JpxMarginPdf:
    """公表ページに載っている日次 PDF の1件."""

    target_date: date
    url: str


class JpxMarginFetcher:
    """JPX 信用取引残高 PDF の取得クラス."""

    def __init__(
        self,
        min_interval: Optional[float] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff: float = DEFAULT_BACKOFF_SECONDS,
        index_url: str = JPX_MARGIN_INDEX_URL,
    ) -> None:
        """初期化.

        Args:
            min_interval: 取得間隔の最小値（秒）。未指定時は設定値。
            timeout: 1リクエストのタイムアウト（秒）
            max_retries: 失敗時の最大リトライ回数
            backoff: バックオフの初期待機（秒）
            index_url: 公表ページの URL
        """
        settings = get_settings()
        requested = (
            min_interval
            if min_interval is not None
            else float(settings.MARGIN_MIN_INTERVAL_SECONDS)
        )
        # どの経路（設定・引数）から指定されても 1 秒未満では取得しない
        if requested < MIN_FETCH_INTERVAL_SECONDS:
            logger.warning(
                "JPX margin fetch interval %.2fs is below the 1s minimum; using 1s",
                requested,
            )
            requested = MIN_FETCH_INTERVAL_SECONDS
        self.min_interval = requested
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.index_url = index_url
        self._last_fetch_monotonic: Optional[float] = None

    async def _throttle(self) -> None:
        """前回取得から min_interval 秒経過するまで待ちます."""
        loop = asyncio.get_running_loop()
        if self._last_fetch_monotonic is not None:
            elapsed = loop.time() - self._last_fetch_monotonic
            wait = self.min_interval - elapsed
            if wait > 0:
                await asyncio.sleep(wait)
        self._last_fetch_monotonic = loop.time()

    async def _get(
        self, session: aiohttp.ClientSession, url: str
    ) -> bytes:
        """GET して bytes を返します（403/429 はバックオフ後に中止）."""
        last_status: Optional[int] = None
        for attempt in range(self.max_retries + 1):
            await self._throttle()
            try:
                async with session.get(
                    url, timeout=aiohttp.ClientTimeout(total=self.timeout)
                ) as resp:
                    if resp.status == 200:
                        return await resp.read()
                    last_status = resp.status
                    if resp.status in (403, 429):
                        wait = self.backoff * (2**attempt)
                        logger.warning(
                            "JPX margin fetch got %d for %s (attempt %d/%d), backoff %.1fs",
                            resp.status,
                            url,
                            attempt + 1,
                            self.max_retries + 1,
                            wait,
                        )
                        if attempt < self.max_retries:
                            await asyncio.sleep(wait)
                        continue
                    if resp.status >= 500:
                        wait = self.backoff * (2**attempt)
                        logger.warning(
                            "JPX margin fetch got %d for %s (attempt %d/%d), retry in %.1fs",
                            resp.status,
                            url,
                            attempt + 1,
                            self.max_retries + 1,
                            wait,
                        )
                        if attempt < self.max_retries:
                            await asyncio.sleep(wait)
                        continue
                    raise JpxMarginFetchError(
                        message=f"unexpected status {resp.status} for {url}"
                    )
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                # aiohttp のタイムアウトは asyncio.TimeoutError で届くため併せて扱う
                wait = self.backoff * (2**attempt)
                logger.warning(
                    "JPX margin fetch error for %s (attempt %d/%d): %s",
                    url,
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(wait)
                else:
                    raise JpxMarginFetchError(message=f"network error for {url}: {exc}") from exc
        if last_status in (403, 429):
            raise JpxMarginRateLimitError(
                message=f"rate limited ({last_status}) for {url}; stop the batch"
            )
        raise JpxMarginFetchError(
            message=f"failed to fetch {url} (last status {last_status})"
        )

    async def list_available(self) -> Dict[date, JpxMarginPdf]:
        """公表ページから取得可能な日次 PDF を列挙します.

        Returns:
            dict[date, JpxMarginPdf]: 対象日をキーにした PDF 一覧
        """
        async with aiohttp.ClientSession(
            headers={"User-Agent": USER_AGENT}
        ) as session:
            body = await self._get(session, self.index_url)
        html = body.decode("utf-8", errors="replace")
        return parse_index_html(html, self.index_url)

    async def fetch_pdf(self, url: str) -> bytes:
        """PDF 本体を取得します.

        Args:
            url: PDF の絶対 URL

        Returns:
            bytes: PDF バイト列

        Raises:
            JpxMarginRateLimitError: 403/429 が続き中止すべき場合
            JpxMarginFetchError: その他の取得失敗
        """
        async with aiohttp.ClientSession(
            headers={"User-Agent": USER_AGENT}
        ) as session:
            return await self._get(session, url)


def parse_index_html(html: str, base_url: str = JPX_MARGIN_INDEX_URL) -> Dict[date, JpxMarginPdf]:
    """公表ページの HTML から日次 PDF リンクを抽出します.

    リンクは ``<tr>`` 行ごとに「YYYY年M月D日申込分」ラベルと
    ``YYYYMMDD_mtall.pdf`` の href が対になっているため、行単位で対応付けます。
    行単位で取れない場合はファイル名の日付を使います。

    Args:
        html: 公表ページの HTML
        base_url: 相対 URL を解決する基準 URL

    Returns:
        dict[date, JpxMarginPdf]: 対象日をキーにした PDF 一覧（同日は重複排除）
    """
    from urllib.parse import urljoin

    base_dir = base_url.rsplit("/", 1)[0] + "/"
    result: Dict[date, JpxMarginPdf] = {}
    for row_html in re.findall(r"<tr.*?</tr>", html, re.S):
        href_match = _MTALL_HREF_RE.search(row_html)
        if not href_match:
            continue
        href, ymd = href_match.group(1), href_match.group(2)
        file_date = date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        label_match = _ROW_LABEL_RE.search(row_html)
        if label_match:
            target = date(
                int(label_match.group(1)),
                int(label_match.group(2)),
                int(label_match.group(3)),
            )
        else:
            target = file_date
        if target != file_date:
            logger.warning(
                "JPX margin index label date %s differs from file date %s; using label",
                target,
                file_date,
            )
        result.setdefault(target, JpxMarginPdf(target_date=target, url=urljoin(base_dir, href)))
    return result
