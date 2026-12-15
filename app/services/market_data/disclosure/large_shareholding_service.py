"""EDINET 大量保有報告書の取得・抽出・蓄積サービス.

EDINET API（既存の ``EdinetAPIClient`` と同一の Subscription-Key を流用）で
書類一覧（``documents.json``）から大量保有報告書・変更報告書
（書類種別コード 350）および訂正版（360）を拾い、書類取得APIで XBRL ZIP を
取得して ``large_shareholding_event`` へ時点整合・追記専用に蓄積します。

- 抽出できない書類・項目は欠損として集計し、黙って落としません。
- 訂正版（360）は親書類（``parent_doc_id``）を参照する新レコードとして追加し、
  旧レコードは上書きしません。
- 取下げ済み書類（withdrawalStatus に「取下げ」を含む）は対象外として数えます。

書類種別コードの根拠: 金融庁 EDINET API 仕様書（ESE140206.pdf）4-1 参考資料
「書類種別コード」表（350=大量保有報告書 / 360=訂正大量保有報告書）。
API キーは既存設定 ``EDINET_SUBSCRIPTION_KEY`` を流用します（新規設定なし）。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure import (
    LARGE_SHAREHOLDING_EXTRACT_VERSION,
    LargeShareholdingEvent,
)
from app.repositories.market_data.disclosure.large_shareholding_event_repository import (
    LargeShareholdingEventRepository,
)
from app.services.data_synchronization.market_data.edinet.common.doc_types import (
    is_withdrawn,
)
from app.services.market_data.disclosure.large_shareholding_extractor import (
    ExtractedReport,
    LargeShareholdingExtractionResult,
    extract_shareholding_from_zip,
    extracted_to_event_kwargs,
)

logger = logging.getLogger(__name__)

# 対象書類種別コード（公式仕様書 ESE140206.pdf の書類種別コード表で確認済み）。
DOC_TYPE_LARGE_SHAREHOLDING = "350"
DOC_TYPE_LARGE_SHAREHOLDING_CORRECTION = "360"
TARGET_DOC_TYPE_CODES = (DOC_TYPE_LARGE_SHAREHOLDING, DOC_TYPE_LARGE_SHAREHOLDING_CORRECTION)

# 提出日時の解析で使う形式（documents.json の submitDateTime、例: "2026-12-15 09:30"）。
_SUBMIT_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")


@dataclass
class LargeShareholdingBatchResult:
    """大量保有報告書一括処理の集計結果（欠損を数えます）."""

    documents_processed: int = 0
    records_inserted: int = 0
    records_skipped_duplicate: int = 0
    documents_skipped_withdrawn: int = 0
    missing_by_doc: dict[str, list[str]] = field(default_factory=dict)
    failed_documents: dict[str, str] = field(default_factory=dict)
    stopped_early: bool = False

    @property
    def missing_total_count(self) -> int:
        """欠損項目の総数（書類×項目）。"""
        return sum(len(v) for v in self.missing_by_doc.values())

    @property
    def error_count(self) -> int:
        """抽出失敗した書類件数。"""
        return len(self.failed_documents)


def parse_submit_datetime(value: Any) -> Optional[datetime]:
    """documents.json の submitDateTime を datetime に変換します.

    ``YYYY-MM-DD hh:mm`` 形式（仕様書）および ``YYYY-MM-DD hh:mm:ss`` 形式に対応します。
    解析できない場合は None（欠損として呼び出し側で集計します）。
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in _SUBMIT_DATETIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    # 'T' 区切りの ISO 形式にも対応します。
    try:
        return datetime.fromisoformat(text.replace("Z", ""))
    except ValueError:
        return None


def is_large_shareholding_doc(doc: dict[str, Any]) -> bool:
    """書類が大量保有報告書（350）または訂正版（360）かどうか."""
    code = str(doc.get("docTypeCode") or "").strip()
    return code in TARGET_DOC_TYPE_CODES


