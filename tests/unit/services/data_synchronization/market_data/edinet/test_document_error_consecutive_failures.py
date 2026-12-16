"""書類単位エラーを連続失敗カウントから除外する回帰テスト.

対象:
- 壊れたXML（header.htmのXMLSyntaxError相当）が連続しても、
  並列・逐次の両経路で処理が継続し、後続の正常書類が処理される
- 失敗件数・失敗詳細には書類エラーが残る（error_category=document_error）
- 全体障害（403即時停止、接続障害・5xx・セーバ失敗の連続）は従来どおり停止する
- 成功した書類で連続失敗カウンタがリセットされる
"""

from __future__ import annotations

import asyncio
import zipfile
from collections import namedtuple
from datetime import date
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import ClientResponseError
from lxml import etree

_ConnectionKey = namedtuple(
    "ConnectionKey",
    ["host", "port", "is_ssl", "ssl", "proxy", "proxy_auth", "proxy_headers_hash"],
)


def _connector_error() -> aiohttp.ClientConnectorError:
    ck = _ConnectionKey(
        host="api.edinet-fsa.go.jp",
        port=443,
        is_ssl=True,
        ssl=True,
        proxy=None,
        proxy_auth=None,
        proxy_headers_hash=None,
    )
    return aiohttp.ClientConnectorError(
        connection_key=ck,  # type: ignore[arg-type]
        os_error=OSError(111, "Connection refused"),
    )

from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
    _is_document_error,
    _is_document_error_from_text,
    _is_forbidden_response,
)


def _doc(doc_id: str) -> dict[str, Any]:
    return {
        "docID": doc_id,
        "docTypeCode": "120",
        "secCode": "72030",
        "docDescription": "有価証券報告書",
        "submitDateTime": "2025-06-20",
        "filerName": "テスト",
    }


def _real_xml_syntax_error() -> etree.XMLSyntaxError:
    try:
        etree.fromstring(b"<root><unclosed>")
    except etree.XMLSyntaxError as e:
        return e
    raise AssertionError("XMLSyntaxError が発生しなかった")


class _Converter:
    def to_pydantic(self, data: Any) -> Any:
        return data

    def from_pydantic(self, model: Any) -> Any:
        return model


class _DummySession:
    """begin()/begin_nested() を持つ最小セッション."""

    class _Ctx:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *args: Any) -> None:
            return None

    def begin(self) -> "_DummySession._Ctx":
        return self._Ctx()

    def begin_nested(self) -> "_DummySession._Ctx":
        return self._Ctx()


def _parser(root: Any, *args: Any) -> dict[str, Any]:
    return {"a": 1}


# --- 分類ヘルパーの単体テスト ---


def test_classifier_xml_syntax_error_is_document_error() -> None:
    assert _is_document_error(_real_xml_syntax_error()) is True


def test_classifier_bad_zip_is_document_error() -> None:
    assert _is_document_error(zipfile.BadZipFile("File is not a zip file")) is True


def test_classifier_missing_xbrl_is_document_error() -> None:
    assert _is_document_error(FileNotFoundError("XBRL file not found in ZIP")) is True


def test_classifier_saver_runtime_error_is_not_document_error() -> None:
    assert _is_document_error(RuntimeError("saver boom")) is False


def test_classifier_parser_wrapper_with_saver_error_is_not_document_error() -> None:
    # SAVEPOINT経路の "parser error for doc ..." ラップ単体では書類エラーにしない
    assert _is_document_error(RuntimeError("parser error for doc DOC1: saver boom")) is False


def test_classifier_parser_wrapper_with_xml_error_is_document_error() -> None:
    exc = RuntimeError("parser error for doc DOC1: XMLSyntaxError: Premature end of data")
    assert _is_document_error(exc) is True


def test_classifier_403_is_not_document_error_and_is_forbidden() -> None:
    exc = ClientResponseError(
        request_info=None,  # type: ignore[arg-type]
        history=(),
        status=403,
        message="Forbidden",
    )
    assert _is_document_error(exc) is False
    assert _is_forbidden_response(exc) is True


def test_classifier_500_is_not_document_error_nor_forbidden() -> None:
    exc = ClientResponseError(
        request_info=None,  # type: ignore[arg-type]
        history=(),
        status=500,
        message="Internal Server Error",
    )
    assert _is_document_error(exc) is False
    assert _is_forbidden_response(exc) is False


def test_classifier_connection_error_is_not_document_error() -> None:
    assert _is_document_error(_connector_error()) is False


