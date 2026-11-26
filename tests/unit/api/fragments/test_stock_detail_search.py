"""Story 2.1: 銘柄検索フラグメントの契約テスト.

Service 経由の DTO が ``text/html`` で描画され、該当なし／検索失敗が
既存契約に委ねられることを検証する。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from lxml import html

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.services import get_stock_master_service
from app.main import app
from app.schemas.stock_master import StockSearchCandidate, StockSearchResponse

HX_HEADERS = {"HX-Request": "true"}


@pytest.fixture
def auth_client(client: TestClient) -> TestClient:
    """認証済みクライアント（全フラグメント共通の override を使う）."""

    async def _fake_user():
        return SimpleNamespace(is_active=True, id=1)

    app.dependency_overrides[get_current_user] = _fake_user
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_current_user, None)


class FakeSearchService:
    """検索メソッドだけを持つ Fake Service."""

    def __init__(self, result=None, fail=False):
        """結果／失敗フラグを設定する."""
        self.result = result or StockSearchResponse(items=[], total=0, limit=100, offset=0)
        self.fail = fail
        self.seen = None

    async def search_symbols(self, query, *, limit=100, offset=0):
        """呼び出し引数を記録し、設定された結果を返す."""
        self.seen = (query, limit, offset)
        if self.fail:
            raise RuntimeError("search exploded")
        return self.result


def _use_service(service):
    """検索 Service だけを override し、テスト後に復元する."""
    app.dependency_overrides[get_stock_master_service] = lambda: service
    return service


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_stock_master_service, None)


def test_happy_fragment_renders_candidate_links(auth_client: TestClient):
    """候補 DTO が /stocks/{code} リンクとして描画される."""
    service = _use_service(
        FakeSearchService(
            StockSearchResponse(
                items=[
                    StockSearchCandidate(code="7203", name="トヨタ自動車"),
                    StockSearchCandidate(code="6758", name="ソニーグループ"),
                ],
                total=2,
                limit=100,
                offset=0,
            )
        )
    )
    res = auth_client.get(
        "/fragments/stock_detail/search", params={"q": "トヨタ"}, headers=HX_HEADERS
    )
    # ルーターが q を渡し、limit を 100 に丸め、offset を維持すること。
    assert service.seen == ("トヨタ", 100, 0)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    links = doc.xpath("//a[@href='/stocks/7203'] | //a[@href='/stocks/6758']")
    assert len(links) == 2
    assert "トヨタ自動車" in links[0].text_content()
    # キーボード JS が参照するセレクタと a11y 状態が描画側に存在すること。
    options = doc.xpath("//*[@data-stock-candidate]")
    assert len(options) == 2
    assert all(o.get("role") == "option" for o in options)
    assert all(o.get("aria-selected") == "false" for o in options)


def test_no_match_shows_fixed_message_and_keeps_query(auth_client: TestClient):
    """該当なしでは固定メッセージを出し、候補を推測しない（入力はフォーム側で保持）."""
    _use_service(FakeSearchService())
    res = auth_client.get(
        "/fragments/stock_detail/search", params={"q": "存在しない語"}, headers=HX_HEADERS
    )
    assert res.status_code == 200
    doc = html.fromstring(res.text)
    assert "該当なし。銘柄コードまたは名前を確認してください。" in res.text
    assert doc.xpath("//*[contains(@class,'stock-search-empty')]")
    assert not doc.xpath("//*[@data-stock-candidate]")


def test_search_page_form_preserves_query_on_no_match(auth_client: TestClient):
    """検索フォームの入力値は htmx 差し替え後も DOM に残る（JS でクリアしない）."""
    res = auth_client.get("/stocks")
    doc = html.fromstring(res.text)
    form = doc.xpath("//*[@data-stock-search-form]")[0]
    assert form.get("hx-get") == "/fragments/stock_detail/search"
    assert form.get("hx-target") == "#stock-search-results"
    assert doc.xpath("//*[@data-stock-search-input]")[0].get("name") == "q"
    container = doc.xpath("//*[@data-stock-search-results-container]")[0]
    # htmx 2.x は 4xx/5xx を既定で swap しないため、共有エラー描画を
    # 結果コンテナへ差し込むオーバーライドが必要（pass 1 の high 修正）。
    override = container.get("hx-on::before-swap") or ""
    assert "shouldSwap = true" in override
    assert ">= 400" in override


def test_search_failure_uses_shared_error_fragment(auth_client: TestClient):
    """検索失敗は共有 partials/error.html の HTML エラーへ委ねる."""
    _use_service(FakeSearchService(fail=True))
    res = auth_client.get(
        "/fragments/stock_detail/search", params={"q": "7203"}, headers=HX_HEADERS
    )
    assert res.status_code == 503
    assert res.headers["content-type"].startswith("text/html")
    doc = html.fromstring(res.text)
    alert = doc.xpath("//*[@role='alert']")[0]
    assert alert.get("data-error-code") == "STOCK_SEARCH_FAILED"


def test_fragment_passes_query_and_clamps_paging(auth_client: TestClient):
    """フラグメントが q を渡し limit/offset を丸めて Service へ渡す."""
    service = _use_service(FakeSearchService())
    res = auth_client.get(
        "/fragments/stock_detail/search",
        params={"q": "7203", "limit": 1000, "offset": 7},
        headers=HX_HEADERS,
    )
    assert res.status_code == 200
    assert service.seen == ("7203", 100, 7)

    service = _use_service(FakeSearchService())
    res = auth_client.get(
        "/fragments/stock_detail/search",
        params={"q": "7203", "limit": -5, "offset": -3},
        headers=HX_HEADERS,
    )
    assert res.status_code == 200
    assert service.seen == ("7203", 1, 0)
