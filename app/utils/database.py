"""データベース接続とセッション管理のヘルパーモジュール.

SQLAlchemy の非同期エンジンとセッションメーカーの作成・管理を提供します。
FastAPI の ``Depends`` パターンで使用することを想定しています。

ノート:
        - ルートハンドラで ``get_db`` を依存関係として使用すると
            ``AsyncSession`` が取得できます。依存は正常終了時に commit を行い、
            例外発生時は rollback を行います。
        - Repository 層では commit を行わず、トランザクション境界は
            サービス層または API 層で管理してください。
"""

import asyncio
from collections.abc import AsyncGenerator, Awaitable
from functools import lru_cache
from typing import Any, Callable, TypeVar
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.utils.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _normalize_sqlite_url(url: str) -> str:
    """SQLite の絶対パス URL を 4 スラッシュ形式に正規化する.

    SQLAlchemy の SQLite URL は ``sqlite+aiosqlite:///`` の後にパスが続きます。
    パスが絶対パス（``/...`` で始まる）の場合、3 スラッシュのままだと
    ``//...`` がネットワークパス（ホスト名）として解釈され、相対パス扱いで
    ``unable to open database file`` になります。先頭が ``/`` のときは
    スラッシュを 1 本足して ``sqlite+aiosqlite:////...`` にします。

    ``./`` 付き・``~/`` 付き・ディレクトリを含まない単なるファイル名などの相対パス、
    既に 4 スラッシュの URL、Windows ドライブパス（``F:/...``）は変更しません。

    Args:
        url: ``sqlite``/``sqlite+<driver>`` スキームの接続 URL

    Returns:
        str: 正規化後の URL（SQLite 以外はそのまま）
    """
    scheme, sep, rest = url.partition("://")
    if not sep or not scheme.startswith("sqlite"):
        return url
    # rest は「区切りの 1 本 + パス」。
    if not rest.startswith("/"):
        return url
    path = rest[1:]
    # 既に 4 スラッシュ（先頭が "/"）・明示的な相対パス（"./"・"~/"）・
    # Windows ドライブパス（"F:/..."）は変更しない。
    if path.startswith(("/", ".", "~")):
        return url
    if len(path) >= 2 and path[1] == ":":
        return url
    # ディレクトリを含むパス（"tmp/app.db"）は絶対パス指定とみなして 4 スラッシュに。
    # 単なるファイル名（"relative.db"）は相対パス指定としてそのまま残す。
    if "/" not in path:
        return url
    return f"{scheme}:///{rest}"


def get_database_url() -> str:
    """
    データベース接続URLを取得.

    環境変数から設定を読み込み、PostgreSQL接続URLを構築する。
    非同期ドライバ（asyncpg）を使用する。

    Returns:
        str: データベース接続URL（例: postgresql+asyncpg://user:pass@host:port/dbname）
    """
    settings = get_settings()
    # settings/.env にフルな `DATABASE_URL` が設定されている場合はそれを優先します。
    # これにより、`DATABASE_URL` を変更するだけで SQLite 等へ切り替え可能になります。
    # 例: `sqlite+aiosqlite:///F:/path/to/db.sqlite3`
    full_url = getattr(settings, "DATABASE_URL", None)
    # tests may supply a MagicMock settings where accessing DATABASE_URL
    # returns another MagicMock. Only treat DATABASE_URL as set when it's
    # a str or bytes; otherwise fall back to building the URL from fields.
    if isinstance(full_url, bytes):
        try:
            full_url = full_url.decode()
        except Exception:
            full_url = None

    if isinstance(full_url, str) and full_url:
        parsed = urlparse(full_url)
        # ユーザが plain な `sqlite:///...` 形式を指定した場合、
        # SQLAlchemy 非同期用のドライバ表記に変換します。
        if parsed.scheme == "sqlite":
            if not full_url.startswith("sqlite+"):
                # 最初の 'sqlite://' を 'sqlite+aiosqlite://' に置換します
                full_url = full_url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        return _normalize_sqlite_url(full_url)

    # `DATABASE_URL` を必須とします。SQLite の場合は `sqlite:///...` 形式を指定してください。
    if not full_url:
        raise ValueError("No DATABASE_URL configured for database connection")

    # `sqlite:///...` のようにユーザが同期用スキーマで指定した場合、
    # 非同期用ドライバ表記に変換します（sqlite+aiosqlite://）。
    parsed = urlparse(full_url)
    if parsed.scheme == "sqlite":
        if not full_url.startswith("sqlite+"):
            full_url = full_url.replace("sqlite://", "sqlite+aiosqlite://", 1)

    return full_url