def test_classifier_text_xml_is_document_error() -> None:
    assert _is_document_error_from_text("Premature end of data in tag x line 1") is True
    assert _is_document_error_from_text("Start tag expected, '<' not found") is True


def test_classifier_text_saver_is_not_document_error() -> None:
    assert _is_document_error_from_text("saver boom") is False


def test_classifier_text_connection_is_not_document_error() -> None:
    assert _is_document_error_from_text("Cannot connect to host api.edinet-fsa.go.jp:443") is False


# --- 並列経路（max_workers=2, 非原子）: 壊れたXML連続でも継続 ---


class _ParallelDownloadService:
    """doc_idごとに壊れたXML／403／接続障害等を返すダウンロード代替."""

    def __init__(
        self,
        path: Path,
        docs: list[dict[str, Any]],
        *,
        broken_ids: set[str] | None = None,
        forbidden_id: str | None = None,
        connector_error_ids: set[str] | None = None,
    ):
        self._path = path
        self._docs = docs
        self._broken_ids = broken_ids or set()
        self._forbidden_id = forbidden_id
        self._connector_error_ids = connector_error_ids or set()
        self.downloaded: list[str] = []

    async def search_documents(self, target_date: date) -> list[dict[str, Any]]:
        return [d for d in self._docs if d["submitDateTime"] == target_date.isoformat()]

    async def download_and_extract(self, doc_id: str) -> Path:
        self.downloaded.append(doc_id)
        if doc_id == self._forbidden_id:
            raise ClientResponseError(
                request_info=None,  # type: ignore[arg-type]
                history=(),
                status=403,
                message="Forbidden",
            )
        if doc_id in self._connector_error_ids:
            raise _connector_error()
        if doc_id in self._broken_ids:
            raise _real_xml_syntax_error()
        return self._path

    def cleanup(self, path: Path) -> None:
        return None


def _make_parallel_service(
    tmp_path: Path,
    docs: list[dict[str, Any]],
    *,
    broken_ids: set[str] | None = None,
    forbidden_id: str | None = None,
    connector_error_ids: set[str] | None = None,
    max_workers: int = 2,
) -> tuple[EdinetAggregateUpdateService, _ParallelDownloadService]:
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")
    download = _ParallelDownloadService(
        p,
        docs,
        broken_ids=broken_ids,
        forbidden_id=forbidden_id,
        connector_error_ids=connector_error_ids,
    )

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(_parser, _Converter(), saver)],
        max_workers=max_workers,
    )
    return svc, download


@pytest.mark.asyncio
async def test_parallel_broken_xml_continues_past_threshold(tmp_path: Path) -> None:
    """並列: 壊れたXMLが閾値（5件）を超えて連続しても即時中止せず後続を処理する."""
    broken = {f"BROKEN{i}" for i in range(1, 8)}  # 7件連続で壊れる
    docs = [_doc(d) for d in [f"BROKEN{i}" for i in range(1, 8)] + ["OK1", "OK2"]]
    svc, download = _make_parallel_service(tmp_path, docs, broken_ids=broken, max_workers=2)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    # 中止されず最後まで進む
    assert summary["status"] == "completed"
    assert summary.get("aborted") is not True
    # 失敗は集計に残る
    assert summary["failed_documents"] == 7
    assert summary["processed_documents"] == 2
    assert len(download.downloaded) == 9
    # 失敗詳細に書類エラーの分類が付く
    details = summary["failed_documents_details"]
    assert len(details) == 7
    assert all(d.get("error_category") == "document_error" for d in details)


