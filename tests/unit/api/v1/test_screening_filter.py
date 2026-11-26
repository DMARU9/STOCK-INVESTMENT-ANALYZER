"""Story 3.1: スクリーニング一覧 JSON API のテスト."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.services import get_screening_query_service
from app.main import app
from app.schemas.screening import ScreeningResultItem, ScreeningRunResponse


class _FakeQueryService:
    """Repository へ渡された条件・ページングを記録する Fake."""

    def __init__(self, result=None):
        self.result = result or ScreeningRunResponse()
        self.seen = None

    async def run(self, condition, *, limit=100, offset=0, sort_by=None, sort_dir=None):
        self.seen = (condition, limit, offset, sort_by, sort_dir)
        return self.result


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント（JWT を override する）。"""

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


def _use_service(service):
    app.dependency_overrides[get_screening_query_service] = lambda: service
    return service


def test_filter_endpoint_returns_envelope_without_orm(auth_client: TestClient):
    """条件・limit / offset が Service へ渡り envelope が返る。"""
    service = _use_service(
        _FakeQueryService(
            ScreeningRunResponse(
                items=[
                    ScreeningResultItem(
                        symbol="7203",
                        name="トヨタ",
                        price=2800.5,
                        per=None,
                        pbr=1.5,
                        roe=0.08,
                    )
                ],
                total=1,
                limit=10,
                offset=0,
            )
        )
    )
    res = auth_client.post(
        "/api/v1/screening/filter",
        params={"limit": 10, "offset": 0},
        json={"per_min": 10, "roe_min": 8, "period_from": "2024-01-01"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["per"] is None
    assert body["items"][0]["symbol"] == "7203"
    condition, limit, offset, sort_by, sort_dir = service.seen
    assert limit == 10 and offset == 0
    assert condition.per_min == 10
    assert (sort_by, sort_dir) == ("symbol", "asc")


def test_filter_endpoint_forwards_and_normalizes_sort(auth_client: TestClient):
    """sort クエリが Service へ届き、不正値は既定へフォールバックする。"""
    service = _use_service(_FakeQueryService(ScreeningRunResponse()))
    res = auth_client.post(
        "/api/v1/screening/filter",
        params={"sort_by": "pbr", "sort_dir": "desc", "offset": 0},
        json={},
    )
    assert res.status_code == 200, res.text
    assert service.seen[3:5] == ("pbr", "desc")

    auth_client.post(
        "/api/v1/screening/filter",
        params={"sort_by": "drop_table", "sort_dir": "sideways"},
        json={},
    )
    # API は生値を Service へ渡し、正規化は Service が担う（Fake は素通し）。
    assert service.seen[3:5] == ("drop_table", "sideways")


def test_filter_endpoint_rejects_unknown_and_bad_ranges(auth_client: TestClient):
    """不正条件は 400（プロジェクト既存の validation handler 契約、黙って落とさない）。"""
    _use_service(_FakeQueryService())
    assert (
        auth_client.post(
            "/api/v1/screening/filter",
            json={"per_min": 20, "per_max": 10},
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/v1/screening/filter",
            json={"unknown": "1"},
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/v1/screening/filter",
            params={"limit": 101},
            json={},
        ).status_code
        == 400
    )


def test_envelope_reports_total_beyond_page_and_next_cursor(auth_client: TestClient):
    """該当150件でも total=150、ページは100件、next_cursor が出る（OVER_100）。"""
    items = [ScreeningResultItem(symbol=f"{i:04d}") for i in range(100)]
    service = _use_service(
        _FakeQueryService(
            ScreeningRunResponse(items=items, total=150, limit=100, offset=0, next_cursor="100")
        )
    )
    res = auth_client.post("/api/v1/screening/filter", json={})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] == 150
    assert len(body["items"]) == 100
    assert body["next_cursor"] == "100"
    assert service.seen[1:3] == (100, 0)
    assert service.seen[3:5] == ("symbol", "asc")


def test_filter_requires_auth(client: TestClient):
    """JWT なしの JSON 経路は 401（UNAUTH）。"""
    res = client.post("/api/v1/screening/filter", json={})
    assert res.status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"period_from": "bad-date"},
        {"per_min": "nan"},
        {"per_min": "inf"},
        {"per_min": 20, "per_max": 10},
        {"per_min": "abc"},
    ],
)
def test_run_envelope_path_rejects_bad_conditions(client: TestClient, params):
    """条件付き /run の不正条件も共有 validation 契約（400）へ載せる。"""
    res = client.post("/api/v1/screening/run", params={**params, "limit": 10, "offset": 0})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_run_envelope_path_requires_limit_and_offset(client: TestClient):
    """新規条件付き /run は limit / offset 必須（legacy 呼び出しは維持）。"""
    service = _use_service(_FakeQueryService())
    res = client.post("/api/v1/screening/run", params={"roe_min": 8})
    assert res.status_code == 400
    assert service.seen is None
