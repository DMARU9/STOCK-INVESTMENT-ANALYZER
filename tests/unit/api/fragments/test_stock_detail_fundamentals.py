"""Story 2.4: 比較フラグメントの契約テスト.

`FundamentalPoint` の欠損が `data-missing="true"` + em dash で描画され、
横スクロール用の region が存在することを検証する。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from lxml import html

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.services import get_fundamental_view_service
from app.main import app
from app.schemas.fundamentals import FundamentalComparison, FundamentalPoint

FRAGMENT_PATH = "/fragments/stock_detail/fundamentals"


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント."""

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
    app.dependency_overrides.pop(get_fundamental_view_service, None)


class FakeService:
    """比較 DTO を返すフェイク."""

    def __init__(self, result, fail=False):
        """返す envelope と受け取った引数を保持する."""
        self.result = result
        self.fail = fail
        self.seen = None

    async def get_comparison(self, symbols, *, limit=100, offset=0):
        """呼び出しを記録して DTO を返す."""
        self.seen = (symbols, limit, offset)
        if self.fail:
            raise RuntimeError("comparison exploded")
        return self.result


def auth_headers():
    """htmx リクエストヘッダ."""
    return {"HX-Request": "true"}


def test_fragment_renders_missing_as_em_dash(auth_client: TestClient):
    """欠損が em dash + data-missing で描画されること."""
    service = FakeService(
        FundamentalComparison(
            items=[FundamentalPoint(symbol="7203.T", eps=None, roe=None, bps=2500)],
            total=1,
        )
    )
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.get(FRAGMENT_PATH, params={"symbols": "7203.T"}, headers=auth_headers())
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    doc = html.fromstring(response.text)
    assert service.seen == (["7203.T"], 100, 0)

    region = doc.xpath("//*[@data-fundamentals-region]")
    assert len(region) == 1
    assert region[0].get("role") == "region"
    assert region[0].get("tabindex") == "0"

    eps_row = doc.xpath("//*[@data-fundamentals-metric='eps']")[0]
    cell = eps_row.xpath("./td")[0]
    assert cell.get("data-missing") == "true"
    assert cell.text_content().strip() == "—"

    bps_row = doc.xpath("//*[@data-fundamentals-metric='bps']")[0]
    bps_cell = bps_row.xpath("./td")[0]
    assert bps_cell.get("data-missing") is None
    assert "num" in bps_cell.get("class", "").split()
    assert bps_cell.text_content().strip() == "2,500.00"

    roe_row = doc.xpath("//*[@data-fundamentals-metric='roe']")[0]
    assert roe_row.xpath("./td")[0].text_content().strip() == "—"


def test_fragment_renders_all_seven_metrics(auth_client: TestClient):
    """7指標すべてが行として描画されること."""
    service = FakeService(FundamentalComparison(items=[FundamentalPoint(symbol="7203.T")], total=1))
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.get(FRAGMENT_PATH, params={"symbols": "7203.T"}, headers=auth_headers())
    assert response.status_code == 200
    doc = html.fromstring(response.text)
    keys = {
        el.get("data-fundamentals-metric") for el in doc.xpath("//*[@data-fundamentals-metric]")
    }
    assert {
        "eps",
        "bps",
        "net_sales",
        "operating_income",
        "net_income",
        "roe",
        "equity_ratio",
    }.issubset(keys)


def test_empty_state(auth_client: TestClient):
    """比較対象なしの場合は空状態を描画すること."""
    service = FakeService(FundamentalComparison())
    app.dependency_overrides[get_fundamental_view_service] = lambda: service
    response = auth_client.get(FRAGMENT_PATH, headers=auth_headers())
    assert response.status_code == 200
    doc = html.fromstring(response.text)
    assert len(doc.xpath("//*[@data-fundamentals-empty]")) == 1


def test_fragment_failure_uses_shared_error_contract(auth_client: TestClient):
    """Service 失敗は共有 error fragment の 503 として描画されること."""
    app.dependency_overrides[get_fundamental_view_service] = lambda: FakeService(
        FundamentalComparison(), fail=True
    )
    response = auth_client.get(FRAGMENT_PATH, params={"symbols": "7203.T"}, headers=auth_headers())
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("text/html")
    doc = html.fromstring(response.text)
    alert = doc.xpath("//*[@role='alert']")[0]
    assert alert.get("data-error-code") == "FUNDAMENTALS_UNAVAILABLE"
