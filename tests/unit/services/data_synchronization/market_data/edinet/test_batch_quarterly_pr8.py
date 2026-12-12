"""PR8: EDINET バッチ堅牢化＋四半期・半期拡大の回帰テスト.

対象:
1. 追いつき: 日次バッチが直近N日分（既定7日）を対象にする
2. 失敗の可視化: APIキー未設定・検索全滅時は status="failed"（対象0件で正常とは区別）
3. 訂正報告書（docTypeCode=130）の取り込み・取下げ除外
4. 四半期（140）・半期（150）の取り込みと report_type / 期間の管理、
   年次と四半期で同一期間の値が混ざらないこと

各テストは修正前（develop）では失敗する想定（回帰防止）。
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.edinet import (
    EdinetBalanceSheet,
    EdinetDocument,
    EdinetProfitAndLoss,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.converter import (
    EdinetBalanceSheetConverter,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.parser import (
    EdinetBalanceSheetParser,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.saver import (
    EdinetBalanceSheetSaver,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.converter import (
    EdinetProfitAndLossConverter,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.parser import (
    EdinetProfitAndLossParser,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.saver import (
    EdinetProfitAndLossSaver,
)
from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)

FIXTURES = Path(__file__).resolve().parents[6] / "tests" / "fixtures" / "edinet_xbrl"
TOYOTA = FIXTURES / "toyota_7203_fy2025_jpgaap_consolidated.xbrl"
QUARTERLY = FIXTURES / "toyota_7203_fy2025_q1_quarterly.xbrl"
CORRECTED = FIXTURES / "toyota_7203_fy2025_corrected.xbrl"


# ---------------------------------------------------------------------------
# スタブ
# ---------------------------------------------------------------------------


class _StaticDownloadService:
    """doc_id → XBRL パスの対応を返すダウンロードスタブ（PR7 スタイル踏襲）."""

    def __init__(self, path: Path, documents: list[dict[str, Any]]) -> None:
        self._path = path
        self._documents = documents
        self.searched_dates: list[date] = []

    async def download_and_extract(self, doc_id: str) -> str:
        await asyncio.sleep(0)
        return str(self._path)

    def cleanup(self, path: Any) -> None:
        return None

    async def search_documents(self, current_date: date) -> list[dict[str, Any]]:
        self.searched_dates.append(current_date)
        return list(self._documents)


class _FailingSearchService(_StaticDownloadService):
    """全日で検索例外を投げるスタブ."""

    async def search_documents(self, current_date: date) -> list[dict[str, Any]]:
        self.searched_dates.append(current_date)
        raise RuntimeError("EDINET API unreachable")


class _KeyAwareDownloadService(_StaticDownloadService):
    """api_client スタブを保持し、search_documents が内部キー設定を見るスタブ."""

    def __init__(self, path: Path, documents: list[dict[str, Any]], key: str | None) -> None:
        super().__init__(path, documents)
        self._key = key

    async def search_documents(self, current_date: date) -> list[dict[str, Any]]:
        self.searched_dates.append(current_date)
        if not self._key:
            raise RuntimeError("EDINET_SUBSCRIPTION_KEY is not set in settings")
        return list(self._documents)


def _doc(
    doc_id: str,
    doc_type: str = "120",
    *,
    sec_code: str | None = "72030",
    description: str = "有価証券報告書",
    submit: str = "2025-06-20",
    parent: str | None = None,
    withdrawal: str | None = None,
) -> dict[str, Any]:
    """documents.json レスポンス1件を模した辞書を作る."""
    d: dict[str, Any] = {
        "docID": doc_id,
        "docTypeCode": doc_type,
        "secCode": sec_code,
        "docDescription": description,
        "submitDateTime": submit,
        "filerName": "テスト",
    }
    if parent is not None:
        d["parentDocID"] = parent
    if withdrawal is not None:
        d["withdrawalStatus"] = withdrawal
    return d


def _build_service(download_service: Any, savers: dict[str, Any]) -> EdinetAggregateUpdateService:
    """実パーサ・コンバータ＋実セーバの更新サービスを作る."""
    return EdinetAggregateUpdateService(
        download_service=download_service,
        parser_saver_pairs=[
            (
                EdinetProfitAndLossParser().parse_root,
                EdinetProfitAndLossConverter(),
                savers["pl"].save,
            ),
            (
                EdinetBalanceSheetParser().parse_root,
                EdinetBalanceSheetConverter(),
                savers["bs"].save,
            ),
        ],
    )


@pytest_asyncio.fixture
async def db_session():
    """SQLite in-memory の非同期セッションを提供する."""
    url = "sqlite+aiosqlite:///:memory:"
    engine = create_async_engine(url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _savers(session: Any) -> dict[str, Any]:
    return {
        "pl": EdinetProfitAndLossSaver(session),
        "bs": EdinetBalanceSheetSaver(session),
    }


# ---------------------------------------------------------------------------
# 4. 四半期・半期の取り込みと report_type 管理（parser / converter レベル）
# ---------------------------------------------------------------------------


def _parse_with(parser: Any, path: Path) -> dict:
    """外部 XBRL パーサを通して実ファイルをパースする（PR7 スタイル踏襲）."""
    root = parser.parse_xml(str(path))
    from edinet_xbrl.edinet_xbrl_parser import EdinetXbrlParser

    parsed_xbrl = EdinetXbrlParser().parse_file(str(path))
    return parser.parse_root(root, parsed_xbrl)


def test_quarterly_pl_extracts_current_quarter_period() -> None:
    """四半期 PL: CurrentQuarterDuration の値が取れ、期間が第1四半期（YTD累計）である."""
    result = _parse_with(EdinetProfitAndLossParser(), QUARTERLY)
    current = result["current"]

    assert current is not None
    # 単四半期ではなく累計（YTD）期間の値であること
    assert current["net_sales"] == pytest.approx(12_100_000_000_000, rel=1e-6)
    assert current["period_end_date"] == date(2025, 6, 30)
    assert current["candidate_contexts"] == "CurrentQuarterDuration"


def test_quarterly_converter_sets_quarterly_report_type() -> None:
    """四半期データを converter に渡すと report_type="quarterly" になる（"annual"固定でない）."""
    current = _parse_with(EdinetProfitAndLossParser(), QUARTERLY)["current"]
    meta = {
        "doc_id": "DQ1",
        "sec_code": "72030",
        "submission_date": "2025-08-08",
        "filer_name": "テスト",
        "report_type": "quarterly",
    }
    model = EdinetProfitAndLossConverter().to_pydantic({**current, **meta})
    assert model.report_type == "quarterly"
    assert model.period_end_date == date(2025, 6, 30)


@pytest.mark.asyncio
async def test_quarterly_document_saved_with_quarterly_type(db_session) -> None:
    """四半期書類（docTypeCode=140）を処理すると edinet_document.report_type が quarterly になる."""
    savers = _savers(db_session)
    docs = [_doc("DQ1", "140", description="四半期報告書", submit="2025-08-08")]
    ds = _StaticDownloadService(QUARTERLY, docs)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 8, 8),
        end_date=date(2025, 8, 8),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["total_documents"] == 1

    rows = (await db_session.execute(select(EdinetDocument))).scalars().all()
    assert len(rows) == 1
    assert rows[0].doc_id == "DQ1"
    assert rows[0].report_type == "quarterly"

    pls = (await db_session.execute(select(EdinetProfitAndLoss))).scalars().all()
    assert len(pls) == 1
    assert pls[0].period_end_date == date(2025, 6, 30)


@pytest.mark.asyncio
async def test_semiannual_document_saved_with_semiannual_type(db_session) -> None:
    """半期書類（docTypeCode=150）を処理すると report_type が semiannual になる."""
    savers = _savers(db_session)
    docs = [_doc("DH1", "150", description="半期報告書", submit="2025-11-14")]
    ds = _StaticDownloadService(TOYOTA, docs)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 11, 14),
        end_date=date(2025, 11, 14),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["total_documents"] == 1

    rows = (await db_session.execute(select(EdinetDocument))).scalars().all()
    assert len(rows) == 1
    assert rows[0].report_type == "semiannual"


@pytest.mark.asyncio
async def test_annual_and_quarterly_same_period_do_not_collide(db_session) -> None:
    """年次と四半期で同一 period_end が混ざらない（document ごとに別行になる）."""
    savers = _savers(db_session)
    docs = [
        _doc("DA1", "120", description="有価証券報告書", submit="2025-06-20"),
        _doc("DQ1", "140", description="四半期報告書", submit="2025-06-20"),
    ]
    ds = _StaticDownloadService(TOYOTA, docs)
    # 2書類とも同じ年次フィクスチャを返す（同一 period_end=2025-03-31）
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 21),
        session=db_session,
        transaction_atomic=False,
    )
    # 2日範囲では同じ2書類が両日ヒットする（追いつき再対象）。upsert で重複なく埋まる。
    assert summary["total_documents"] == 4

    docs_rows = (await db_session.execute(select(EdinetDocument))).scalars().all()
    assert {d.doc_id for d in docs_rows} == {"DA1", "DQ1"}
    assert {d.report_type for d in docs_rows} == {"annual", "quarterly"}

    pls = (await db_session.execute(select(EdinetProfitAndLoss))).scalars().all()
    # 同一ドキュメント同一期間では1行（upsert キー）。年次/四半期は別ドキュメントで別行。
    assert len(pls) == 2
    assert len({p.edinet_document_id for p in pls}) == 2


# ---------------------------------------------------------------------------
# 3. 訂正報告書（130）の取り込み・取下げ除外
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_correction_document_overwrites_parent_values(db_session) -> None:
    """訂正報告書（130, parentDocID 付き）が親書類の値を訂正後値で上書きする."""
    savers = _savers(db_session)

    class _PathByDocService(_StaticDownloadService):
        async def download_and_extract(self, doc_id: str) -> str:
            await asyncio.sleep(0)
            if doc_id == "DC1":
                return str(CORRECTED)
            return str(TOYOTA)

    docs = [
        _doc("DP1", "120", description="有価証券報告書", submit="2025-06-20"),
        _doc(
            "DC1",
            "130",
            description="訂正有価証券報告書",
            submit="2025-09-30",
            parent="DP1",
        ),
    ]
    ds = _PathByDocService(TOYOTA, docs)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 9, 30),
        end_date=date(2025, 9, 30),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["total_documents"] == 2  # 親 + 訂正

    # 訂正後の値（修正フィクスチャの net_sales=50,000,000 百万円換算）が残る
    pls = (await db_session.execute(select(EdinetProfitAndLoss))).scalars().all()
    assert len(pls) == 1
    assert pls[0].net_sales == pytest.approx(50_000_000_000_000, rel=1e-6)

    # edinet_document は親 doc_id の1行にまとまる（訂正は別 doc_id を作らない）
    doc_rows = (await db_session.execute(select(EdinetDocument))).scalars().all()
    assert len(doc_rows) == 1
    assert doc_rows[0].doc_id == "DP1"


@pytest.mark.asyncio
async def test_correction_without_parent_is_processed_as_own_document(db_session) -> None:
    """親が未取得でも訂正報告書は取り込まれる（parentDocID の実体が在る場合はその doc_id で）."""
    savers = _savers(db_session)
    docs = [
        _doc(
            "DC9",
            "130",
            description="訂正有価証券報告書",
            submit="2025-09-30",
            parent="DUNKNOWN",
        )
    ]
    ds = _StaticDownloadService(CORRECTED, docs)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 9, 30),
        end_date=date(2025, 9, 30),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["total_documents"] == 1

    pls = (await db_session.execute(select(EdinetProfitAndLoss))).scalars().all()
    assert len(pls) == 1
    assert pls[0].net_sales == pytest.approx(50_000_000_000_000, rel=1e-6)


@pytest.mark.asyncio
async def test_withdrawn_document_is_excluded(db_session) -> None:
    """取下げ済み（withdrawalStatus="取下げ"）は対象から除外される."""
    savers = _savers(db_session)
    docs = [
        _doc("DW1", "120", description="有価証券報告書", submit="2025-06-20", withdrawal="取下げ"),
        _doc("DOK1", "120", description="有価証券報告書", submit="2025-06-20"),
    ]
    ds = _StaticDownloadService(TOYOTA, docs)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["total_documents"] == 1

    doc_rows = (await db_session.execute(select(EdinetDocument))).scalars().all()
    assert [r.doc_id for r in doc_rows] == ["DOK1"]


# ---------------------------------------------------------------------------
# 1-2. 追いつき（pending days）と失敗の可視化
# ---------------------------------------------------------------------------


def test_runner_pending_range_default_covers_last_7_days() -> None:
    """runner の既定期間が直近7日分（前日から遡って7日）を返す."""
    from scripts.batch.runner import pending_date_range

    end = date(2026, 1, 8)
    start, got_end = pending_date_range(end)
    assert got_end == end
    assert (got_end - start).days == 6  # 7日分（両端含む）


def test_runner_pending_range_respects_configured_days() -> None:
    """runner の追いつき日数は設定可能（例: 3日）."""
    from scripts.batch.runner import pending_date_range

    end = date(2026, 1, 8)
    start, got_end = pending_date_range(end, days=3)
    assert (got_end - start).days == 2
    assert got_end == end


@pytest.mark.asyncio
async def test_search_all_failed_marks_status_failed(db_session) -> None:
    """全日で検索に失敗したら status="failed"（"completed"で0件正常終了しない）."""
    savers = _savers(db_session)
    ds = _FailingSearchService(TOYOTA, [])
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 22),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary["total_documents"] == 0
    assert summary["search_failed_days"] == 3


@pytest.mark.asyncio
async def test_legitimately_empty_range_is_completed(db_session) -> None:
    """検索は成功したが対象0件の日は status="completed"（正常な空）."""
    savers = _savers(db_session)
    ds = _StaticDownloadService(TOYOTA, [])
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 22),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["total_documents"] == 0


@pytest.mark.asyncio
async def test_missing_subscription_key_marks_failed(monkeypatch, db_session) -> None:
    """APIキー未設定（download 時に RuntimeError）でも status="failed" になる."""
    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "")
    savers = _savers(db_session)
    docs = [_doc("DKEY1", "120", submit="2025-06-20")]
    ds = _KeyAwareDownloadService(TOYOTA, docs, key=None)
    svc = _build_service(ds, savers)

    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 21),
        session=db_session,
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"


def test_batch_fetch_exit_code_nonzero_on_failed_status() -> None:
    """batch_fetch_edinet_data: API が status="failed" を返したら終了コード非0."""
    from scripts.batch.batch_fetch_edinet_data import exit_code_for_result

    assert exit_code_for_result({"status": "failed", "total_documents": 0}) != 0
    assert exit_code_for_result({"status": "completed", "total_documents": 0}) == 0
    assert exit_code_for_result({"status": "completed", "total_documents": 3}) == 0


def test_api_client_search_requires_subscription_key(monkeypatch) -> None:
    """EdinetAPIClient.search_documents はキー未設定時に明示的に失敗する（無言で空を返さない）."""
    from app.services.data_synchronization.market_data.edinet.common.api_client import (
        EdinetAPIClient,
    )

    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "")

    async def _run() -> None:
        client = EdinetAPIClient()
        with pytest.raises(RuntimeError, match="EDINET_SUBSCRIPTION_KEY"):
            await client.search_documents(date(2025, 6, 20), subscription_key="")

    asyncio.run(_run())


def test_other_document_types_still_excluded(db_session) -> None:
    """対象外の書類種別（大量保有 200 等）は従来どおり除外される."""

    async def _run() -> None:
        savers = _savers(db_session)
        docs = [
            _doc("DX1", "200", description="大量保有報告書", submit="2025-06-20"),
            _doc("DX2", "120", description="有価証券報告書", submit="2025-06-20"),
        ]
        ds = _StaticDownloadService(TOYOTA, docs)
        svc = _build_service(ds, savers)
        summary = await svc.process_date_range(
            start_date=date(2025, 6, 20),
            end_date=date(2025, 6, 20),
            session=db_session,
            transaction_atomic=False,
        )
        assert summary["total_documents"] == 1

    asyncio.run(_run())
