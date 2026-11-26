"""Story 3.1: スクリーニング結果フラグメントの契約テスト."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from lxml import html

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.services import get_screening_query_service
from app.main import app
from app.schemas.screening import ScreeningResultItem, ScreeningRunResponse

HX_HEADERS = {"HX-Request": "true"}


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント。"""

    async def _fake_user():
        return SimpleNamespace(is_active=True, id=1)

    app.dependency_overrides[get_current_user] = _fake_user
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_screening_query_service, None)


def _use_service(result):
    service = SimpleNamespace(run=AsyncMock(return_value=result))
    app.dependency_overrides[get_screening_query_service] = lambda: service
    return service


def test_fragment_renders_count_missing_markers_and_conditions(auth_client: TestClient):
    """件数は envelope.total、欠損は em dash、条件一覧が描画される。"""
    service = _use_service(
        ScreeningRunResponse(
            items=[
                ScreeningResultItem(
                    symbol="7203",
                    name="トヨタ",
                    period_end_date="2025-03-31",
                    price=2800.5,
                    per=None,
                    pbr=1.5,
                    roe=0.08,
                )
            ],
            total=42,
            limit=100,
            offset=0,
            next_cursor="100",
        )
    )
    res = auth_client.get(
        "/fragments/screening/results",
        params={"per_min": 10, "roe_min": 8},
        headers=HX_HEADERS,
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    count = doc.xpath("//*[@data-screening-count]")[0]
    assert "42 件" in count.text_content()
    assert count.get("aria-live") == "polite"
    assert len(doc.xpath("//*[@data-condition]")) >= 2
    assert len(doc.xpath("//*[@data-pager-next]")) == 1
    # 条件が Service へ渡ること（Repository には渡さない）
    (condition,) = service.run.await_args.args
    assert condition.per_min == 10
    assert service.run.await_args.kwargs == {"limit": 100, "offset": 0}

    missing = doc.xpath("//td[@data-missing='true']")
    assert len(missing) == 1
    assert "—" in missing[0].text_content()
    assert len(doc.xpath("//button[@data-sort-key][@aria-sort]")) == 6


def test_fragment_zero_state_repeats_conditions(auth_client: TestClient):
    """0件は固定文言・条件一覧・条件変更ボタンを出す（推測値を出さない）。"""
    _use_service(ScreeningRunResponse(total=0))
    res = auth_client.get(
        "/fragments/screening/results", params={"per_min": "99"}, headers=HX_HEADERS
    )
    assert res.status_code == 200
    doc = html.fromstring(res.text)
    assert doc.xpath("//*[@data-screening-empty]")
    assert "条件に合う銘柄は0件です。" in res.text
    assert doc.xpath("//*[@data-screening-edit-conditions]")
    assert doc.xpath("//*[@data-condition]")


def test_fragment_requires_auth(client: TestClient):
    """JWT なしのフラグメント経路は 401（UNAUTH）。"""
    res = client.get("/fragments/screening/results", headers=HX_HEADERS)
    assert res.status_code == 401


def test_fragment_rejects_malformed_condition(auth_client: TestClient):
    """不正な条件は 500 ではなく共有 validation 契約（400）を返す。"""
    _use_service(ScreeningRunResponse())
    res = auth_client.get(
        "/fragments/screening/results",
        params={"period_from": "bad-date"},
        headers=HX_HEADERS,
    )
    assert res.status_code == 400


def test_fragment_service_failure_uses_shared_error_partial(auth_client: TestClient):
    """失敗時は shared error fragment（HTML）を描画する。"""
    service = SimpleNamespace(run=AsyncMock(side_effect=RuntimeError("db exploded")))
    app.dependency_overrides[get_screening_query_service] = lambda: service
    res = auth_client.get("/fragments/screening/results", headers=HX_HEADERS)
    assert res.status_code == 503
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    assert doc.xpath("//p[contains(@class, 'error-fragment__message')]")
    assert "スクリーニング結果の取得に失敗しました" in res.text
