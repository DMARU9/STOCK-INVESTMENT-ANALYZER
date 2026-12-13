"""PR9: EDINET API 接続先の現行化と書類コード表の是正の回帰テスト.

対象（修正前では失敗する想定）:
1. 接続先 URL が現行ホスト ``https://api.edinet-fsa.go.jp/api/v2`` で、
   環境変数 ``EDINET_API_BASE_URL`` で上書きできること。
   書類ダウンロード側も同じホスト前提であること。
2. リトライ時に閉じたセッションを再利用せず、本来の例外が見えること
   （``RuntimeError: Session is closed`` で隠れないこと）。
3. レスポンスが JSON でない場合（HTML 等）に原因が分かるエラーになること。
4. 書類コード表の実値: 四半期=140、半期=160、訂正四半期=150、
   訂正半期=170、訂正有価証券=130。訂正系（130/150/170）が親書類への
   上書き対象として一貫して扱われること。

実 API キーは使わず、すべてモックで検証する。
"""

from __future__ import annotations

from datetime import date
from typing import Any

import aiohttp
import pytest
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from app.services.data_synchronization.market_data.edinet.common.api_client import (
    EdinetAPIClient,
)
from app.services.data_synchronization.market_data.edinet.common import doc_types as _doc_types
from app.services.data_synchronization.market_data.edinet.common.doc_types import (
    DOC_TYPE_ANNUAL,
    DOC_TYPE_ANNUAL_CORRECTION,
    DOC_TYPE_QUARTERLY,
    DOC_TYPE_SEMIANNUAL,
    effective_doc_id,
    report_type_for_doc,
)

# 訂正四半期（150）・訂正半期（170）の定数は PR9 で追加される。
# 修正前コードでも収集エラーではなく各テストの assertion で失敗するよう getattr で受ける。
DOC_TYPE_QUARTERLY_CORRECTION = getattr(_doc_types, "DOC_TYPE_QUARTERLY_CORRECTION", None)
DOC_TYPE_SEMIANNUAL_CORRECTION = getattr(_doc_types, "DOC_TYPE_SEMIANNUAL_CORRECTION", None)


