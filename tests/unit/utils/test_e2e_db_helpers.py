"""DB 検証ヘルパーの例外伝播挙動の回帰テスト.

共通化（``_new_verification_session``）後も、engine 生成・dispose の失敗が
変更前どおり呼び出し側へ伝播することを確認する。クエリ失敗は従来どおり
各ヘルバーが捕捉して ``False`` / ``None`` を返す。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy.ext.asyncio as sae

_UTILS_PATH = Path(__file__).resolve().parents[2] / "e2e" / "utils.py"
_spec = importlib.util.spec_from_file_location("e2e_utils_under_test", _UTILS_PATH)
utils = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(utils)


class _Table:
    __tablename__ = "tbl"


class _Session:
    def __init__(self, engine):
        self.engine = engine

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, statement):
        raise RuntimeError("query failed")


class _Engine:
    def __init__(self, dispose_error: Exception | None):
        self.dispose_error = dispose_error

    async def dispose(self):
        if self.dispose_error is not None:
            raise self.dispose_error


@pytest.fixture
def patched_db(monkeypatch):
    def install(*, setup_error=None, dispose_error=None):
        def create_engine(url):
            return _Engine(dispose_error)

        monkeypatch.setattr(sae, "create_async_engine", create_engine)
        monkeypatch.setattr(sae, "AsyncSession", _Session)
        if setup_error is not None:
            monkeypatch.setattr(
                "app.utils.database.get_database_url",
                lambda: (_ for _ in ()).throw(setup_error),
            )
        else:
            monkeypatch.setattr(
                "app.utils.database.get_database_url",
                lambda: "sqlite+aiosqlite:///:memory:",
            )

    return install


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "helper",
    [
        utils._verify_table_has_data_async,
        utils._verify_table_is_empty_async,
        utils._cleanup_table_async,
    ],
)
async def test_setup_error_propagates(patched_db, helper):
    patched_db(setup_error=RuntimeError("no URL"))
    with pytest.raises(RuntimeError, match="no URL"):
        await helper(_Table())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "helper",
    [
        utils._verify_table_has_data_async,
        utils._verify_table_is_empty_async,
        utils._cleanup_table_async,
    ],
)
async def test_dispose_error_propagates(patched_db, helper):
    patched_db(dispose_error=RuntimeError("dispose failed"))
    with pytest.raises(RuntimeError, match="dispose failed"):
        await helper(_Table())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("helper", "expected"),
    [
        (utils._verify_table_has_data_async, False),
        (utils._verify_table_is_empty_async, False),
        (utils._cleanup_table_async, None),
    ],
)
async def test_query_error_is_swallowed_as_before(patched_db, helper, expected):
    patched_db()
    assert await helper(_Table()) is expected
