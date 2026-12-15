"""LargeShareholdingEvent リポジトリの単体テスト（追記専用・時点整合）."""

from __future__ import annotations

from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.disclosure import LargeShareholdingEvent
from app.repositories.market_data.disclosure.large_shareholding_event_repository import (
    LargeShareholdingEventRepository,
)


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite の非同期セッションを返します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


def _event(
    doc_id: str,
    filer_name: str,
    submitted_at: datetime,
    *,
    report_kind: str = "initial",
    holding_ratio: float = 0.067,
    extract_version: str = "1",
) -> LargeShareholdingEvent:
    return LargeShareholdingEvent(
        doc_id=doc_id,
        doc_type_code="350" if report_kind != "correction" else "360",
        sec_code="3665",
        submitted_at=submitted_at,
        obligation_date=submitted_at.date(),
        filer_name=filer_name,
        filer_edinet_code="E12345",
        is_corporation=True,
        holding_ratio=holding_ratio,
        previous_holding_ratio=None,
        holding_shares=1_340_000,
        purpose="経営陣との建設的な対話",
        change_reason=None,
        report_kind=report_kind,
        is_new=(report_kind == "initial"),
        parent_doc_id=None,
        doc_description="大量保有報告書",
        source_document_url=f"https://api.edinet-fsa.go.jp/api/v2/documents/{doc_id}?type=1",
        source_document="test-ixbrl.htm",
        extract_version=extract_version,
    )


@pytest.mark.asyncio
async def test_insert_and_get_asof(session: AsyncSession) -> None:
    """追記した行を as-of クエリで時点整合に取得できる."""
    repo = LargeShareholdingEventRepository(session)
    await repo.insert_ignoring_duplicates(
        [_event("S100000001", "ファンドA", datetime(2026, 12, 10, 9, 30))]
    )
    await repo.insert_ignoring_duplicates(
        [
            _event(
                "S100000002",
                "ファンドA",
                datetime(2026, 12, 12, 9, 30),
                report_kind="change",
                holding_ratio=0.055,
            )
        ]
    )
    await session.commit()

    latest = await repo.get_asof("3665", as_of=datetime(2026, 12, 20))
    assert latest is not None
    assert latest.doc_id == "S100000002"
    assert latest.holding_ratio == pytest.approx(0.055)

    before_second = await repo.get_asof("3665", as_of=datetime(2026, 12, 11))
    assert before_second is not None
    assert before_second.doc_id == "S100000001"

    none_yet = await repo.get_asof("3665", as_of=datetime(2026, 12, 1))
    assert none_yet is None


@pytest.mark.asyncio
async def test_duplicate_is_skipped_not_updated(session: AsyncSession) -> None:
    """同一 (doc_id, filer_name, extract_version) の再投入は重複として排除する."""
    repo = LargeShareholdingEventRepository(session)
    first = _event("S100000010", "ファンドA", datetime(2026, 12, 10, 9, 30))
    inserted1 = await repo.insert_ignoring_duplicates([first])
    await session.commit()
    assert len(inserted1) == 1

    again = _event(
        "S100000010", "ファンドA", datetime(2026, 12, 10, 9, 30), holding_ratio=0.999
    )
    inserted2 = await repo.insert_ignoring_duplicates([again])
    await session.commit()
    assert inserted2 == []

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 1
    kept = await repo.find_by_doc_and_filer("S100000010", "ファンドA", "1")
    assert kept is not None
    assert kept.holding_ratio == pytest.approx(0.067)


@pytest.mark.asyncio
async def test_correction_appends_new_row(session: AsyncSession) -> None:
    """訂正版（360）は上書きせず新行として追加される. 親参照を保持する."""
    repo = LargeShareholdingEventRepository(session)
    original = _event("S100000020", "ファンドA", datetime(2026, 12, 10, 9, 30))
    await repo.insert_ignoring_duplicates([original])
    correction = _event(
        "S100000021",
        "ファンドA",
        datetime(2026, 12, 15, 9, 30),
        report_kind="correction",
        holding_ratio=0.068,
    )
    correction.parent_doc_id = "S100000020"
    await repo.insert_ignoring_duplicates([correction])
    await session.commit()

    total = await session.scalar(select(func.count()).select_from(LargeShareholdingEvent))
    assert total == 2
    rows = await repo.list_by_sec_code("3665")
    assert len(rows) == 2
    # 降順: 訂正版が先頭。親 doc_id が残っている
    assert rows[0].doc_id == "S100000021"
    assert rows[0].parent_doc_id == "S100000020"
    assert rows[1].doc_id == "S100000020"


@pytest.mark.asyncio
async def test_update_and_delete_are_forbidden(session: AsyncSession) -> None:
    """追記専用: update/delete は RuntimeError で禁止される."""
    repo = LargeShareholdingEventRepository(session)
    with pytest.raises(RuntimeError):
        await repo.update(1, {"holding_ratio": 0.5})
    with pytest.raises(RuntimeError):
        await repo.delete(1)