def _normalize_sec_code(value: Any) -> Optional[str]:
    """証券コードを4桁に正規化します（5桁提出の場合は先頭4桁）."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 4 and text[:4].isdigit():
        return text[:4]
    return text


# 既定の取得間隔の下限（秒）。EDINET への過負荷を避けるため 0.5 秒を下限とします
# （決算短信・業績修正の取得サービスと同じ規約）。
MIN_INTERVAL_SECONDS = 0.5
DEFAULT_TIMEOUT_SECONDS = 60

# fetcher の型: (doc_id) -> ZIP バイト列（テスト注入用）。
FetchZipFunc = Callable[[str], Awaitable[bytes]]
SleepFunc = Callable[[float], Awaitable[None]]


class LargeShareholdingService:
    """大量保有報告書 XBRL の取得・抽出・保存サービス."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        min_interval_seconds: float = MIN_INTERVAL_SECONDS,
        fetch_zip: Optional[FetchZipFunc] = None,
        sleep: Optional[SleepFunc] = None,
    ):
        """セッションを受け取り初期化します.

        Args:
            session: DBセッション
            min_interval_seconds: 取得間隔の下限（秒）。0.5未満にはしません。
            fetch_zip: テスト注入用 ZIP 取得関数（既定は EDINET API クライアント）
            sleep: テスト注入用 sleep（既定は asyncio.sleep）
        """
        self.session = session
        self.min_interval_seconds = max(float(min_interval_seconds), MIN_INTERVAL_SECONDS)
        self._fetch_zip = fetch_zip
        self._sleep = sleep or asyncio.sleep
        self.repository = LargeShareholdingEventRepository(session)
        self._last_fetch_at: Optional[float] = None

    async def _throttle(self) -> None:
        """前回取得からの間隔が最低間隔以上になるよう待機します."""
        import time

        now = time.monotonic()
        if self._last_fetch_at is not None:
            wait = self.min_interval_seconds - (now - self._last_fetch_at)
            if wait > 0:
                await self._sleep(wait)
        self._last_fetch_at = time.monotonic()

    async def _default_fetch_zip(self, doc_id: str) -> bytes:
        """既存 EDINET API クライアント流用の既定フェッチ（Subscription-Key は既存設定）."""
        from app.services.data_synchronization.market_data.edinet.common.api_client import (
            EdinetAPIClient,
        )

        await self._throttle()
        client = EdinetAPIClient()
        return await client.download_document(doc_id, doc_type=1)

    async def _fetch_zip_bytes(self, doc_id: str) -> bytes:
        """ZIP を取得します（注入フェッチ優先、既定は EDINET API）."""
        if self._fetch_zip is not None:
            await self._throttle()
            return await self._fetch_zip(doc_id)
        return await self._default_fetch_zip(doc_id)

    def _extract_version(self) -> str:
        """現在の抽出バージョンを返します（重複判定用）."""
        return LARGE_SHAREHOLDING_EXTRACT_VERSION

    async def process_document(
        self, doc: dict[str, Any]
    ) -> tuple[list[LargeShareholdingEvent], LargeShareholdingExtractionResult]:
        """単一書類（documents.json の1件）から報告レコードを作成・追記します.

        Args:
            doc: documents.json の results の1件（docID / docTypeCode /
                submitDateTime / secCode / parentDocID 等を含む辞書）

        Returns:
            (挿入または既存のレコード一覧, 抽出結果)
        """
        doc_id = str(doc.get("docID") or "").strip()
        if not doc_id:
            result = LargeShareholdingExtractionResult(error="Missing docID")
            return [], result

        body = await self._fetch_zip_bytes(doc_id)
        doc_type_code = str(doc.get("docTypeCode") or DOC_TYPE_LARGE_SHAREHOLDING).strip()
        extraction = extract_shareholding_from_zip(body, doc_type_code=doc_type_code)
        if not extraction.is_success or extraction.report is None:
            logger.warning(
                "Large shareholding extraction failed doc_id=%s error=%s",
                doc_id,
                extraction.error,
            )
            return [], extraction

        report: ExtractedReport = extraction.report
        submitted_at = parse_submit_datetime(doc.get("submitDateTime"))
        if submitted_at is None:
            result = LargeShareholdingExtractionResult(
                report=report,
                missing_fields=[*extraction.missing_fields, "submitted_at"],
                error="Missing or unparsable submitDateTime",
            )
            return [], result

        # 証券コードは XBRL（SecurityCodeOfIssuer）を優先し、無ければ一覧の secCode。
        sec_code = _normalize_sec_code(report.sec_code) or _normalize_sec_code(doc.get("secCode"))
        if not sec_code:
            result = LargeShareholdingExtractionResult(
                report=report,
                missing_fields=[*extraction.missing_fields, "sec_code"],
                error="Missing issuer security code",
            )
            return [], result

        parent_doc_id = doc.get("parentDocID")
        parent_doc_id_str = str(parent_doc_id).strip() if parent_doc_id else None
        if parent_doc_id_str == "":
            parent_doc_id_str = None
        doc_description_raw = doc.get("docDescription")
        doc_description = str(doc_description_raw) if doc_description_raw else None
        source_url = (
            f"https://api.edinet-fsa.go.jp/api/v2/documents/{doc_id}?type=1"
        )

        records: list[LargeShareholdingEvent] = []
        for holder in report.shareholders:
            records.append(
                LargeShareholdingEvent(
                    **extracted_to_event_kwargs(
                        report,
                        holder,
                        doc_id=doc_id,
                        doc_type_code=doc_type_code,
                        sec_code=sec_code,
                        submitted_at=submitted_at,
                        parent_doc_id=parent_doc_id_str,
                        doc_description=doc_description,
                        source_document_url=source_url,
                    )
                )
            )

        inserted = await self.repository.insert_ignoring_duplicates(records)
        await self.session.commit()
        if inserted:
            return inserted, extraction
        existing = await self.repository.find_by_doc_id_and_version(
            doc_id, LARGE_SHAREHOLDING_EXTRACT_VERSION
        )
        return existing, extraction

    async def process_documents(
        self, docs: list[dict[str, Any]]
    ) -> LargeShareholdingBatchResult:
        """複数の書類を順次処理し、欠損を集計します.

        取下げ済み書類は処理せず ``documents_skipped_withdrawn`` に数えます。
        1件の失敗で全体は止めません（欠損として集計します）。

        Args:
            docs: 処理対象書類一覧（documents.json の results 形式）

        Returns:
            集計結果
        """
        summary = LargeShareholdingBatchResult()
        for doc in docs:
            doc_id = str(doc.get("docID") or "").strip() or "<unknown>"
            if is_withdrawn(doc):
                summary.documents_skipped_withdrawn += 1
                continue
            if not is_large_shareholding_doc(doc):
                # 一覧取得側で絞り込み済み前提ですが、念のため対象外も数えます。
                continue

            # 重複判定は identity map の目印に頼らず、処理前にDBへ直接問い合わせます。
            already_existed = bool(
                await self.repository.find_by_doc_id_and_version(
                    doc_id, self._extract_version()
                )
            ) if doc_id != "<unknown>" else False
            try:
                records, extraction = await self.process_document(doc)
            except Exception as exc:  # noqa: BLE001 - 1件失敗で全体を止めません
                logger.exception("Large shareholding processing failed doc_id=%s", doc_id)
                summary.failed_documents[doc_id] = str(exc)
                continue

            summary.documents_processed += 1
            if extraction.missing_fields:
                summary.missing_by_doc[doc_id] = list(extraction.missing_fields)
            if extraction.error:
                summary.failed_documents[doc_id] = extraction.error
            if records and extraction.is_success:
                if already_existed:
                    summary.records_skipped_duplicate += len(records)
                else:
                    summary.records_inserted += len(records)
        return summary

    async def fetch_and_process_date(
        self,
        target_date: date,
        *,
        api_client: Any = None,
    ) -> LargeShareholdingBatchResult:
        """指定日の書類一覧から大量保有報告書を拾って処理します.

        既存の ``EdinetAPIClient.search_documents``（同一 Subscription-Key）を
        流用します。遡及取得の実実行は本基盤では行いません（運用時のみ使用）。

        Args:
            target_date: 書類一覧APIの日付（提出日）
            api_client: テスト注入用クライアント（search_documents を持つこと）

        Returns:
            集計結果
        """
        if api_client is None:
            from app.services.data_synchronization.market_data.edinet.common.api_client import (
                EdinetAPIClient,
            )

            api_client = EdinetAPIClient()
        docs = await api_client.search_documents(target_date, doc_type=2)
        targets = [
            d for d in docs if is_large_shareholding_doc(d) and not is_withdrawn(d)
        ]
        return await self.process_documents(targets)
