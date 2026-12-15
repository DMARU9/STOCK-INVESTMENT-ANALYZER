"""DisclosureEventRepository の単体テスト集（追記専用・重複排除）.

aiosqlite のインメモリ DB で実挙動を検証します（モックでは
一意制約による重複排除を検証できないため、実 DB を使います）。
"""

from __future__ import annotations

from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.market_data.disclosure import DisclosureEvent
from app.repositories.market_data.disclosure.disclosure_event_repository import (
    DisclosureEventRepository,
)


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite の AsyncSession を提供します."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(DisclosureEvent.__table__.create)
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


def _make_event(source_id: str, title: str = "決算短信") -> DisclosureEvent:
    """テスト用の DisclosureEvent を作成します."""
    return DisclosureEvent(
        sec_code="7203",
        disclosed_at=datetime(2026, 12, 15, 15, 30),
        title=title,
        category="earnings",
        source="yanoshin",
        source_id=source_id,
        document_url="https://example.com/doc.pdf",
        xbrl_url=None,
        market="東",
        company_name="テスト会社",
    )


@pytest.mark.asyncio
async def test_insert_ignoring_duplicates_inserts_new_only(session):
    """新規レコードのみ挿入され、重複は一意制約で排除されることを検証する."""
    repo = DisclosureEventRepository(session)
    first = _make_event("1001")
    second = _make_event("1002")
    inserted = await repo.insert_ignoring_duplicates([first, second])
    assert len(inserted) == 2
    await session.commit()

    count = (await session.execute(select(func.count()).select_from(DisclosureEvent))).scalar_one()
    assert count == 2


@pytest.mark.asyncio
async def test_reinsert_same_events_does_not_duplicate_or_overwrite(session):
    """再取得時も重複排除され、既存行は上書き（UPDATE）されないことを検証する.

    同じ (source, source_id) で title を変えて再投入しても、
    元の title が保持される（追記専用）ことを確認します。
    """
    repo = DisclosureEventRepository(session)
    await repo.insert_ignoring_duplicates([_make_event("2001", title="元の表題")])
    await session.commit()

    changed = _make_event("2001", title="書き換えられた表題")
    inserted = await repo.insert_ignoring_duplicates([changed])
    await session.commit()

    existing = await repo.find_by_source_id("yanoshin", "2001")
    assert existing is not None
    assert existing.title == "元の表題"

    count = (await session.execute(select(func.count()).select_from(DisclosureEvent))).scalar_one()
    assert count == 1
    # 重複は新規挿入として数えない（追記専用）
    assert inserted == []


@pytest.mark.asyncio
async def test_find_by_source_id_not_found(session):
    """存在しない (source, source_id) は None を返すことを検証する."""
    repo = DisclosureEventRepository(session)
    assert await repo.find_by_source_id("yanoshin", "9999") is None


@pytest.mark.asyncio
async def test_update_and_delete_are_forbidden(session):
    """追記専用: update / delete は RuntimeError で禁止されることを検証する."""
    repo = DisclosureEventRepository(session)
    with pytest.raises(RuntimeError):
        await repo.update(1, {"title": "書き換え"})
    with pytest.raises(RuntimeError):
        await repo.delete(1)


@pytest.mark.asyncio
async def test_insert_counts_intra_batch_duplicates_once(session):
    """同一バッチ内の重複 source_id は新規挿入として1回だけ数えることを検証する."""
    repo = DisclosureEventRepository(session)
    events = [
        _make_event("3001", title="最初"),
        _make_event("3001", title="重複"),
        _make_event("3002", title="別件"),
    ]
    inserted = await repo.insert_ignoring_duplicates(events)
    await session.commit()
    assert [e.source_id for e in inserted] == ["3001", "3002"]
    existing = await repo.find_by_source_id("yanoshin", "3001")
    assert existing is not None
    assert existing.title == "最初"
