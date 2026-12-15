"""Unit tests for app.services.market_data.disclosure.tdnet_service.

実 API を叩かず、保存済み JSON フィクスチャとダミー fetch_json で検証します。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.market_data.disclosure import DisclosureEvent
from app.services.market_data.disclosure.tdnet_service import (
    TdnetDisclosureService,
    TdnetFetchError,
    build_date_range_url,
    parse_tdnet_items,
    payload_to_events,
)

FIXTURE_PATH = Path(__file__).resolve().parents[4] / "fixtures" / "tdnet" / "sample.json"


@pytest.fixture
def sample_payload():
    """保存済み JSON フィクスチャを読み込みます."""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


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


async def _no_sleep(_seconds: float) -> None:
    """テスト用の no-op sleep."""
    return None


def _make_service(session, payload, *, status: int = 200, raw_json_dir=None, daily_limit=5000):
    """ダミー fetch_json を注入したサービスを作成します."""
    calls: list[str] = []

    async def fake_fetch(url: str):
        calls.append(url)
        return status, payload

    service = TdnetDisclosureService(
        session,
        min_interval_seconds=0.5,
        daily_limit=daily_limit,
        raw_json_dir=raw_json_dir,
        fetch_json=fake_fetch,
        sleep_func=_no_sleep,
    )
    return service, calls


def test_parse_tdnet_items_supports_json_and_json2_shapes(sample_payload):
    """json 形式（items[].Tdnet）と json2 形式（items[]）の両対応を検証する."""
    records = parse_tdnet_items(sample_payload)
    assert len(records) == 3
    assert records[0]["id"] == "1301071"

    json2_payload = {
        "total_count": 1,
        "items": [{"id": "1", "title": "自己株式の取得に関するお知らせ"}],
    }
    records2 = parse_tdnet_items(json2_payload)
    assert records2[0]["id"] == "1"


def test_payload_to_events_normalizes_and_classifies(sample_payload):
    """company_code の正規化・日時変換・分類・生表題保持を検証する."""
    events = payload_to_events(sample_payload)
    assert len(events) == 3

    first = events[0]
    assert first.sec_code == "4391"  # 43910 -> 4391
    assert first.source_id == "1301071"
    assert first.source == "yanoshin"
    assert first.market == "東"
    assert first.xbrl_url is None
    # 生の表題は保持し、自己株式の処分は other に分類される
    assert "自己株式の処分" in first.title
    assert first.category == "other"

    earnings = events[2]
    assert earnings.sec_code == "1444"
    assert earnings.category == "earnings"
    assert earnings.xbrl_url is not None
    assert earnings.disclosed_at.hour == 15
    assert earnings.disclosed_at.minute == 30


def test_payload_to_events_skips_records_missing_required_fields():
    """必須項目が欠けるレコードはスキップされることを検証する."""
    payload = {
        "items": [
            {
                "Tdnet": {
                    "id": "1",
                    "pubdate": "2026-12-15 10:00:00",
                    "company_code": "72030",
                    "title": "決算短信",
                }
            },
            {
                "Tdnet": {
                    "id": "",
                    "pubdate": "2026-12-15 10:00:00",
                    "company_code": "72030",
                    "title": "決算短信",
                }
            },
            {
                "Tdnet": {
                    "id": "3",
                    "pubdate": "invalid",
                    "company_code": "72030",
                    "title": "決算短信",
                }
            },
        ]
    }
    events = payload_to_events(payload)
    assert [e.source_id for e in events] == ["1"]


def test_build_date_range_url():
    """日付レンジ URL の形式を検証する."""
    url = build_date_range_url(date(2010, 1, 1), date(2010, 1, 31))
    assert url == (
        "https://webapi.yanoshin.jp/webapi/tdnet/list/" "20100101-20100131.json?limit=10000"
    )


@pytest.mark.asyncio
async def test_fetch_date_inserts_and_saves_raw_json(session, sample_payload, tmp_path):
    """fetch_date が保存と生 JSON ファイル保存を行うことを検証する."""
    service, calls = _make_service(session, sample_payload, raw_json_dir=tmp_path)
    result = await service.fetch_date(date(2026, 12, 15))
    await session.commit()

    assert result.fetched == 3
    assert result.inserted == 3
    assert result.skipped_duplicates == 0
    assert "20261215" in calls[0]

    count = (await session.execute(select(func.count()).select_from(DisclosureEvent))).scalar_one()
    assert count == 3

    assert len(result.raw_json_paths) == 1
    saved = json.loads(result.raw_json_paths[0].read_text(encoding="utf-8"))
    assert saved["total_count"] == 3


@pytest.mark.asyncio
async def test_fetch_date_second_run_inserts_nothing_new(session, sample_payload):
    """再取得時は重複排除され、新規挿入が 0 件になることを検証する（追記専用）."""
    service, _calls = _make_service(session, sample_payload)
    first = await service.fetch_date(date(2026, 12, 15))
    await session.commit()
    assert first.inserted == 3

    second_service, _calls2 = _make_service(session, sample_payload)
    second = await second_service.fetch_date(date(2026, 12, 15))
    await session.commit()
    assert second.fetched == 3
    assert second.inserted == 0
    assert second.skipped_duplicates == 3

    count = (await session.execute(select(func.count()).select_from(DisclosureEvent))).scalar_one()
    assert count == 3


@pytest.mark.asyncio
async def test_fetch_date_403_stops_after_backoff(session, sample_payload):
    """403 時はバックオフして TdnetFetchError で停止することを検証する."""
    sleeps: list[float] = []

    async def recording_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def forbidden_fetch(_url: str):
        return 403, {}

    service = TdnetDisclosureService(
        session, fetch_json=forbidden_fetch, sleep_func=recording_sleep
    )
    with pytest.raises(TdnetFetchError) as excinfo:
        await service.fetch_date(date(2026, 12, 15))
    assert excinfo.value.status_code == 403
    assert sleeps  # バックオフ待機が行われた


@pytest.mark.asyncio
async def test_fetch_date_range_respects_daily_limit(session, sample_payload):
    """日次上限（API コール数）に達したら停止することを検証する."""
    service, calls = _make_service(session, sample_payload, daily_limit=2)
    with pytest.raises(TdnetFetchError):
        await service.fetch_date_range(date(2026, 12, 13), date(2026, 12, 15))
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_fetch_date_range_iterates_each_day(session, sample_payload):
    """遡及取得の入口が日単位で取得し集計を合算することを検証する."""
    service, calls = _make_service(session, sample_payload)
    result = await service.fetch_date_range(date(2026, 12, 14), date(2026, 12, 15))
    await session.commit()
    assert len(calls) == 2
    assert "20261214" in calls[0]
    assert "20261215" in calls[1]
    assert result.fetched == 6


@pytest.mark.asyncio
async def test_min_interval_floor_is_half_second(session, sample_payload):
    """取得間隔は最低 0.5 秒に丸められることを検証する."""

    async def fake_fetch(_url: str):
        return 200, sample_payload

    service = TdnetDisclosureService(
        session,
        min_interval_seconds=0.1,
        fetch_json=fake_fetch,
        sleep_func=_no_sleep,
    )
    assert service.min_interval_seconds == 0.5


@pytest.mark.asyncio
async def test_fetch_date_range_keeps_progress_on_late_failure(session, sample_payload):
    """遡及取得は途中失敗しても成功日分の進捗を保持することを検証する."""
    payloads = [sample_payload, {"total_count": 0, "items": []}]
    calls = {"n": 0}

    async def flaky_fetch(_url: str):
        calls["n"] += 1
        if calls["n"] == 2:
            return 429, {}
        return 200, payloads[0]

    async def _sleep(_seconds: float) -> None:
        return None

    service = TdnetDisclosureService(session, fetch_json=flaky_fetch, sleep_func=_sleep)
    with pytest.raises(TdnetFetchError):
        await service.fetch_date_range(date(2026, 12, 14), date(2026, 12, 15))
    # バッチ側の rollback 相当でも、コミット済みの初日分は残ります
    await session.rollback()
    count = (await session.execute(select(func.count()).select_from(DisclosureEvent))).scalar_one()
    assert count == 3


@pytest.mark.asyncio
async def test_ingest_payload_file_replays_saved_json(session, sample_payload, tmp_path):
    """保存済み生 JSON から再投入できることを検証する."""
    service, _calls = _make_service(session, sample_payload, raw_json_dir=tmp_path)
    result = await service.fetch_date(date(2026, 12, 15))
    await session.commit()
    assert result.inserted == 3

    replay_service = TdnetDisclosureService(session)
    replayed = await replay_service.ingest_payload_file(result.raw_json_paths[0])
    await session.commit()
    assert replayed.fetched == 3
    assert replayed.inserted == 0
    assert replayed.skipped_duplicates == 3
