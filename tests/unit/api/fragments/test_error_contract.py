"""Story 1.2: フラグメント経路と JSON 経路のエラー契約テスト.

`/fragments/*` は JWT 認証付きで HTML エラーを返し、`/api/v1/*` は常に
既存 JSON envelope を返すことを検証する。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from lxml import html

from app.api.dependencies.auth import get_current_user
from app.main import app

FRAGMENT_URL = "/fragments/dashboard/placeholder"
HX_HEADERS = {"HX-Request": "true"}


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """ログイン済み利用者としてフラグメントへアクセスできるクライアント.

    認証依存は `get_current_user` を override する。`get_current_active_user` は
    `Depends(get_current_user)` 経由で同じ関数オブジェクトを解決するため、
    ここでの override がフラグメント経路全体に効く。テスト後は必ず restore する。
    """

    async def _fake_user():
        return SimpleNamespace(is_active=True, id=1)

    app.dependency_overrides[get_current_user] = _fake_user
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _error_data(document) -> dict:
    """エラーフラグメントから code/message/request_id を抽出する."""
    banner = document.xpath("//*[@role='alert']")[0]
    return {
        "code": banner.get("data-error-code"),
        "request_id": banner.get("data-request-id"),
        "message": document.xpath("//*[contains(@class,'error-fragment__message')]")[
            0
        ].text_content(),
        "retry_buttons": document.xpath(
            "//button[contains(@class,'error-fragment__retry') and contains(.,'再試行')]"
        ),
    }


def test_authenticated_fragment_returns_html(auth_client: TestClient):
    """ログイン済みなら 200 の text/html を返し JSON envelope を含まない."""
    response = auth_client.get(FRAGMENT_URL, headers=HX_HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert '"error"' not in response.text and '"meta"' not in response.text


def test_unauthenticated_fragment_returns_401_html(client: TestClient):
    """トークンなしのフラグメント要求は 401 HTML エラーを返す."""
    response = client.get(FRAGMENT_URL, headers=HX_HEADERS)
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers.get("www-authenticate") == "Bearer"
    data = _error_data(html.fromstring(response.text))
    assert data["code"]
    assert data["message"]
    assert data["request_id"].startswith("req-")
    assert len(data["retry_buttons"]) == 1


def test_app_exception_force_error_returns_html(auth_client: TestClient):
    """force_error=app は元 status(500) で HTML エラーを返す."""
    response = auth_client.get(FRAGMENT_URL, params={"force_error": "app"}, headers=HX_HEADERS)
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("text/html")
    data = _error_data(html.fromstring(response.text))
    assert data["code"] == "FRAGMENT_TEST_ERROR"
    assert data["message"] == "Flag fragment failure"
    assert data["request_id"].startswith("req-")
    assert len(data["retry_buttons"]) == 1


def test_http_exception_force_error_returns_html(auth_client: TestClient):
    """force_error=http は元 status(404) で HTML エラーを返す."""
    response = auth_client.get(FRAGMENT_URL, params={"force_error": "http"}, headers=HX_HEADERS)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    data = _error_data(html.fromstring(response.text))
    assert data["code"] == "HTTP_ERROR"
    assert data["message"] == "Fragment not found"
    assert len(data["retry_buttons"]) == 1


def test_force_error_is_disabled_outside_test_env(auth_client: TestClient, monkeypatch):
    """is_test=False では force_error フックが発火せず 200 を返す（本番常設フックの暴走防止）."""
    import sys

    router_module = sys.modules["app.api.fragments.router"]

    class ProdSettings:
        is_test = False

    monkeypatch.setattr(router_module, "get_settings", lambda: ProdSettings())

    for mode in ("app", "http"):
        response = auth_client.get(FRAGMENT_URL, params={"force_error": mode}, headers=HX_HEADERS)
        assert response.status_code == 200


def test_unregistered_fragment_path_returns_html_404(auth_client: TestClient):
    """未登録の /fragments/* パス(Starlette 404)も HTML エラーを返す."""
    response = auth_client.get("/fragments/dashboard/no-such-part", headers=HX_HEADERS)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    data = _error_data(html.fromstring(response.text))
    assert data["code"] == "HTTP_ERROR"
    assert len(data["retry_buttons"]) == 1


def test_json_route_with_hx_request_stays_json(client: TestClient):
    """/api/v1/* は HX-Request 付きでも JSON envelope を維持する."""
    response = client.get("/api/v1/does-not-exist", headers=HX_HEADERS)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    # Starlette HTTPException ハンドラ登録後は統一 envelope で返る（HTML 化はしない）。
    assert body["error"]["code"] == "HTTP_ERROR"
    assert "meta" in body
    assert response.text.strip().startswith("{")


def test_request_id_shared_between_handlers():
    """同一リクエストの request_id が request.state で共有される."""
    import asyncio

    from app.exceptions.base import AppException
    from app.exceptions.handlers import app_exception_handler, http_exception_handler

    async def _run():
        request = SimpleNamespace(
            url=SimpleNamespace(path=FRAGMENT_URL),
            method="GET",
            headers={"HX-Request": "true"},
            state=SimpleNamespace(),
        )
        first = await http_exception_handler(
            request, __import__("fastapi").HTTPException(status_code=403, detail="first")
        )
        rid = request.state.sia_request_id
        second = await app_exception_handler(
            request,
            AppException(message="second", error_code="SECOND", status_code=500),
        )
        return rid, first.body.decode(), second.body.decode()

    request_id, first_body, second_body = asyncio.run(_run())
    assert request_id.startswith("req-")
    assert request_id in first_body
    assert request_id in second_body


def test_generic_error_retry_keeps_get_and_closest_target(auth_client: TestClient):
    """通常のエラー再試行は hx-get / closest .error-fragment を維持する."""
    response = auth_client.get(FRAGMENT_URL, params={"force_error": "app"}, headers=HX_HEADERS)
    doc = html.fromstring(response.text)
    retry = doc.xpath("//button[contains(@class,'error-fragment__retry')]")[0]
    assert retry.get("hx-get") == FRAGMENT_URL
    assert retry.get("hx-target") == "closest .error-fragment"
    assert not retry.get("hx-post")
