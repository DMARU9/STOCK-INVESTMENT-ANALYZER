"""信用取引残高の同期サービス・フェッチャー・保存クラスの単体テスト.

- 公表ページ HTML のリンク抽出
- 取得対象日の選定（初回全件、直近の再確認）
- 公表ページに日付が無い・指定日が無い場合の異常終了（0件成功にしない）
- 403/429 でのバッチ中止
- 保存の冪等性（同一 SHA256 のスキップ）と訂正版の追記・生 PDF の版別保存
- 銘柄数が極端に少ない PDF の失敗扱いと、銘柄単位警告の集約
- 取得間隔の下限 1 秒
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
    JpxMarginAvailabilityError,
    JpxMarginFetcher,
    JpxMarginPdf,
    JpxMarginRateLimitError,
    MIN_FETCH_INTERVAL_SECONDS,
    parse_index_html,
)
from app.services.data_synchronization.market_data.margin_balance.saver import (
    MarginBalanceSaver,
    aggregate_warnings,
)
from app.services.data_synchronization.market_data.margin_balance.service import (
    MarginBalanceSyncService,
    select_target_dates,
)

FIXTURE_DIR = Path(__file__).resolve().parents[5] / "fixtures" / "jpx_margin"


@pytest.fixture
def one_issue_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    """スタブ解析は1銘柄しか返さないため、最低銘柄数の判定を 1 に下げる."""
    monkeypatch.setenv("MARGIN_MIN_EXPECTED_ISSUES", "1")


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
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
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
    async def test_explicit_dates(
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
    ) -> None:
        d1, d2 = date(2026, 12, 14), date(2026, 12, 15)
        fetcher = FakeFetcher({d1: pdf_20261215, d2: pdf_20261215})
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        summary = await service.sync(dates=[d2])
        assert summary.attempted_dates == [d2]

    @pytest.mark.asyncio
    async def test_explicit_date_not_on_page_raises(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        """指定日が公表ページに無い場合は黙って 0 件成功にしない."""
        d1 = date(2026, 12, 14)
        fetcher = FakeFetcher({d1: pdf_20261215})
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        with pytest.raises(JpxMarginAvailabilityError):
            await service.sync(dates=[date(2026, 12, 1)])
        assert fetcher.fetched == []

    @pytest.mark.asyncio
    async def test_empty_index_page_raises(
        self, session: AsyncSession, tmp_path: Path
    ) -> None:
        """公表ページから日付が 0 件なら異常終了する."""
        fetcher = FakeFetcher({})
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        service = MarginBalanceSyncService(
            session, fetcher=fetcher, saver=saver, pending_days=5  # type: ignore[arg-type]
        )
        with pytest.raises(JpxMarginAvailabilityError):
            await service.sync(today=date(2026, 12, 16))


class TestSaverIdempotency:
    """保存の冪等性と訂正版の追記."""

    @pytest.mark.asyncio
    async def test_same_content_is_skipped(
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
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
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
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
        # 生 PDF は版別の名前で保存する（旧版を上書きしない）
        assert raw.name == "20261215_mtall_rev1.pdf"

    @pytest.mark.asyncio
    async def test_old_raw_pdf_survives_correction(
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
    ) -> None:
        """訂正版を保存しても旧版の生 PDF が残る."""
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/a.pdf",
        )
        corrected = pdf_20261215 + b"corrected"
        second = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=corrected,
            source_url="https://example.com/b.pdf",
        )
        old_raw = Path(first.raw_path or "")
        new_raw = Path(second.raw_path or "")
        assert old_raw != new_raw
        assert old_raw.read_bytes() == pdf_20261215
        assert new_raw.read_bytes() == corrected

    @pytest.mark.asyncio
    async def test_changed_content_appends_new_revision(
        self,
        session: AsyncSession,
        pdf_20261215: bytes,
        tmp_path: Path,
        one_issue_is_enough: None,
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
        # 解析失敗でも生 PDF は版別に保存され、記録の raw_path は実在ファイルを指す
        assert doc.raw_path is not None
        raw = Path(doc.raw_path)
        assert raw.exists()
        assert raw.read_bytes() == broken
        assert raw.name == "20261215_mtall_rev1.pdf"
        assert first.raw_path == doc.raw_path

    @pytest.mark.asyncio
    async def test_failed_parse_does_not_overwrite_old_raw_pdf(
        self, session: AsyncSession, tmp_path: Path
    ) -> None:
        """解析失敗版の生 PDF は旧版を上書きしない."""
        saver = MarginBalanceSaver(session, raw_dir=str(tmp_path))
        good = b"first good pdf"
        bad = b"second broken pdf"
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=good,
            source_url="https://example.com/a.pdf",
        )
        second = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=bad,
            source_url="https://example.com/b.pdf",
        )
        assert first.status == "failed"  # 中身は偽 PDF なので解析は失敗する
        assert second.status == "failed"
        old_raw = Path(first.raw_path or "")
        new_raw = Path(second.raw_path or "")
        assert old_raw != new_raw
        assert old_raw.read_bytes() == good
        assert new_raw.read_bytes() == bad


class TestWarningAggregation:
    """銘柄単位の警告は種類ごとに集約する."""

    def test_warnings_are_grouped_by_kind(self) -> None:
        warnings = [
            "sec_code=13010: buy shares missing",
            "sec_code=72030: buy shares missing",
            "sec_code=13010: sell shares missing",
        ]
        aggregated = aggregate_warnings(warnings)
        assert len(aggregated) == 2
        assert any(w.startswith("sec_code=13010: 2件") for w in aggregated)
        assert any(w.startswith("sec_code=72030:") and "1件" not in w for w in aggregated)

    def test_no_warnings_is_empty(self) -> None:
        assert aggregate_warnings([]) == []

    def test_issue_code_suffix_is_grouped_by_kind(self) -> None:
        # 実パーサーの出力形式（種類:...:銘柄コード）はコードを除いた種類でまとめる。
        warnings = [
            "missing_value_row:13010",
            "missing_value_row:72030",
            "missing_column:shares:sell_total:13010",
            "missing_column:shares:sell_total:72030",
            "missing_column:value:buy_total:13010",
            "shares_total_mismatch:13010",
        ]
        aggregated = aggregate_warnings(warnings)
        assert "missing_value_row: 2件（例: missing_value_row:13010）" in aggregated
        assert (
            "missing_column:shares:sell_total: 2件"
            "（例: missing_column:shares:sell_total:13010）" in aggregated
        )
        # 単独の種類はそのまま残す
        assert "missing_column:value:buy_total:13010" in aggregated
        assert "shares_total_mismatch:13010" in aggregated
        assert len(aggregated) == 4


class TestIssueCountGuard:
    """銘柄数が極端に少ない PDF は失敗として可視化する."""

    @pytest.mark.asyncio
    async def test_too_few_issues_is_failure_by_default(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path
    ) -> None:
        # 既定の最低銘柄数（100）に対しスタブは1銘柄しか返さない
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        result = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/a.pdf",
        )
        assert result.status == "failed"
        assert result.error is not None and "too few issues" in result.error
        # DB へは何も書かない
        from sqlalchemy import select

        rows = (await session.execute(select(MarginBalance))).scalars().all()
        assert rows == []

    @pytest.mark.asyncio
    async def test_zero_issues_is_failure(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _EmptySaver(MarginBalanceSaver):
            def _parse_pdf(self, raw_path: Path):  # type: ignore[override]
                from app.services.market_data.margin_balance.mtall_parser import (
                    MtallParseResult,
                )

                return MtallParseResult(
                    target_date=date(2026, 12, 15),
                    published_at=None,
                    issues=[],
                    page_count=1,
                    warnings=[],
                )

        monkeypatch.setenv("MARGIN_MIN_EXPECTED_ISSUES", "1")
        saver = _EmptySaver(session, raw_dir=str(tmp_path))
        result = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/a.pdf",
        )
        assert result.status == "failed"


class TestFetchIntervalFloor:
    """取得間隔は経路によらず最低1秒."""

    def test_argument_below_one_second_is_clamped(self) -> None:
        fetcher = JpxMarginFetcher(min_interval=0.1)
        assert fetcher.min_interval == MIN_FETCH_INTERVAL_SECONDS

    def test_setting_below_one_second_is_clamped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.utils.config import get_settings

        settings = get_settings()
        monkeypatch.setattr(settings, "MARGIN_MIN_INTERVAL_SECONDS", 0.05)
        fetcher = JpxMarginFetcher()
        assert fetcher.min_interval == MIN_FETCH_INTERVAL_SECONDS

    @pytest.mark.asyncio
    async def test_pdf_date_differs_from_link_does_not_collide(
        self, session: AsyncSession, pdf_20261215: bytes, tmp_path: Path, one_issue_is_enough: None
    ) -> None:
        """リンク日付と PDF 内の日付が違っても、実日付の版を衝突させない."""
        saver = _StubParseSaver(session, raw_dir=str(tmp_path))
        # PDF 内の対象日は常に 2026-12-15（スタブ）。リンク日付だけ 14 日ずらす。
        first = await saver.save_pdf(
            target_date=date(2026, 12, 15),
            pdf_bytes=pdf_20261215,
            source_url="https://example.com/a.pdf",
        )
        second = await saver.save_pdf(
            target_date=date(2026, 12, 14),
            pdf_bytes=pdf_20261215 + b"x",
            source_url="https://example.com/b.pdf",
        )
        assert first.status == "ingested"
        assert second.status == "ingested"
        assert second.revision == first.revision + 1
