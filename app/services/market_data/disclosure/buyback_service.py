"""自己株式開示 PDF の取得・抽出・蓄積サービス.

自己株式開示には XBRL が存在しないため、開示イベントの
``document_url``（PDF）を取得し、``pdftotext -layout`` でテキスト化して
抽出します（2026-12-15 実測）。

- 取得元は JPX恒久アーカイブ（``https://www2.jpx.co.jp/disc/{code5}/{filename}``）
  です。決算短信と同じアーカイブ経路に合わせ、TDnet の短期保持 URL には
  依存しません。TDnet URL しか無い古いイベントは URL を構築できず、
  失敗として記録されます。
- 抽出できない開示・項目は欠損として集計し、黙って落としません。
  失敗した開示イベントは disclosure_extraction_failure に記録され、
  pending 判定から除外されます。
- 訂正開示は新しい disclosure_event 行として追加され、開示レコードも
  新規行として追加されます（旧行は上書きしません）。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import aiohttp
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import (
    BUYBACK_EXTRACT_VERSION,
    EXTRACT_KIND_BUYBACK,
    BuybackDisclosure,
    DisclosureEvent,
)
from app.repositories.market_data.disclosure.buyback_disclosure_repository import (
    BuybackDisclosureRepository,
)
from app.repositories.market_data.disclosure.disclosure_extraction_failure_repository import (
    DisclosureExtractionFailureRepository,
)
from app.services.market_data.disclosure.buyback_extractor import (
    BuybackExtractionResult,
    PdfToTextFunc,
    extract_buyback_from_pdf,
    extracted_to_buyback_kwargs,
    pdf_to_text_default,
)
from app.services.market_data.disclosure.jpx_archive_service import (
    build_jpx_archive_document_url_from_source_url,
)

logger = logging.getLogger(__name__)

# 現在の抽出バージョン（重複判定に使います。モデル定数と同一です）.
_CURRENT_EXTRACT_VERSION = BUYBACK_EXTRACT_VERSION

# 最低取得間隔（秒）。
MIN_INTERVAL_SECONDS = 0.5
DEFAULT_TIMEOUT_SECONDS = 60
DEFAULT_MAX_BYTES = 60 * 1024 * 1024

FetchBytes = Callable[[str], Awaitable[tuple[int, bytes]]]
SleepFunc = Callable[[float], Awaitable[None]]


class BuybackRateLimitError(RuntimeError):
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


@dataclass
class BuybackBatchResult:
    """自己株式開示一括処理の集計結果（欠損を数えます）."""

    events_processed: int = 0
    records_inserted: int = 0
    records_skipped_duplicate: int = 0
    missing_by_event: dict[int, list[str]] = field(default_factory=dict)
    failed_events: dict[int, str] = field(default_factory=dict)
    stopped_early: bool = False

    @property
    def missing_total_count(self) -> int:
        """欠損項目の総数（イベント×項目）。"""
        return sum(len(v) for v in self.missing_by_event.values())

    @property
    def error_count(self) -> int:
        """抽出失敗したイベント件数。"""
        return len(self.failed_events)


class BuybackService:
    """自己株式開示 PDF の取得・抽出・保存サービス."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        min_interval_seconds: float = MIN_INTERVAL_SECONDS,
        max_bytes: int = DEFAULT_MAX_BYTES,
        fetch_bytes: Optional[FetchBytes] = None,
        sleep: Optional[SleepFunc] = None,
        pdf_to_text: Optional[PdfToTextFunc] = None,
    ):
        """セッションを受け取り初期化します.

        Args:
            session: DBセッション
            min_interval_seconds: 取得間隔の下限（秒）。0.5未満にはしません。
            max_bytes: 受け付け上限バイト数（超過時は取得失敗として扱います）
            fetch_bytes: テスト注入用フェッチ関数（既定は aiohttp）
            sleep: テスト注入用 sleep（既定は asyncio.sleep）
            pdf_to_text: テスト注入用 PDF テキスト変換（既定は pdftotext）
        """
        self.session = session
        self.min_interval_seconds = max(float(min_interval_seconds), MIN_INTERVAL_SECONDS)
        self.max_bytes = max_bytes
        self._fetch_bytes = fetch_bytes or _default_fetch_bytes
        self._sleep = sleep or asyncio.sleep
        self._pdf_to_text = pdf_to_text or pdf_to_text_default
        self.repository = BuybackDisclosureRepository(session)
        self.failure_repository = DisclosureExtractionFailureRepository(session)
        self._last_fetch_at: Optional[float] = None

    async def _record_failure(self, event: DisclosureEvent, error_message: str) -> None:
        """抽出失敗を失敗記録テーブルへ追記します（1件失敗で全体を止めません）."""
        if event.id is None:  # pragma: no cover - 保存済み前提
            return
        try:
            await self.failure_repository.record_failure(
                int(event.id),
                EXTRACT_KIND_BUYBACK,
                error_message,
                extract_version=_CURRENT_EXTRACT_VERSION,
                disclosed_at=event.disclosed_at,
            )
            await self.session.commit()
        except Exception:  # noqa: BLE001 - 記録失敗で本処理を止めません
            logger.exception(
                "Failed to record extraction failure event_id=%s", event.id
            )

    async def _throttle(self) -> None:
        """前回取得からの間隔が最低間隔以上になるよう待機します."""
        import time

        now = time.monotonic()
        if self._last_fetch_at is not None:
            wait = self.min_interval_seconds - (now - self._last_fetch_at)
            if wait > 0:
                await self._sleep(wait)
        self._last_fetch_at = time.monotonic()

    async def _fetch_pdf(self, sec_code: str, source_url: str) -> bytes:
        """JPX恒久アーカイブから自己株式取得 PDF を取得します（403/429 はレート制限例外）.

        取得元は TDnet の短期保持 URL ではなく、決算短信と同じ JPX恒久アーカイブ
        （``https://www2.jpx.co.jp/disc/{code5}/{filename}``）です。TDnet URL
        しか無い古いイベントは URL を構築できず失敗として記録されます。

        Raises:
            BuybackRateLimitError: 403/429 の場合
            RuntimeError: その他の取得失敗の場合
        """
        url = build_jpx_archive_document_url_from_source_url(sec_code, source_url)
        if url is None:
            raise RuntimeError(f"Cannot build JPX archive URL from source URL: {source_url!r}")
        await self._throttle()
        status, body = await self._fetch_bytes(url)
        if status in (403, 429):
            raise BuybackRateLimitError(
                f"JPX archive PDF rate limited: status={status} url={url}"
            )
        if status != 200:
            raise RuntimeError(f"JPX archive PDF fetch failed: status={status} url={url}")
        if len(body) > self.max_bytes:
            raise RuntimeError(f"JPX archive PDF too large: {len(body)} bytes url={url}")
        return body

    def _extract_version(self) -> str:
        """現在の抽出バージョンを返します（重複判定用）.

        モデルの定数（FORECAST_REVISION_EXTRACT_VERSION / BUYBACK_EXTRACT_VERSION）を
        直接参照します。extracted_to_*_kwargs の既定値と同じ版です。
        """
        return _CURRENT_EXTRACT_VERSION

    async def process_event(
        self, event: DisclosureEvent
    ) -> tuple[Optional[BuybackDisclosure], BuybackExtractionResult]:
        """単一の開示イベントから自己株式レコードを作成・追記します.

        PDF URL の無いイベントは ``error`` 付きの結果を返します
        （欠損として集計されます）。

        Args:
            event: 対象の開示イベント（DBに保存済み）

        Returns:
            (挿入されたレコード or None, 抽出結果)
        """
        if not event.document_url:
            result = BuybackExtractionResult(error="No document URL for disclosure event")
            return None, result

        body = await self._fetch_pdf(event.sec_code, event.document_url)
        extraction = extract_buyback_from_pdf(
            body,
            title=event.title,
            category=event.category,
            pdf_to_text=self._pdf_to_text,
        )
        if not extraction.is_success or extraction.buyback is None:
            logger.warning(
                "Buyback extraction failed sec=%s event_id=%s error=%s",
                event.sec_code,
                event.id,
                extraction.error,
            )
            return None, extraction

        record = BuybackDisclosure(
            **extracted_to_buyback_kwargs(
                extraction.buyback,
                disclosure_event_id=int(event.id),
                sec_code=event.sec_code,
                disclosed_at=event.disclosed_at,
                source_document_url=event.document_url,
            )
        )
        inserted = await self.repository.insert_ignoring_duplicates([record])
        await self.session.commit()
        if inserted:
            return inserted[0], extraction
        existing = await self.repository.find_by_event_and_version(
            int(event.id), record.extract_version
        )
        return existing, extraction

    async def process_events(self, events: list[DisclosureEvent]) -> BuybackBatchResult:
        """複数の開示イベントを順次処理し、欠損を集計します.

        レート制限（403/429）が発生したら残りを処理せず停止します。

        Args:
            events: 処理対象イベント一覧（保存済みの DisclosureEvent）

        Returns:
            集計結果
        """
        summary = BuybackBatchResult()
        for event in events:
            if event.id is None:  # pragma: no cover - 保存済み前提
                summary.failed_events[-1] = "Unsaved disclosure event"
                continue
            # 重複判定は identity map の目印に頼らず、処理前にDBへ直接問い合わせます
            # （同一セッション内の再投入でも確実に区別できます）。
            already_existed = await self.repository.exists_for_event_and_version(
                int(event.id), self._extract_version()
            )
            try:
                record, extraction = await self.process_event(event)
            except BuybackRateLimitError:
                logger.warning(
                    "JPX archive PDF rate limit reached; stopping batch at event_id=%s",
                    event.id,
                )
                summary.stopped_early = True
                break
            except Exception as exc:  # noqa: BLE001 - 1件失敗で全体を止めません
                logger.exception(
                    "Buyback processing failed sec=%s event_id=%s",
                    event.sec_code,
                    event.id,
                )
                summary.failed_events[int(event.id)] = str(exc)
                await self._record_failure(event, str(exc))
                continue

            summary.events_processed += 1
            if extraction.missing_fields:
                summary.missing_by_event[int(event.id)] = list(extraction.missing_fields)
            if extraction.error:
                summary.failed_events[int(event.id)] = extraction.error
                await self._record_failure(event, extraction.error)
            # 処理前に既存行があった場合は重複排除として数えます（水増し防止）。
            if record is not None and extraction.is_success:
                if already_existed:
                    summary.records_skipped_duplicate += 1
                else:
                    summary.records_inserted += 1
        return summary
