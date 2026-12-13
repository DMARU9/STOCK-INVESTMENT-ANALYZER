"""PR11: EDINET一時ファイル掃除の回帰テスト.

対象:
1. `download_and_extract` の成功時に ZIP と展開ディレクトリ全体が残らない
   （cleanup が内部 XBRL ファイルを渡されても所有ディレクトリごと消す）
2. 書類処理（`process_document`）の成功時・例外時いずれでも
   一時ディレクトリ (`work_dir`) 配下が空になる
3. 展開失敗（XBRLなしZIP）でも一時ディレクトリが残らない
4. `download_and_extract_root` がパース後も一時物を残さない
5. SQL echo の既定: DEBUGでも本番環境では echo が出ない
   （新しい設定 `DB_ECHO_SQL` が明示された場合のみ DEBUG で echo する）
"""

from __future__ import annotations

import asyncio
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.services.data_synchronization.market_data.edinet.download_service import (
    EdinetDownloadService,
)
from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)

XML_CONTENT = b"<root><d>1</d></root>"


def _zip_bytes(xml: bytes = XML_CONTENT) -> bytes:
    bio = BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("SAMPLE/XBRL/PublicDoc/sample.xbrl", xml)
    return bio.getvalue()


def _zip_without_xbrl() -> bytes:
    bio = BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("readme.txt", b"hello")
    return bio.getvalue()


class DummyAPIClient:
    """ZIPバイト列を返すだけのスタブAPIクライアント."""

    def __init__(self, zip_bytes: bytes) -> None:
        """Initialize with zip payload bytes."""
        self._zip = zip_bytes

    async def download_document(self, doc_id: str) -> bytes:
        """Return the stubbed zip bytes."""
        await asyncio.sleep(0)
        return self._zip


def _list_work_dir(work_dir: Path) -> list[Path]:
    if not work_dir.exists():
        return []
    return sorted(work_dir.rglob("*"))