def create_engine() -> AsyncEngine:
    """
    非同期SQLAlchemyエンジンを作成.

    接続プール設定:
    - pool_size: 基本接続数（デフォルト: 5）
    - max_overflow: 追加接続数（デフォルト: 10）
    - pool_pre_ping: 接続前のヘルスチェック有効化
    - echo: SQL実行ログ出力（開発環境のみ）

    Returns:
        AsyncEngine: SQLAlchemy非同期エンジン
    """
    settings = get_settings()
    database_url = get_database_url()

    # SQL echo は明示設定 (DB_ECHO_SQL) があればそれに従い、なければ
    # DEBUG かつ非本番 (ENV != production) のときだけ有効にする。
    # 本番で DEBUG=True のまま全SQLを出す既定を安全側に寄せる。
    _echo_setting = getattr(settings, "DB_ECHO_SQL", None)
    # bool 型のみを明示設定として扱う（MagicMock 等の非boolは未設定扱い）
    if isinstance(_echo_setting, bool):
        echo_sql = _echo_setting
    else:
        _env = str(getattr(settings, "ENV", "") or "").lower()
        _env = _env if isinstance(_env, str) else ""
        _debug = getattr(settings, "DEBUG", False)
        echo_sql = bool(_debug) and _env != "production"

    # DB ドライバに応じて engine の kwargs を調整します（SQLite は pool_size/max_overflow を使用しない）
    engine_kwargs: dict = {
        "echo": echo_sql,
        "pool_pre_ping": True,
        "pool_recycle": 3600,
    }

    if not database_url.startswith("sqlite"):
        engine_kwargs.update(
            {
                "pool_size": settings.DB_POOL_SIZE,
                "max_overflow": settings.DB_MAX_OVERFLOW,
            }
        )
    else:
        # SQLite は並行書き込みで "database is locked" になりやすいため、
        # 接続レベルの待機(timeout/busy_timeout)を設定する。
        # 既定30秒: 定時バッチ等の短い書き込みと並走しても待って解消できるようにする。
        busy_timeout_ms = 30000
        engine_kwargs["connect_args"] = {
            "timeout": busy_timeout_ms / 1000,
        }

    engine = create_async_engine(database_url, **engine_kwargs)

    if database_url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA busy_timeout = 30000")
                cursor.execute("PRAGMA journal_mode = WAL")
                cursor.execute("PRAGMA synchronous = NORMAL")
            finally:
                cursor.close()

    # 接続情報は最小限のみログ出力する（認証情報は含めない）
    # DBパスや接続先ホストの有無のみを記録する
    extra_info = {"database_url_present": bool(getattr(settings, "DATABASE_URL", None))}
    logger.info("Database engine created", extra=extra_info)

    return engine


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """
    グローバルエンジンインスタンスを取得.

    シングルトンパターンでエンジンを管理する。
    初回呼び出し時にエンジンを作成し、以降は同じインスタンスを返す。

    Returns:
        AsyncEngine: SQLAlchemy非同期エンジン
    """
    return create_engine()