@pytest.mark.asyncio
async def test_parallel_forbidden_still_aborts_immediately(tmp_path: Path) -> None:
    """並列: 403は従来どおり即時停止する（安全装置を弱めない）.

    既存の test_parallel_pr の403テストと同じく、20件中全件を
    失敗させず少数で停止することを検証する（ウィンドウ内の先行
    ダウンロードの有無に依存しない）。
    """
    docs = [_doc(f"DOC{i}") for i in range(1, 21)]
    svc, download = _make_parallel_service(
        tmp_path, docs, forbidden_id="DOC1", max_workers=10
    )
    # DOC1だけ403では並列ウィンドウで結果が揺れるため、全doc_idを403化する
    download._forbidden_id = "ALL"  # type: ignore[attr-defined]
    # _ParallelDownloadService は単一ID判定のため、全件403用の代替に差し替える
    class _AllForbidden(_ParallelDownloadService):
        async def download_and_extract(self, doc_id: str) -> Path:
            self.downloaded.append(doc_id)
            raise ClientResponseError(
                request_info=None,  # type: ignore[arg-type]
                history=(),
                status=403,
                message="Forbidden",
            )

    p = tmp_path / "s.xbrl"
    if not p.exists():
        p.write_bytes(b"<root><d>1</d></root>")
    all_forbidden = _AllForbidden(p, docs)

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    svc = EdinetAggregateUpdateService(
        download_service=all_forbidden,  # type: ignore[arg-type]
        parser_saver_pairs=[(_parser, _Converter(), saver)],
        max_workers=10,
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary.get("aborted") is True
    assert summary["failed_documents"] >= 1
    assert summary["failed_documents"] < 20


@pytest.mark.asyncio
async def test_parallel_connection_errors_still_abort(tmp_path: Path) -> None:
    """並列: 接続障害が連続閾値に達したら従来どおり中止する."""
    docs = [_doc(f"CONN{i}") for i in range(1, 11)]
    svc, download = _make_parallel_service(
        tmp_path,
        docs,
        connector_error_ids={f"CONN{i}" for i in range(1, 11)},
        max_workers=2,
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary.get("aborted") is True
    assert summary.get("consecutive_failures") == 5
    assert summary["failed_documents"] == 5


@pytest.mark.asyncio
async def test_parallel_broken_xml_then_success_resets_counter(tmp_path: Path) -> None:
    """並列: 壊れたXMLの後に成功するとカウンタは増えず、後続も処理される."""
    docs = [_doc("BROKEN1"), _doc("BROKEN2"), _doc("OK1"), _doc("OK2")]
    svc, download = _make_parallel_service(
        tmp_path, docs, broken_ids={"BROKEN1", "BROKEN2"}, max_workers=2
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["failed_documents"] == 2
    assert summary["processed_documents"] == 2
    assert summary.get("consecutive_failures") == 0


# --- 逐次経路（max_workers=1）: 非原子・原子の両方で継続 ---


@pytest.mark.asyncio
async def test_sequential_nonatomic_broken_xml_continues(tmp_path: Path) -> None:
    """逐次・非原子: 壊れたXML連続でも後続の正常書類を処理する."""
    docs = [_doc(f"BROKEN{i}") for i in range(1, 8)] + [_doc("OK1")]
    svc, download = _make_parallel_service(
        tmp_path, docs, broken_ids={f"BROKEN{i}" for i in range(1, 8)}, max_workers=1
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary.get("aborted") is not True
    assert summary["failed_documents"] == 7
    assert summary["processed_documents"] == 1
    assert len(download.downloaded) == 8


@pytest.mark.asyncio
async def test_sequential_atomic_broken_xml_continues(tmp_path: Path) -> None:
    """逐次・原子: 壊れたXML連続でも後続の正常書類を処理する."""
    docs = [_doc(f"BROKEN{i}") for i in range(1, 8)] + [_doc("OK1")]
    svc, download = _make_parallel_service(
        tmp_path, docs, broken_ids={f"BROKEN{i}" for i in range(1, 8)}, max_workers=1
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=_DummySession(),  # type: ignore[arg-type]
        transaction_atomic=True,
    )
    assert summary["status"] == "completed"
    assert summary.get("aborted") is not True
    assert summary["failed_documents"] == 7
    assert summary["processed_documents"] == 1
    assert len(download.downloaded) == 8


@pytest.mark.asyncio
async def test_sequential_atomic_saver_failure_still_aborts(tmp_path: Path) -> None:
    """逐次・原子: セーバ恒常失敗（書類エラーでない）は従来どおり中止する."""
    docs = [_doc(f"DOC{i}") for i in range(1, 9)]
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")
    download = _ParallelDownloadService(p, docs)

    async def failing_saver(data: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("saver boom")

    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(_parser, _Converter(), failing_saver)],
        max_workers=1,
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=_DummySession(),  # type: ignore[arg-type]
        transaction_atomic=True,
    )
    assert summary["status"] == "failed"
    assert summary.get("aborted") is True
    assert summary["failed_documents"] == 5
    assert summary.get("consecutive_failures") == 5
    assert len(download.downloaded) == 5


@pytest.mark.asyncio
async def test_sequential_parser_xml_error_text_continues(tmp_path: Path) -> None:
    """逐次・非原子: パーサ由来のXML構文エラー（resultsのerror文字列）でも継続する.

    本番のヘッダー処理は process_document 内でパース失敗を results の
    error として返す経路があるため、その文字列分類を検証する。
    """

    def broken_parser(root: Any, *args: Any) -> dict[str, Any]:
        raise _real_xml_syntax_error()

    docs = [_doc(f"BROKEN{i}") for i in range(1, 8)] + [_doc("OK1")]
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")
    # BROKEN書類だけパーサを壊すため、doc_idごとに切り替えられるダウンロードを使う
    class _SwitchDownload(_ParallelDownloadService):
        async def download_and_extract(self, doc_id: str) -> Path:
            self.downloaded.append(doc_id)
            return self._path

    download = _SwitchDownload(p, docs)
    switch = {"broken": True}

    def switching_parser(root: Any, *args: Any) -> dict[str, Any]:
        # saver呼び出し回数ではなく、downloadedの末尾で判定する
        current = download.downloaded[-1] if download.downloaded else ""
        if current.startswith("BROKEN"):
            raise _real_xml_syntax_error()
        return {"a": 1}

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(switching_parser, _Converter(), saver)],
        max_workers=1,
    )
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary.get("aborted") is not True
    assert summary["failed_documents"] == 7
    # 非原子モードでは parser 失敗の書類も処理済みに数える現行仕様
    # （test_sqlite34_compat_pr10 の test_early_abort_on_consecutive_failures 参照）
    assert summary["processed_documents"] == 8
    assert len(download.downloaded) == 8


@pytest.mark.asyncio
async def test_mixed_document_and_global_errors_still_aborts(tmp_path: Path) -> None:
    """混在ケース: 書類エラーと全体障害が同居すれば全体障害側で数えて停止する.

    検証で見つかった弱点の回帰防止:
    - 非原子 results に「XML構文エラー＋セーバ失敗」が混ざる書類が連続する
    - 順序を入れ替えても（全体障害が後ろ／前）同じく停止する
    - 1書類に複数ペア（書類エラー用＋恒常失敗用）が同居しても停止する
    書類エラー単独のときだけ除外し、全体障害が1件でも混ざれば
    連続失敗に数えること（安全装置を弱めないこと）を検証する。
    """
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")
    docs = [_doc(f"DOC{i}") for i in range(1, 11)]

    def xml_parser(root: Any, *args: Any) -> dict[str, Any]:
        raise _real_xml_syntax_error()

    async def failing_saver(data: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("saver boom")

    async def ok_saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    # ペア順序「書類エラー → 全体障害」の両パターンを順に検証する
    for pairs in (
        [(xml_parser, _Converter(), ok_saver), (_parser, _Converter(), failing_saver)],
        [(_parser, _Converter(), failing_saver), (xml_parser, _Converter(), ok_saver)],
    ):
        download = _ParallelDownloadService(p, docs)
        svc = EdinetAggregateUpdateService(
            download_service=download,  # type: ignore[arg-type]
            parser_saver_pairs=pairs,
            max_workers=1,
        )
        summary = await svc.process_date_range(
            start_date=date(2025, 6, 20),
            end_date=date(2025, 6, 20),
            transaction_atomic=False,
        )
        assert summary["status"] == "failed", f"pairs order={pairs!r} summary={summary}"
        assert summary.get("aborted") is True
        assert summary["failed_documents"] == 5
        assert summary.get("consecutive_failures") == 5
        assert len(download.downloaded) == 5


@pytest.mark.asyncio
async def test_mixed_errors_atomic_still_aborts(tmp_path: Path) -> None:
    """逐次・原子の混在ケースでも全体障害側で数えて停止する（順序非依存）."""
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")
    docs = [_doc(f"DOC{i}") for i in range(1, 11)]

    def xml_parser(root: Any, *args: Any) -> dict[str, Any]:
        raise _real_xml_syntax_error()

    async def failing_saver(data: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("saver boom")

    async def ok_saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    for pairs in (
        [(xml_parser, _Converter(), ok_saver), (_parser, _Converter(), failing_saver)],
        [(_parser, _Converter(), failing_saver), (xml_parser, _Converter(), ok_saver)],
    ):
        download = _ParallelDownloadService(p, docs)
        svc = EdinetAggregateUpdateService(
            download_service=download,  # type: ignore[arg-type]
            parser_saver_pairs=pairs,
            max_workers=1,
        )
        summary = await svc.process_date_range(
            start_date=date(2025, 6, 20),
            end_date=date(2025, 6, 20),
            session=_DummySession(),  # type: ignore[arg-type]
            transaction_atomic=True,
        )
        assert summary["status"] == "failed", f"pairs order={pairs!r} summary={summary}"
        assert summary.get("aborted") is True
        assert summary["failed_documents"] == 5
        assert summary.get("consecutive_failures") == 5
        assert len(download.downloaded) == 5


# asyncio の明示インポートは並列スタブの将来拡張用に残す（未使用警告回避）
_ = asyncio
