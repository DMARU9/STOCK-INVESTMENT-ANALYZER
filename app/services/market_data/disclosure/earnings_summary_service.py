"""決算短信サマリー取得・抽出・蓄積サービス.

JPX恒久アーカイブから決算短信 XBRL ZIP を取得し、サマリーを抽出して
``earnings_summary_snapshot`` へ追記専用に蓄積します。

- 抽出できない銘柄・項目は欠損として集計し、黙って落としません。
- 訂正開示は新しい ``disclosure_event`` 行として追加され、スナップショットも
  新規行として追加されます（旧行は上書きしません）。
- 403/429 のレート制限時は処理を止めます（``JpxRateLimitError`` を伝播）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import (
    EXTRACT_KIND_EARNINGS_SUMMARY,
    EXTRACT_VERSION,
    DisclosureEvent,
    EarningsSummarySnapshot,
)
from app.repositories.market_data.disclosure.disclosure_extraction_failure_repository import (
    DisclosureExtractionFailureRepository,
)
from app.repositories.market_data.disclosure.earnings_summary_snapshot_repository import (
    EarningsSummarySnapshotRepository,
)
from app.services.market_data.disclosure.earnings_summary_extractor import (
    ExtractionResult,
    extract_summary_from_zip,
    extracted_to_snapshot_kwargs,
)
from app.services.market_data.disclosure.jpx_archive_service import (
    JpxArchiveService,
    JpxRateLimitError,
)

logger = logging.getLogger(__name__)


@dataclass
class EarningsSummaryBatchResult:
    """決算短信サマリー一括処理の集計結果（欠損を数えます）."""

    events_processed: int = 0
    snapshots_inserted: int = 0
    snapshots_skipped_duplicate: int = 0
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


class EarningsSummaryService:
    """決算短信サマリー XBRL の取得・抽出・保存サービス."""

    def __init__(self, session: AsyncSession, archive_service: JpxArchiveService):
        """セッションとアーカイブサービスを受け取ります.

        Args:
            session: DBセッション
            archive_service: JPX恒久アーカイブ取得サービス
        """
        self.session = session
        self.archive_service = archive_service
        self.repository = EarningsSummarySnapshotRepository(session)
        self.failure_repository = DisclosureExtractionFailureRepository(session)

    async def _record_failure(self, event: DisclosureEvent, error_message: str) -> None:
        """抽出失敗を失敗記録テーブルへ追記します（1件失敗で全体を止めません）."""
        if event.id is None:  # pragma: no cover - 保存済み前提
            return
        try:
            await self.failure_repository.record_failure(
                int(event.id),
                EXTRACT_KIND_EARNINGS_SUMMARY,
                error_message,
                extract_version=EXTRACT_VERSION,
                disclosed_at=event.disclosed_at,
            )
            await self.session.commit()
        except Exception:  # noqa: BLE001 - 記録失敗で本処理を止めません
            logger.exception(
                "Failed to record extraction failure event_id=%s", event.id
            )

    async def process_event(
        self, event: DisclosureEvent
    ) -> tuple[Optional[EarningsSummarySnapshot], ExtractionResult]:
        """単一の開示イベントからサマリースナップショットを作成・追記します.

        XBRL URL の無いイベントは ``error`` 付きの結果を返します
        （欠損として集計されます）。

        Args:
            event: 対象の開示イベント（DBに保存済み）

        Returns:
            (挿入されたスナップショット or None, 抽出結果)
        """
        if not event.xbrl_url:
            result = ExtractionResult(error="No XBRL URL for disclosure event")
            return None, result

        body, jpx_url, _filename, _saved = await self.archive_service.fetch_and_save_raw(
            event.sec_code, event.xbrl_url
        )
        extraction = extract_summary_from_zip(body)
        if not extraction.is_success or extraction.summary is None:
            # 訂正ZIP（Summaryなし）等は欠損として扱います。
            logger.warning(
                "Earnings summary extraction failed sec=%s event_id=%s error=%s",
                event.sec_code,
                event.id,
                extraction.error,
            )
            return None, extraction

        snapshot = EarningsSummarySnapshot(
            **extracted_to_snapshot_kwargs(
                extraction.summary,
                disclosure_event_id=int(event.id),
                sec_code=event.sec_code,
                disclosed_at=event.disclosed_at,
                source_xbrl_url=jpx_url,
            )
        )
        inserted = await self.repository.insert_ignoring_duplicates([snapshot])
        await self.session.commit()
        if inserted:
            return inserted[0], extraction
        # 既存（同一イベント＋抽出バージョン）があればそれを返します。
        existing = await self.repository.find_by_event_and_version(
            int(event.id), snapshot.extract_version
        )
        return existing, extraction

    async def process_events(self, events: list[DisclosureEvent]) -> EarningsSummaryBatchResult:
        """複数の開示イベントを順次処理し、欠損を集計します.

        レート制限（403/429）が発生したら残りを処理せず停止します。

        Args:
            events: 処理対象イベント一覧（保存済みの DisclosureEvent）

        Returns:
            集計結果
        """
        summary = EarningsSummaryBatchResult()
        for event in events:
            if event.id is None:  # pragma: no cover - 保存済み前提
                summary.failed_events[-1] = "Unsaved disclosure event"
                continue
            try:
                snapshot, extraction = await self.process_event(event)
            except JpxRateLimitError:
                logger.warning("JPX rate limit reached; stopping batch at event_id=%s", event.id)
                summary.stopped_early = True
                break
            except Exception as exc:  # noqa: BLE001 - 1件失敗で全体を止めません
                logger.exception(
                    "Earnings summary processing failed sec=%s event_id=%s",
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
            if snapshot is not None and extraction.is_success:
                summary.snapshots_inserted += 1
        return summary