# 注: `get_session_maker` は意図的に削除しています。セッション作成を `get_db()` に集約し、
# `app` パッケージから公開の session-maker API を提供しない設計にしています。
# 外部スクリプトで session maker が必要な場合は、`get_engine()` を呼び出して
# ローカルで `async_sessionmaker` を構築してください。


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    非同期DBセッションを提供（FastAPI Depends用）.

    使用例:
        from fastapi import Depends
        from sqlalchemy.ext.asyncio import AsyncSession
        from app.utils.database import get_db

        @router.get("/items/")
        async def get_items(db: AsyncSession = Depends(get_db)):
            # dbセッションを使用してクエリ実行
            result = await db.execute(select(Item))
            return result.scalars().all()
        ```

    Yields:
        AsyncSession: 非同期DBセッション

    Note:
        トランザクション管理:
        - Repository層ではflush()のみを実行し、commit/rollbackは行いません
        - Service層/API層でトランザクション境界を管理します
        - このget_db()は、エンドポイント終了時に自動的にcommit/rollbackを実行します:
          * 正常終了時: 自動でcommit()
          * 例外発生時: 自動でrollback()
        - コンテキストマネージャとして動作し、必ずセッションをクローズします
    """
    engine = get_engine()
    session_maker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.error(
                "Database session error, rolling back",
                extra={"error": str(e), "error_type": type(e).__name__},
            )
            raise
        finally:
            await session.close()


async def close_db() -> None:
    """
    データベース接続をクローズ.

    アプリケーション終了時に呼び出し、全ての接続を適切にクローズする。
    FastAPIのlifespan eventで使用することを想定。

    使用例:
        ```python
        from contextlib import asynccontextmanager
        from fastapi import FastAPI

        @asynccontextmanager
        async def lifespan(app: FastAPI):
            # Startup
            yield
            # Shutdown
            await close_db()

        app = FastAPI(lifespan=lifespan)
        ```
    """
    engine = get_engine()
    await engine.dispose()
    logger.info("Database engine disposed")
    # 再初期化を可能にするためキャッシュをクリア
    try:
        # no get_session_maker to clear
        pass
    except Exception:
        pass
    try:
        get_engine.cache_clear()
    except AttributeError:
        pass


T = TypeVar("T")


def run_batch(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """ワンショットバッチを実行し、完了後にエンジンを破棄して確実に終了させる.

    ``get_engine()`` のエンジンは ``lru_cache`` のシングルトンであり、
    破棄しないままプロセスを終わらせようとすると、aiosqlite のワーカースレッドが
    非デーモンで残り、``asyncio.run()`` の後もプロセスが終了しなくなります
    （実測: 処理完了後約7分終了せず SIGTERM で停止した事例あり）。

    本ヘルパーはコルーチンを実行し、正常終了・例外のいずれでも
    ``close_db()`` でエンジンと接続プールを破棄してから呼び出し元へ戻ります。
    例外は破棄処理の成否にかかわらずそのまま再送出されます。

    Args:
        coro_factory: 実行対象のコルーチンを作るファクトリ（``lambda: _run(args)`` 形式）.
            コルーチンオブジェクトそのものは受け取りません（未実行のまま破棄されると
            警告になるためです）.

    Returns:
        コルーチンの戻り値（バッチの終了コードなど）.

    Raises:
        Exception: コルーチン内の例外をそのまま再送出します.
    """
    result: dict[str, Any] = {}

    async def _runner() -> None:
        try:
            result["value"] = await coro_factory()
        finally:
            try:
                await close_db()
            except Exception:  # noqa: BLE001  破棄失敗で本来の成否を隠さない
                logger.exception("Failed to dispose DB engine cleanly on batch exit")

    asyncio.run(_runner())
    # コルーチンが例外を送出した場合、ここには到達せず例外がそのまま伝播します。
    return result["value"]


async def flush_return(session: AsyncSession, return_value: Any) -> Any:
    """Session の flush を実行して指定値を返すヘルパー.

    Repository層ではコミットを行わず、flush（DBへの変更反映）のみを実行します。
    トランザクション管理（commit/rollback）はService層またはFastAPIのget_db()で行います。
    """
    # 補足:
    # - Repository 層はデータアクセスのみに専念し、トランザクション境界は
    #   上位層（Service 層または API 層）で管理する設計です。
    # - `flush()` は DB に変更を反映しますが、トランザクションはコミットしません。
    # - 例外が発生した場合はそのまま上位層に伝播させ、上位層で rollback を実行してください。
    try:
        await session.flush()
        return return_value
    except Exception as e:
        logger.exception("DB flush failed: %s", e)
        raise


async def flush_return_with_log(
    session: AsyncSession, return_value: Any, log, msg: str, *args: Any
) -> Any:
    """`flush_return` を呼び出し、失敗時に共通的なログ出力を行うヘルパー.

    Args:
        session: 非同期セッション
        return_value: 成功時に返す値
        log: 呼び出し元のロガーインスタンス
        msg: 失敗時にログ出力するメッセージ（書式文字列）
        *args: メッセージのフォーマット引数

    Returns:
        指定された `return_value`

    Raises:
        発生した例外をそのまま再送出します。
    """
    try:
        return await flush_return(session, return_value)
    except Exception:
        # flush_return が例外を発生させた場合、ここでは呼び出し元固有のログを追記します。
        # rollbackは上位層（Service層またはFastAPIのget_db()）で実行されます。
        log.exception(msg, *args)
        raise
