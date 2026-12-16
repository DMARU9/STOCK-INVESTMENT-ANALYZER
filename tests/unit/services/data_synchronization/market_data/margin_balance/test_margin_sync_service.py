"""信用取引残高の同期サービス・フェッチャー・保存クラスの単体テスト.

- 公表ページ HTML のリンク抽出
- 取得対象日の選定（初回全件、直近の再確認）
- 403/429 でのバッチ中止
- 保存の冪等性（同一 SHA256 のスキップ）と訂正版の追記
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.market_data.margin_balance import MarginBalance, MarginBalanceDocument
from app.services.data_synchronization.market_data.margin_balance.jpx_margin_fetcher import (
    JpxMarginPdf,
    JpxMarginRateLimitError,
    parse_index_html,
)
from app.services.data_synchronization.market_data.margin_balance.saver import (
    MarginBalanceSaver,
)
from app.services.data_synchronization.market_data.margin_balance.service import (
    MarginBalanceSyncService,
    select_target_dates,
)

FIXTURE_DIR = Path(__file__).resolve().parents[5] / "fixtures" / "jpx_margin"


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite の AsyncSession を提供します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(MarginBalance.__table__.create)
        await conn.run_sync(MarginBalanceDocument.__table__.create)
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


class FakeFetcher:
    """テスト用フェッチャー（PDF バイト列を返す）."""

    def __init__(
        self,
        available: Dict[date, bytes],
        rate_limit_on: Optional[date] = None,
    ) -> None:
        self.available = available
        self.rate_limit_on = rate_limit_on
        self.fetched: List[date] = []

    async def list_available(self) -> Dict[date, JpxMarginPdf]:
        return {
            d: JpxMarginPdf(target_date=d, url=f"https://example.com/{d:%Y%m%d}_mtall.pdf")
            for d in self.available
        }

    async def fetch_pdf(self, url: str) -> bytes:
        for d in self.available:
            if f"{d:%Y%m%d}" in url:
                if self.rate_limit_on == d:
                    raise JpxMarginRateLimitError(message="rate limited")
                self.fetched.append(d)
                return self.available[d]
        raise AssertionError(f"unexpected url {url}")


@pytest.fixture
def pdf_20261215() -> bytes:
    """実 PDF の先頭2ページ XML を解析できるダミー PDF バイト列."""
    return (FIXTURE_DIR / "mtall_p1-2_20261215.xml").read_bytes()


class _StubParseSaver(MarginBalanceSaver):
    """pdftotext を使わず、固定の解析結果を返す保存クラス（DB 挙動の検証用）."""

    def _parse_pdf(self, raw_path: Path):  # type: ignore[override]
        from app.services.market_data.margin_balance.mtall_parser import (
            MarginIssueRow,
            MtallParseResult,
        )

        issue = MarginIssueRow(
            sec_code="13010",
            isin_code="JP3257200000",
            margin_buy_shares=1000,
            margin_buy_value=100000,
            margin_sell_shares=10,
            margin_sell_value=1000,
            negotiable_buy_shares=400,
            standardized_buy_shares=600,
        )
        return MtallParseResult(
            target_date=date(2026, 12, 15),
            published_at=date(2026, 12, 16),
            issues=[issue],
            page_count=1,
            warnings=[],
        )


class TestParseIndexHtml:
    """公表ページ HTML からのリンク抽出."""

    def test_extracts_dates_and_urls(self) -> None:
        html = (
            "<table>"
            "<tr><td>2026年12月15日申込分</td>"
            '<td><a href="tvdivq0000001rnl-att/20261215_mtall.pdf">PDF</a></td></tr>'
            "<tr><td>2026年12月14日申込分</td>"
            '<td><a href="tvdivq0000001rnl-att/20261214_mtall.pdf">PDF</a></td></tr>'
            "</table>"
        )
        result = parse_index_html(
            html, "https://www.jpx.co.jp/markets/statistics-equities/margin/01.html"
        )
        assert sorted(result) == [date(2026, 12, 14), date(2026, 12, 15)]
        assert result[date(2026, 12, 15)].url.endswith("/margin/tvdivq0000001rnl-att/20261215_mtall.pdf")

    def test_duplicate_date_kept_once(self) -> None:
        row = (
            "<tr><td>2026年12月15日申込分</td>"
            '<td><a href="x/20261215_mtall.pdf">PDF</a></td></tr>'
        )
        result = parse_index_html(row * 2, "https://example.com/margin/01.html")
        assert list(result) == [date(2026, 12, 15)]


class TestSelectTargetDates:
    """取得対象日の選定."""

    AVAILABLE = [
        date(2026, 12, 9),
        date(2026, 12, 10),
        date(2026, 12, 11),
        date(2026, 12, 14),
        date(2026, 12, 15),
    ]
    TODAY = date(2026, 12, 16)

    def test_initial_fetch_takes_all(self) -> None:
        assert select_target_dates(self.AVAILABLE, [], 5, self.TODAY) == self.AVAILABLE

    def test_excludes_today_and_future(self) -> None:
        available = self.AVAILABLE + [date(2026, 12, 16)]
        assert date(2026, 12, 16) not in select_target_dates(available, [], 5, self.TODAY)

    def test_rechecks_recent_days_only(self) -> None:
        existing = self.AVAILABLE
        # 直近2営業日（12-14, 12-15）だけ再確認
        selected = select_target_dates(self.AVAILABLE, existing, 2, self.TODAY)
        assert selected == [date(2026, 12, 14), date(2026, 12, 15)]

    def test_new_date_is_included(self) -> None:
        existing = self.AVAILABLE[:-1]
        selected = select_target_dates(self.AVAILABLE, existing, 2, self.TODAY)
        assert date(2026, 12, 15) in selected

    def test_empty_available(self) -> None:
        assert select_target_dates([], [], 5, self.TODAY) == []

    def test_pending_days_zero_only_new(self) -> None:
        assert select_target_dates(self.AVAILABLE, self.AVAILABLE, 0, self.TODAY) == []


class TestSyncService:
    """同期サービス."""

    @pytest.mark.asyncio
    async def test_sync_ingests_available_dates(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        d1, d2 = date(2026, 12, 14), date(2026, 12, 15)
        fetcher = FakeFetcher({d1: pdf_20261215, d2: pdf_20261215 + b"x"})
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        summary = await service.sync(today=date(2026, 12, 16))
        assert summary.available_dates == [d1, d2]
        assert summary.attempted_dates == [d1, d2]
        assert summary.failed == []
        # 対象日は PDF 内の日付を正とする
        assert all(r.target_date == date(2026, 12, 15) for r in summary.ingested)

    @pytest.mark.asyncio
    async def test_rate_limit_stops_batch(
        self, session: AsyncSession, pdf_20261215: bytes
    ) -> None:
        d1, d2 = date(2026, 12, 14), date(2026, 12, 15)
        fetcher = FakeFetcher(
            {d1: pdf_20261215, d2: pdf_20261215}, rate_limit_on=d2
        )
        saver = MarginBalanceSaver(session, raw_dir="/tmp/margin_test_raw")
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        with pytest.raises(JpxMarginRateLimitError):
            await service.sync(today=date(2026, 12, 16))
        # 403/429 の日付以降は取得しない
        assert fetcher.fetched == [d1]

    @pytest.mark.asyncio
    async def test_explicit_dates(self, session: AsyncSession, pdf_20261215: bytes) -> None:
        d1, d2 = date(2026, 12, 14), date(2026, 12, 15)
        fetcher = FakeFetcher({d1: pdf_20261215, d2: pdf_20261215})
        saver = MarginBalanceSaver(session, raw_dir="/tmp/margin_test_raw")
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        summary = await service.sync(dates=[d2, date(2026, 12, 1)])
        assert summary.attempted_dates == [d2]


class TestSaverIdempotency:
    """保存の冪等性と訂正版の追記."""

    @pytest.mark.asyncio
    async def test_same_content_is_skipped(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/20261215_mtall.pdf",
        )
        assert first.status == "ingested"
        assert first.issue_count == 1
        # 1銘柄3種別（合計・一般信用・制度信用）
        assert first.inserted_rows == first.issue_count * 3

        second = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/20261215_mtall.pdf",
        )
        assert second.status == "unchanged"
        assert second.revision == first.revision

    @pytest.mark.asyncio
    async def test_raw_pdf_is_saved(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        result = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/20261215_mtall.pdf",
        )
        raw = Path(result.raw_path or "")
        assert raw.exists()
        assert raw.read_bytes() == pdf_20261215
        assert raw.name == "20261215_mtall.pdf"

    @pytest.mark.asyncio
    async def test_changed_content_appends_new_revision(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/a.pdf",
        )
        second = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215 + b"corrected",
            source_url="https://example.com/b.pdf",
            fetched_at=datetime(2026, 12, 17, 18, 0),
        )
        assert second.status == "ingested"
        assert second.revision == (first.revision or 0) + 1
        # 旧版は残り、is_latest が新しい版へ移る（既存行は DELETE しない）
        from sqlalchemy import select

        rows = (await session.execute(select(MarginBalance))).scalars().all()
        by_rev = {}
        for r in rows:
            by_rev.setdefault(r.revision, set()).add(r.is_latest)
        assert by_rev[first.revision] == {False}
        assert by_rev[second.revision] == {True}

    @pytest.mark.asyncio
    async def test_parse_failure_is_recorded_and_retried(
        self, session: AsyncSession, tmp_path: Path
    ) -> None:
        saver = MarginBalanceSaver(session, raw_dir=str(tmp_path))
        broken = b"not a pdf"
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=broken,
            source_url="https://example.com/a.pdf",
        )
        assert first.status == "failed"
        assert first.error is not None and first.error.startswith("parse failed")
        # 失敗書類は parsed=False で記録され、再取得時に同じ版で再解析対象になる
        doc = await saver.document_repo.get_by_sha(
            __import__("hashlib").sha256(broken).hexdigest()
        )
        assert doc is not None and doc.parsed is False