# ---------------------------------------------------------------------------
# 1. cleanup: 内部ファイルを受け取っても所有ディレクトリごと消す
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_download_and_cleanup_leaves_work_dir_empty_on_success(tmp_path: Path) -> None:
    """成功経路: download_and_extract 後に cleanup すると work_dir が空になる."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)

    extracted = await svc.download_and_extract("DOC-OK")
    assert Path(extracted).exists()
    # ZIP も展開物も work_dir 配下に残っている（修正前はここが残存の正体）
    leftovers_before = _list_work_dir(work_dir)
    assert leftovers_before, "展開物が work_dir 配下にあるはず"

    svc.cleanup(Path(extracted))

    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_process_document_success_leaves_work_dir_empty(tmp_path: Path) -> None:
    """正常系: process_document 完了後に work_dir が空になる."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    download = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)

    def parser_callable(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    async def saver_callable(_payload: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {"saved": True}

    class DummyConverter:
        def to_pydantic(self, data: Any) -> Any:
            return data

        def from_pydantic(self, model: Any) -> Any:
            return model

    svc = EdinetAggregateUpdateService(
        download_service=download,
        parser_saver_pairs=[(parser_callable, DummyConverter(), saver_callable)],
    )
    summary = await svc.process_document("DOC-SUCCESS", transaction_atomic=False)
    assert summary["results"][0]["status"] == "ok"
    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_process_document_exception_leaves_work_dir_empty(tmp_path: Path) -> None:
    """例外系（パーサが例外）でも、process_document 後に work_dir が空になる."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    download = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)

    def parser_callable(root: Any, *args: Any) -> dict[str, Any]:
        raise RuntimeError("parser boom")

    async def saver_callable(_payload: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {"saved": True}

    class DummyConverter:
        def to_pydantic(self, data: Any) -> Any:
            return data

        def from_pydantic(self, model: Any) -> Any:
            return model

    svc = EdinetAggregateUpdateService(
        download_service=download,
        parser_saver_pairs=[(parser_callable, DummyConverter(), saver_callable)],
    )
    # parser 例外は process_document 内の _process_entry が error として集める
    summary = await svc.process_document("DOC-EXC", transaction_atomic=False)
    assert summary["results"][0]["status"] == "error"
    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_process_document_hard_exception_leaves_work_dir_empty(tmp_path: Path) -> None:
    """例外系（download_and_extract 自体が例外）でも work_dir が空になる."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    download = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)
    original = download.download_and_extract

    async def flaky(doc_id: str) -> Path:
        # 実サービスを呼んで一時物を作った上で例外を投げる経路を模す:
        # ここではまず成功させるが、process_document の finally は
        # extracted_path が取れなかった場合も掃除が要るため、
        # 「ダウンロード成功後に後段で例外」ケースは別テストで担保し、
        # ここでは download 自体の例外で残存なしを確認する
        await original(doc_id)
        # 後段例外を模して一時物を残したまま例外にする
        raise RuntimeError("download boom after extract")

    # process_document は download_and_extract の例外を伝播させる
    download.download_and_extract = flaky  # type: ignore[method-assign]

    def parser_callable(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    async def saver_callable(_payload: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    class DummyConverter:
        def to_pydantic(self, data: Any) -> Any:
            return data

        def from_pydantic(self, model: Any) -> Any:
            return model

    svc = EdinetAggregateUpdateService(
        download_service=download,
        parser_saver_pairs=[(parser_callable, DummyConverter(), saver_callable)],
    )
    with pytest.raises(RuntimeError, match="download boom"):
        await svc.process_document("DOC-HARD", transaction_atomic=False)
    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_download_failure_unextractable_zip_leaves_work_dir_empty(
    tmp_path: Path,
) -> None:
    """展開失敗（XBRLなし）でも、例外時の一時ディレクトリが残らない."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_without_xbrl()), work_dir=work_dir)
    with pytest.raises(FileNotFoundError):
        await svc.download_and_extract("DOC-BADZIP")
    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_download_and_extract_root_leaves_work_dir_empty(tmp_path: Path) -> None:
    """download_and_extract_root はパース後に一時物を残さない."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)
    root = await svc.download_and_extract_root("DOC-ROOT")
    assert root.tag == "root"
    assert _list_work_dir(work_dir) == [], _list_work_dir(work_dir)


@pytest.mark.asyncio
async def test_cleanup_of_work_dir_itself_is_noop(tmp_path: Path) -> None:
    """cleanup(work_dir) は work_dir 自体を消さず、次回ダウンロードもできる."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)

    svc.cleanup(work_dir)
    assert work_dir.exists()

    # work_dir が消えていないため、そのままダウンロード→cleanup ができる
    extracted = await svc.download_and_extract("DOC-AFTER-NOOP")
    assert Path(extracted).exists()
    svc.cleanup(Path(extracted))
    assert _list_work_dir(work_dir) == []


@pytest.mark.asyncio
async def test_cleanup_of_unrelated_file_does_not_delete_work_root(tmp_path: Path) -> None:
    """work_dir 外のファイルを cleanup しても work_dir 自体は消えない（安全性）."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    unrelated = tmp_path / "keep.txt"
    unrelated.write_text("keep")

    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=work_dir)
    svc.cleanup(unrelated)
    assert not unrelated.exists()
    assert work_dir.exists()


# ---------------------------------------------------------------------------
# 5. SQL echo の既定
# ---------------------------------------------------------------------------


def _engine_echo_kwargs(settings: Any) -> dict[str, Any]:
    with patch("app.utils.database.get_settings", return_value=settings), patch(
        "app.utils.database.create_async_engine"
    ) as mock_create:
        mock_create.return_value = MagicMock()
        from app.utils.database import create_engine

        create_engine()
        return mock_create.call_args[1]


_UNSET = object()


def _make_settings(*, debug: bool, env: str, db_echo_sql: Any = _UNSET) -> MagicMock:
    attrs = ["DATABASE_URL", "DEBUG", "ENV", "DB_POOL_SIZE", "DB_MAX_OVERFLOW"]
    if db_echo_sql is not _UNSET:
        attrs.append("DB_ECHO_SQL")
    mock = MagicMock(spec=attrs)
    mock.DATABASE_URL = "sqlite+aiosqlite:///./test_db.sqlite"
    mock.DEBUG = debug
    mock.ENV = env
    mock.DB_POOL_SIZE = 5
    mock.DB_MAX_OVERFLOW = 10
    if db_echo_sql is not _UNSET:
        mock.DB_ECHO_SQL = db_echo_sql
    return mock


def test_sql_echo_off_in_production_even_when_debug() -> None:
    """本番（ENV=production）では DEBUG=True でも SQL echo が出ない."""
    settings = _make_settings(debug=True, env="production")
    kwargs = _engine_echo_kwargs(settings)
    assert kwargs["echo"] is False


def test_sql_echo_on_in_development_when_debug() -> None:
    """開発（ENV=development）では DEBUG=True で SQL echo が出る（従来動作を維持）."""
    settings = _make_settings(debug=True, env="development")
    kwargs = _engine_echo_kwargs(settings)
    assert kwargs["echo"] is True


def test_sql_echo_explicit_true_in_production() -> None:
    """DB_ECHO_SQL=true が明示されたら本番でも echo する（設定方式は現行に合わせる）."""
    settings = _make_settings(debug=True, env="production", db_echo_sql=True)
    kwargs = _engine_echo_kwargs(settings)
    assert kwargs["echo"] is True


def test_sql_echo_explicit_false_suppresses_even_in_development() -> None:
    """DB_ECHO_SQL=false なら開発でも echo しない."""
    settings = _make_settings(debug=True, env="development", db_echo_sql=False)
    kwargs = _engine_echo_kwargs(settings)
    assert kwargs["echo"] is False


def test_sql_echo_off_when_debug_false_and_unset() -> None:
    """DEBUG=False で DB_ECHO_SQL 未設定なら echo しない."""
    settings = _make_settings(debug=False, env="development")
    kwargs = _engine_echo_kwargs(settings)
    assert kwargs["echo"] is False