def _doc(
    doc_id: str = "D1",
    doc_type: str = "120",
    *,
    sec_code: str = "72030",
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


# ---------------------------------------------------------------------------
# 1. 接続先 URL（現行ホスト＋上書き可能性）
# ---------------------------------------------------------------------------


def test_default_base_url_is_current_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """既定の接続先が現行ホスト ``api.edinet-fsa.go.jp`` である（旧ホストでない）."""
    monkeypatch.delenv("EDINET_API_BASE_URL", raising=False)
    client = EdinetAPIClient()
    assert client.base_url == "https://api.edinet-fsa.go.jp/api/v2"
    assert "disclosure.edinet-fsa.go.jp" not in client.base_url


def test_base_url_can_be_overridden_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """環境変数 ``EDINET_API_BASE_URL`` で接続先を上書きできる."""
    monkeypatch.setenv("EDINET_API_BASE_URL", "https://example.invalid/api/v2")
    client = EdinetAPIClient()
    assert client.base_url == "https://example.invalid/api/v2"


class _RecordingSession:
    """リクエスト URL とパラメータを記録するセッションモック."""

    def __init__(self, json_data: Any = None, bytes_data: bytes = b"", status: int = 200) -> None:
        self.json_data = json_data
        self.bytes_data = bytes_data
        self.status = status
        self.requested_urls: list[str] = []
        self.requested_params: list[dict[str, Any]] = []
        self.closed = False

    def get(self, *args: Any, **kwargs: Any):
        url = str(args[0]) if args else str(kwargs.get("url", ""))
        self.requested_urls.append(url)
        params = kwargs.get("params")
        self.requested_params.append(dict(params) if isinstance(params, dict) else {})
        session = self

        class _Resp:
            status = session.status

            async def json(self_inner):
                return session.json_data

            async def read(self_inner):
                return session.bytes_data

            def raise_for_status(self_inner):
                if session.status >= 400:
                    raise RuntimeError(f"HTTP {session.status}")

        class _Ctx:
            async def __aenter__(self_inner):
                return _Resp()

            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        return _Ctx()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_search_documents_uses_current_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """search_documents が現行ホストの ``documents.json`` へ問い合わせる."""
    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")
    monkeypatch.delenv("EDINET_API_BASE_URL", raising=False)
    session = _RecordingSession(json_data={"results": [{"docID": "A1"}]})
    client = EdinetAPIClient()
    results = await client.search_documents(date(2025, 6, 25), session=session)  # type: ignore[arg-type]
    assert results == [{"docID": "A1"}]
    assert session.requested_urls == ["https://api.edinet-fsa.go.jp/api/v2/documents.json"]


@pytest.mark.asyncio
async def test_download_document_uses_current_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """download_document も現行ホスト（``documents/{doc_id}``）を使う."""
    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")
    monkeypatch.delenv("EDINET_API_BASE_URL", raising=False)
    session = _RecordingSession(bytes_data=b"ZIPDATA")
    client = EdinetAPIClient()
    out = await client.download_document("S100TEST", session=session)  # type: ignore[arg-type]
    assert out == b"ZIPDATA"
    assert session.requested_urls == ["https://api.edinet-fsa.go.jp/api/v2/documents/S100TEST"]


# ---------------------------------------------------------------------------
# 2. リトライ時のセッション再生成（閉じたセッション再利用の不具合）
# ---------------------------------------------------------------------------


class _ClosingSession:
    """close 後に ``get`` すると ``Session is closed`` を投げるセッションモック.

    旧実装はリトライ時に閉じたセッションを再利用するため、
    本来の例外（HTTP 500 等）ではなく ``RuntimeError: Session is closed``
    で失敗する。モックでは、セッション生成回数を数えて検証する。
    """

    created = 0

    def __init__(self, fail_first: int = 1) -> None:
        type(self).created += 1
        self.calls = 0
        self.fail_first = fail_first
        self.closed = False

    def get(self, *args: Any, **kwargs: Any):
        if self.closed:
            raise RuntimeError("Session is closed")
        self.calls += 1
        should_fail = self.calls <= self.fail_first

        class _Resp:
            status = 500 if should_fail else 200

            async def json(self_inner):
                return {"results": [{"docID": "OK"}]}

            def raise_for_status(self_inner):
                if should_fail:
                    raise RuntimeError("HTTP 500 (original server error)")

        class _Ctx:
            async def __aenter__(self_inner):
                return _Resp()

            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        return _Ctx()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_retry_regenerates_owned_session_and_surfaces_original_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """自前セッションのリトライでは毎試行で新しいセッションを作り、本来の例外が見える.

    旧実装: 1回目で閉じたセッションを2回目以降も再利用し、
    ``Session is closed`` で本来の HTTP エラーが隠れる。
    """
    import asyncio

    from app.services.data_synchronization.market_data.edinet.common import api_client

    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")
    # リトライ間隔を無効化してテストを高速化する
    _real_sleep = asyncio.sleep

    async def _no_sleep(_delay: float) -> None:
        await _real_sleep(0)

    monkeypatch.setattr(api_client.asyncio, "sleep", _no_sleep)

    created_sessions: list[_ClosingSession] = []
    real_client_session = api_client.aiohttp.ClientSession

    def _factory(*args: Any, **kwargs: Any) -> _ClosingSession:
        # 1つ目のセッションは失敗し続け、2つ目は成功するセッションを返す
        sess = _ClosingSession(fail_first=1 if not created_sessions else 0)
        created_sessions.append(sess)
        return sess  # type: ignore[return-value]

    monkeypatch.setattr(api_client.aiohttp, "ClientSession", _factory)
    try:
        client = EdinetAPIClient(max_retries=3)
        results = await client.search_documents(date(2025, 6, 25), subscription_key="dummy_key")
        assert results == [{"docID": "OK"}]
        # セッション（自前生成分）は試行ごとに再生成されている
        assert len(created_sessions) >= 2
        # 閉じたセッションが再利用されていない
        assert created_sessions[0].closed is True
    finally:
        monkeypatch.setattr(api_client.aiohttp, "ClientSession", real_client_session)


@pytest.mark.asyncio
async def test_retry_exhaustion_surfaces_original_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """全リトライ失敗時は ``Session is closed`` ではなく本来の例外が伝播する."""
    import asyncio

    from app.services.data_synchronization.market_data.edinet.common import api_client

    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")

    _real_sleep = asyncio.sleep

    async def _no_sleep(_delay: float) -> None:
        await _real_sleep(0)

    monkeypatch.setattr(api_client.asyncio, "sleep", _no_sleep)

    class _AlwaysFailSession(_ClosingSession):
        def __init__(self) -> None:
            super().__init__(fail_first=999)

    def _factory(*args: Any, **kwargs: Any) -> _AlwaysFailSession:
        return _AlwaysFailSession()  # type: ignore[return-value]

    real_client_session = api_client.aiohttp.ClientSession
    monkeypatch.setattr(api_client.aiohttp, "ClientSession", _factory)
    try:
        client = EdinetAPIClient(max_retries=2)
        with pytest.raises(RuntimeError) as excinfo:
            await client.search_documents(date(2025, 6, 25), subscription_key="dummy_key")
        assert "Session is closed" not in str(excinfo.value)
        assert "HTTP 500" in str(excinfo.value)
    finally:
        monkeypatch.setattr(api_client.aiohttp, "ClientSession", real_client_session)


# ---------------------------------------------------------------------------
# 3. 非 JSON 応答のエラー化
# ---------------------------------------------------------------------------


def _content_type_error(message: str) -> aiohttp.ContentTypeError:
    """実 aiohttp が text/html 応答で ``resp.json()`` 時に投げる例外を再現する."""
    request_info = aiohttp.RequestInfo(
        url=URL("https://api.edinet-fsa.go.jp/api/v2/documents.json"),
        method="GET",
        headers=CIMultiDictProxy(CIMultiDict()),
        real_url=URL("https://api.edinet-fsa.go.jp/api/v2/documents.json"),
    )
    return aiohttp.ContentTypeError(request_info, (), status=200, message=message)


class _HtmlSession:
    """HTML（非 JSON）を返すセッションモック.

    実 aiohttp の ``resp.json()`` は、Content-Type が JSON でない場合に
    ``ValueError`` ではなく ``aiohttp.ContentTypeError`` を投げる。
    モック側も実例外型に合わせる（修正前のモックは ``ValueError`` で
    検出できず、変換コードが死にコードになる欠陥を見逃していた）。
    """

    def __init__(self) -> None:
        self.closed = False

    def get(self, *args: Any, **kwargs: Any):
        class _Resp:
            status = 200
            content_type = "text/html"
            headers: dict[str, str] = {"Content-Type": "text/html; charset=UTF-8"}

            async def json(self_inner):
                raise _content_type_error(
                    "Attempt to decode JSON with unexpected mimetype: text/html"
                )

            async def text(self_inner):
                return "<html><head><title>Error</title></head><body>Not Found</body></html>"

            def raise_for_status(self_inner):
                return None

        class _Ctx:
            async def __aenter__(self_inner):
                return _Resp()

            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        return _Ctx()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_non_json_response_raises_informative_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTML 等の非 JSON 応答は、原因が分かるエラー（JSON でない旨を含む）になる."""
    import asyncio

    from app.services.data_synchronization.market_data.edinet.common import api_client

    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")

    _real_sleep = asyncio.sleep

    async def _no_sleep(_delay: float) -> None:
        await _real_sleep(0)

    monkeypatch.setattr(api_client.asyncio, "sleep", _no_sleep)

    session = _HtmlSession()
    client = EdinetAPIClient(max_retries=1)
    with pytest.raises(Exception) as excinfo:
        await client.search_documents(
            date(2025, 6, 25), session=session, subscription_key="dummy_key"  # type: ignore[arg-type]
        )
    message = str(excinfo.value)
    # 原因が分かること: JSON でない応答であることと取得先が伝わる
    assert "non-JSON response" in message
    assert "documents.json" in message
    assert "Session is closed" not in message


class _BadJsonSession:
    """Content-Type は JSON だがボディが不正な応答を返すセッションモック.

    実 aiohttp はこの場合 ``ValueError``（JSONDecodeError）を投げる。
    """

    def __init__(self) -> None:
        self.closed = False

    def get(self, *args: Any, **kwargs: Any):
        class _Resp:
            status = 200
            headers: dict[str, str] = {"Content-Type": "application/json; charset=UTF-8"}

            async def json(self_inner):
                raise ValueError("Expecting value: line 1 column 1 (char 0)")

            def raise_for_status(self_inner):
                return None

        class _Ctx:
            async def __aenter__(self_inner):
                return _Resp()

            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        return _Ctx()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_invalid_json_body_raises_informative_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JSON マイムタイプでもボディが不正なら、原因が分かるエラーになる."""
    import asyncio

    from app.services.data_synchronization.market_data.edinet.common import api_client

    monkeypatch.setenv("EDINET_SUBSCRIPTION_KEY", "dummy_key")

    _real_sleep = asyncio.sleep

    async def _no_sleep(_delay: float) -> None:
        await _real_sleep(0)

    monkeypatch.setattr(api_client.asyncio, "sleep", _no_sleep)

    session = _BadJsonSession()
    client = EdinetAPIClient(max_retries=1)
    with pytest.raises(Exception) as excinfo:
        await client.search_documents(
            date(2025, 6, 25), session=session, subscription_key="dummy_key"  # type: ignore[arg-type]
        )
    message = str(excinfo.value)
    assert "non-JSON response" in message
    assert "documents.json" in message
    assert "Session is closed" not in message


# ---------------------------------------------------------------------------
# 4. 書類コード表の是正（実値）と訂正系の一貫扱い
# ---------------------------------------------------------------------------


def test_doc_type_code_table_values() -> None:
    """書類コード表が実値どおりである（半期=160、訂正四半期=150、訂正半期=170）."""
    assert DOC_TYPE_ANNUAL == "120"
    assert DOC_TYPE_ANNUAL_CORRECTION == "130"
    assert DOC_TYPE_QUARTERLY == "140"
    assert DOC_TYPE_QUARTERLY_CORRECTION == "150"
    assert DOC_TYPE_SEMIANNUAL == "160"
    assert DOC_TYPE_SEMIANNUAL_CORRECTION == "170"


@pytest.mark.parametrize(
    "doc_type,description,expected",
    [
        ("120", "有価証券報告書", "annual"),
        ("130", "訂正有価証券報告書", "annual"),
        ("140", "四半期報告書", "quarterly"),
        ("150", "訂正四半期報告書", "quarterly"),
        ("160", "半期報告書", "semiannual"),
        ("170", "訂正半期報告書", "semiannual"),
    ],
)
def test_report_type_by_code_and_description(
    doc_type: str, description: str, expected: str
) -> None:
    """コード＋書類名で報告書種別が決まる（訂正系も親種別に寄せる）."""
    doc = _doc(doc_type=doc_type, description=description)
    assert report_type_for_doc(doc) == expected


@pytest.mark.parametrize(
    "doc_type,description",
    [
        ("140", ""),  # コードのみ（書類名なし）でも四半期として拾える
        ("160", ""),
        ("150", ""),
        ("170", ""),
        ("130", ""),
        ("120", ""),
    ],
)
def test_report_type_by_code_only(doc_type: str, description: str) -> None:
    """書類名が空でも数値コードだけで種別が決まる（PR8の150誤り是正の回帰）."""
    doc = _doc(doc_type=doc_type, description=description)
    assert report_type_for_doc(doc) is not None
    # 正しい対応: 140→quarterly, 150→quarterly(訂正), 160→semiannual, 170→semiannual(訂正)
    expected_map = {
        "120": "annual",
        "130": "annual",
        "140": "quarterly",
        "150": "quarterly",
        "160": "semiannual",
        "170": "semiannual",
    }
    assert report_type_for_doc(doc) == expected_map[doc_type]


@pytest.mark.parametrize(
    "doc_type,description",
    [
        ("130", "訂正有価証券報告書"),
        ("150", "訂正四半期報告書"),
        ("170", "訂正半期報告書"),
        # コードのみの場合（書類名が空でも訂正として親へ上書きする）
        ("130", ""),
        ("150", ""),
        ("170", ""),
    ],
)
def test_correction_codes_resolve_to_parent_doc_id(doc_type: str, description: str) -> None:
    """訂正系（130/150/170）は ``parentDocID`` があれば親の doc_id に寄せる."""
    doc = _doc(doc_id="DCORR", doc_type=doc_type, description=description, parent="DPARENT")
    assert effective_doc_id(doc) == "DPARENT"


@pytest.mark.parametrize(
    "doc_type,description",
    [
        ("120", "有価証券報告書"),
        ("140", "四半期報告書"),
        ("160", "半期報告書"),
    ],
)
def test_non_correction_codes_keep_own_doc_id(doc_type: str, description: str) -> None:
    """非訂正（120/140/160）は親があっても自身の doc_id を保持する."""
    doc = _doc(doc_id="DOWN", doc_type=doc_type, description=description, parent="DPARENT")
    assert effective_doc_id(doc) == "DOWN"


def test_semiannual_code_160_is_not_quarterly_correction_by_mistake() -> None:
    """旧PR8の誤り（半期=150）を是正: 150は訂正四半期、160が半期である."""
    assert DOC_TYPE_SEMIANNUAL == "160"
    assert DOC_TYPE_QUARTERLY_CORRECTION == "150"
    doc = _doc(doc_type="160", description="")
    assert report_type_for_doc(doc) == "semiannual"
    doc150 = _doc(doc_type="150", description="")
    assert report_type_for_doc(doc150) == "quarterly"
