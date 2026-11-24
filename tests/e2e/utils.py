"""Utility helpers for E2E tests."""

# flake8: noqa

from __future__ import annotations

import asyncio
import csv
import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Dict, List, Optional, TypeVar, Union

ARTIFACT_DIR = os.path.join(os.getcwd(), "tests", "e2e", "artifacts")

T = TypeVar("T")


@asynccontextmanager
async def get_test_engine() -> AsyncIterator[Any]:
    """テスト用の一時エンジンを作成し、確実にクリーンアップする.

    使用例:
        async with get_test_engine() as engine:
            async with engine.connect() as conn:
                # use connection
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.utils.database import get_database_url

    engine = create_async_engine(
        get_database_url(),
        pool_pre_ping=True,
        pool_size=2,  # テスト用に小さめ
        max_overflow=3,
    )
    try:
        yield engine
    finally:
        await engine.dispose()
        # dispose完了を確実にするため短時間待機
        await asyncio.sleep(0.05)


def run_async_safely(coro: Awaitable[T]) -> T:
    """既存のイベントループを使用して非同期関数を実行する（ループを閉じない）。

    テスト内で asyncio.run() を使用すると新しいイベントループが作成され、
    完了後に閉じられてしまい、後続のテストでイベントループが使えなくなります。
    このヘルパー関数は既存のイベントループを再利用します。

    Args:
        coro: 実行する非同期関数（コルーチン）

    Returns:
        非同期関数の実行結果

    Raises:
        RuntimeError: 実行中のイベントループ内から呼び出された場合
    """
    import gc
    import warnings

    try:
        # 既に実行中のloop があるかチェック
        asyncio.get_running_loop()
        # 実行中のループが存在する場合、同期的に実行できない
        raise RuntimeError(
            "Cannot run async function from within a running event loop. " "Use await instead."
        )
    except RuntimeError as e:
        # "no running event loop" のエラーの場合は問題なし
        if "running event loop" in str(e) and "no" not in str(e).lower():
            # 実行中のループがある場合のエラーは再raise
            raise

    # 実行中のループがないので、既存のループを取得または作成
    try:
        loop = asyncio.get_event_loop()
        # ループが閉じられているかチェック
        if loop.is_closed():
            raise RuntimeError("Loop is closed")
    except RuntimeError:
        # ループが存在しない、または閉じられている
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    # ループを閉じずに実行
    try:
        result = loop.run_until_complete(coro)
        return result
    finally:
        # 実行後にリソースをクリーンアップ
        # 未完了のタスクがあればクリーンアップ（ただしengine.dispose()のような重要な処理は完了させる）
        try:
            # 保留中のタスクを確認
            pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
            if pending:
                # タスクをキャンセルしないで、完了を待つ（最大5秒）
                try:
                    loop.run_until_complete(
                        asyncio.wait_for(
                            asyncio.gather(*pending, return_exceptions=True), timeout=5.0
                        )
                    )
                except asyncio.TimeoutError:
                    # タイムアウトした場合のみキャンセル
                    for task in pending:
                        task.cancel()
                    try:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    except Exception:
                        pass
        except Exception:
            pass

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                gc.collect()
        except Exception:
            pass


def _ensure_dir() -> None:
    os.makedirs(ARTIFACT_DIR, exist_ok=True)


def _safe_name(name: Optional[str]) -> str:
    if not name:
        return uuid.uuid4().hex
    # ファイル名として安全な形式に変換する
    return name.replace("@", "_").replace("/", "_")


def write_json_artifact(data: Dict[str, Any], name: Optional[str] = None) -> str:
    """JSON形式のアーティファクトを `tests/e2e/artifacts` に書き込み、ファイルパスを返す。

    Args:
        data: 書き込む JSON シリアライズ可能な辞書。
        name: ファイル名のベース（拡張子なし）。省略可。

    Returns:
        書き込んだファイルの絶対パス。
    """
    _ensure_dir()
    base = _safe_name(name)
    # name が指定されていれば固定名で上書き、なければタイムスタンプ付きで保存
    if name:
        filename = f"{base}.json"
    else:
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        filename = f"{ts}_{base}.json"
    path = os.path.join(ARTIFACT_DIR, filename)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return path


def write_csv_artifact(data: Union[Dict[str, Any], List[Dict[str, Any]]], name: str) -> str:
    """CSV形式のアーティファクトを書き込む。常に `name`.csv の固定名で上書きする。

    Args:
        data: 辞書または辞書のリスト。辞書なら1行、リストならヘッダ付きの複数行として書き込む。
        name: 出力ファイルのベース名（拡張子なし）。実行ごとに上書きされる。

    Returns:
        書き込んだファイルの絶対パス。
    """
    _ensure_dir()
    base = _safe_name(name)
    filename = f"{base}.csv"
    path = os.path.join(ARTIFACT_DIR, filename)

    def _to_str(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, (dict, list)):
            return json.dumps(v, ensure_ascii=False)
        return str(v)

    # 単一辞書 -> ヘッダ + 1行
    if isinstance(data, dict):
        keys = list(data.keys())
        # timestamp を先頭に移動する
        if "timestamp" in keys:
            keys = [k for k in keys if k != "timestamp"]
            keys.insert(0, "timestamp")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(keys)
            writer.writerow([_to_str(data.get(k)) for k in keys])
        return path

    # 辞書のリスト -> ヘッダは全キーの合計（安定化のためソート）
    if isinstance(data, list):
        if not data:
            # 空リストは空ファイルを作る
            open(path, "w", encoding="utf-8").close()
            return path
        # ヘッダを決定
        keys_set = {k for row in data for k in row.keys()}
        # timestamp を先頭に、それ以外はソートして続ける
        if "timestamp" in keys_set:
            other_keys = sorted(k for k in keys_set if k != "timestamp")
            keys = ["timestamp"] + other_keys
        else:
            keys = sorted(keys_set)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(keys)
            for row in data:
                writer.writerow([_to_str(row.get(k)) for k in keys])
        return path

    # サポート外の型は空ファイルにする
    open(path, "w", encoding="utf-8").close()
    return path


def write_text_artifact(text: str, name: Optional[str] = None) -> str:
    """テキストのアーティファクトを書き込み、ファイルパスを返す。name 指定時は固定名で上書きする。"""
    _ensure_dir()
    base = _safe_name(name)
    if name:
        filename = f"{base}.txt"
    else:
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        filename = f"{ts}_{base}.txt"
    path = os.path.join(ARTIFACT_DIR, filename)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def fetch_stock_master_for_artifact() -> List[Dict[str, Any]]:
    """同期版: stock_masterテーブルから全データを取得（テスト環境用）.

    Returns:
        stock_masterテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import create_engine, select

    from app.models.market_data.stock_master import StockMaster
    from app.utils.database import get_database_url

    # テスト環境用スキーム変換
    db_url = get_database_url()
    if db_url.startswith("postgresql+asyncpg://"):
        db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    elif db_url.startswith("sqlite+aiosqlite://"):
        db_url = db_url.replace("sqlite+aiosqlite://", "sqlite:///")

    engine = create_engine(db_url)
    try:
        from sqlalchemy.orm import Session

        with Session(engine) as session:
            result = session.execute(select(StockMaster))
            rows = result.scalars().all()
            return [
                {
                    "stock_code": row.stock_code,
                    "stock_name": row.stock_name,
                    "data_date": str(row.data_date) if row.data_date else None,
                    "is_active": row.is_active,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        engine.dispose()


async def fetch_stock_code_mapping_for_artifact() -> List[Dict[str, Any]]:
    """stock_code_mappingテーブルから全データを取得してアーティファクト用に返す。

    Returns:
        stock_code_mappingテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.stock_master import StockCodeMapping
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(StockCodeMapping))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "stock_code": row.stock_code,
                    "sec_code": row.sec_code,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_market_category_master_for_artifact() -> List[Dict[str, Any]]:
    """market_category_masterテーブルから全データを取得してアーティファクト用に返す。

    Returns:
        market_category_masterテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.stock_master import MarketCategoryMaster
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(MarketCategoryMaster))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "code": row.code,
                    "name": row.name,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_sector_33_master_for_artifact() -> List[Dict[str, Any]]:
    """sector_33_masterテーブルから全データを取得してアーティファクト用に返す。

    Returns:
        sector_33_masterテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.stock_master import Sector33Master
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(Sector33Master))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "code": row.code,
                    "name": row.name,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_sector_17_master_for_artifact() -> List[Dict[str, Any]]:
    """sector_17_masterテーブルから全データを取得してアーティファクト用に返す。

    Returns:
        sector_17_masterテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.stock_master import Sector17Master
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(Sector17Master))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "code": row.code,
                    "name": row.name,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_scale_master_for_artifact() -> List[Dict[str, Any]]:
    """scale_masterテーブルから全データを取得してアーティファクト用に返す。

    Returns:
        scale_masterテーブルの全レコードを辞書のリストで返す。
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.stock_master import ScaleMaster
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(ScaleMaster))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "code": row.code,
                    "name": row.name,
                    "created_at": (row.created_at.isoformat() if row.created_at else None),
                    "updated_at": (row.updated_at.isoformat() if row.updated_at else None),
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def cleanup_repository_delete_all(repo_class: type) -> None:
    """汎用 cleanup 関数。指定リポジトリの delete_all() メソッドを使用してデータを削除。

    Args:
        repo_class: BaseRepository を継承するリポジトリクラス

    Examples:
        await cleanup_repository_delete_all(EdinetProfitAndLossRepository)
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            repo = repo_class(session=session)
            await repo.delete_all()
            await session.commit()
    finally:
        await engine.dispose()


# ========== Fetch functions for test assertions ==========


async def fetch_edinet_profit_and_loss_rows() -> List[Dict[str, Any]]:
    """edinet_profit_and_loss テーブルから全データを取得する.

    Returns:
        edinet_profit_and_loss テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import join, select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetDocument, EdinetProfitAndLoss
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            stmt = select(EdinetProfitAndLoss, EdinetDocument).join(EdinetDocument)
            result = await session.execute(stmt)
            rows = result.all()
            return [
                {
                    "id": row[0].id,
                    "sec_code": row[1].sec_code,
                    "doc_id": row[1].doc_id,
                    "period_end_date": (
                        row[0].period_end_date.isoformat() if row[0].period_end_date else None
                    ),
                    "submission_date": (
                        row[1].submission_date.isoformat() if row[1].submission_date else None
                    ),
                    "fiscal_year": row[0].fiscal_year,
                    "report_type": row[1].report_type,
                    "net_sales": float(row[0].net_sales) if row[0].net_sales is not None else None,
                    "operating_income": (
                        float(row[0].operating_income)
                        if row[0].operating_income is not None
                        else None
                    ),
                    "eps": float(row[0].eps) if row[0].eps is not None else None,
                    "candidate_contexts": row[1].candidate_contexts,
                    "candidate_keys": row[1].candidate_keys,
                    "is_consolidated": row[0].is_consolidated,
                    "created_at": row[0].created_at.isoformat() if row[0].created_at else None,
                    "updated_at": row[0].updated_at.isoformat() if row[0].updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_edinet_stock_dividend_rows() -> List[Dict[str, Any]]:
    """edinet_stock_dividend テーブルから全データを取得する.

    Returns:
        edinet_stock_dividend テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import join, select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetDocument, EdinetStockDividend
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            stmt = select(EdinetStockDividend, EdinetDocument).join(EdinetDocument)
            result = await session.execute(stmt)
            rows = result.all()
            return [
                {
                    "id": row[0].id,
                    "sec_code": row[1].sec_code,
                    "doc_id": row[1].doc_id,
                    "period_end_date": (
                        row[0].period_end_date.isoformat() if row[0].period_end_date else None
                    ),
                    "submission_date": (
                        row[1].submission_date.isoformat() if row[1].submission_date else None
                    ),
                    "fiscal_year": row[0].fiscal_year,
                    "report_type": row[1].report_type,
                    "dividend_actual": (
                        float(row[0].dividend_actual)
                        if row[0].dividend_actual is not None
                        else None
                    ),
                    "candidate_contexts": row[1].candidate_contexts,
                    "candidate_keys": row[1].candidate_keys,
                    "is_consolidated": row[0].is_consolidated,
                    "created_at": row[0].created_at.isoformat() if row[0].created_at else None,
                    "updated_at": row[0].updated_at.isoformat() if row[0].updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_edinet_cash_flow_statement_rows() -> List[Dict[str, Any]]:
    """edinet_cash_flow_statement テーブルから全データを取得する.

    Returns:
        edinet_cash_flow_statement テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import join, select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetCashFlowStatement, EdinetDocument
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            stmt = select(EdinetCashFlowStatement, EdinetDocument).join(EdinetDocument)
            result = await session.execute(stmt)
            rows = result.all()
            return [
                {
                    "id": row[0].id,
                    "sec_code": row[1].sec_code,
                    "doc_id": row[1].doc_id,
                    "period_end_date": (
                        row[0].period_end_date.isoformat() if row[0].period_end_date else None
                    ),
                    "submission_date": (
                        row[1].submission_date.isoformat() if row[1].submission_date else None
                    ),
                    "fiscal_year": row[0].fiscal_year,
                    "report_type": row[1].report_type,
                    "operating_cf": (
                        float(row[0].operating_cf) if row[0].operating_cf is not None else None
                    ),
                    "candidate_contexts": row[1].candidate_contexts,
                    "candidate_keys": row[1].candidate_keys,
                    "is_consolidated": row[0].is_consolidated,
                    "created_at": row[0].created_at.isoformat() if row[0].created_at else None,
                    "updated_at": row[0].updated_at.isoformat() if row[0].updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_edinet_balance_sheet_rows() -> List[Dict[str, Any]]:
    """edinet_balance_sheet テーブルから全データを取得する.

    Returns:
        edinet_balance_sheet テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import join, select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetBalanceSheet, EdinetDocument
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            stmt = select(EdinetBalanceSheet, EdinetDocument).join(EdinetDocument)
            result = await session.execute(stmt)
            rows = result.all()
            return [
                {
                    "id": row[0].id,
                    "sec_code": row[1].sec_code,
                    "doc_id": row[1].doc_id,
                    "period_end_date": (
                        row[0].period_end_date.isoformat() if row[0].period_end_date else None
                    ),
                    "submission_date": (
                        row[1].submission_date.isoformat() if row[1].submission_date else None
                    ),
                    "fiscal_year": row[0].fiscal_year,
                    "report_type": row[1].report_type,
                    "total_assets": (
                        float(row[0].total_assets) if row[0].total_assets is not None else None
                    ),
                    "net_assets": (
                        float(row[0].net_assets) if row[0].net_assets is not None else None
                    ),
                    "shareholders_equity": (
                        float(row[0].shareholders_equity)
                        if row[0].shareholders_equity is not None
                        else None
                    ),
                    "bps": float(row[0].bps) if row[0].bps is not None else None,
                    "equity_ratio": (
                        float(row[0].equity_ratio) if row[0].equity_ratio is not None else None
                    ),
                    "candidate_contexts": row[1].candidate_contexts,
                    "candidate_keys": row[1].candidate_keys,
                    "is_consolidated": row[0].is_consolidated,
                    "created_at": row[0].created_at.isoformat() if row[0].created_at else None,
                    "updated_at": row[0].updated_at.isoformat() if row[0].updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_edinet_document_rows() -> List[Dict[str, Any]]:
    """edinet_document テーブルから全データを取得する.

    Returns:
        edinet_document テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetDocument
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(EdinetDocument))
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "doc_id": row.doc_id,
                    "sec_code": row.sec_code,
                    "submission_date": (
                        row.submission_date.isoformat() if row.submission_date else None
                    ),
                    "report_type": row.report_type,
                    "candidate_contexts": row.candidate_contexts,
                    "candidate_keys": row.candidate_keys,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()


async def fetch_screening_result_rows() -> List[Dict[str, Any]]:
    """screening_results テーブルから全データを取得する.

    Returns:
        screening_results テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.screening.screening_result import ScreeningResult
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            result = await session.execute(select(ScreeningResult))
            rows = result.scalars().all()
            result_list = [
                {
                    "id": row.id,
                    "symbol": row.symbol,
                    "evaluation_year": row.evaluation_year,
                    "fiscal_year_end": (
                        row.fiscal_year_end.isoformat() if row.fiscal_year_end else None
                    ),
                    "pass_required_conditions": row.pass_required_conditions,
                    "total_score": row.total_score,
                    "score_dividend": row.score_dividend,
                    "score_eps": row.score_eps,
                    "score_stability": row.score_stability,
                    "score_profitability": row.score_profitability,
                    "status": row.status,
                    "failed_conditions": row.failed_conditions,
                    "screening_details": row.screening_details,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
                for row in rows
            ]
            return result_list
    finally:
        await engine.dispose()


# ========== DB Verification Functions (Phase 1) ==========


def _new_verification_session() -> tuple[Any, Any]:
    """DB 検証ヘルバー共通の engine 生成と AsyncSession 生成.

    呼び出し側は ``engine.dispose()`` を ``finally`` で呼ぶこと。
    engine 生成を呼び出し側の ``try`` の外に置くことで、設定エラーは従来どおり
    呼び出し側へ伝播する。
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    return engine, AsyncSession(engine)


async def _verify_table_has_data_async(table_class: Any) -> bool:
    """テーブルに1行以上のデータが存在するかを非同期で確認する（内部用）.

    Args:
        table_class: SQLAlchemy のモデルクラス

    Returns:
        テーブルに1行以上のデータが存在する場合 True、存在しない場合 False
    """
    from sqlalchemy import func, select

    engine, session = _new_verification_session()
    try:
        async with session:
            result = await session.execute(select(func.count()).select_from(table_class))
            count = result.scalar()
            return count is not None and count > 0
    except Exception as e:
        import logging

        logging.warning(f"Failed to verify table {table_class.__tablename__}: {e}", exc_info=True)
        return False
    finally:
        await engine.dispose()


async def _cleanup_table_async(table_class: Any) -> None:
    """テーブルをクリーンアップ（全行削除）する（内部用）.

    Args:
        table_class: SQLAlchemy のモデルクラス
    """
    from sqlalchemy import delete

    engine, session = _new_verification_session()
    try:
        async with session:
            await session.execute(delete(table_class))
            await session.commit()
    except Exception as e:
        import logging

        logging.warning(f"Failed to cleanup table {table_class.__tablename__}: {e}", exc_info=True)
    finally:
        await engine.dispose()


async def _verify_table_is_empty_async(table_class: Any) -> bool:
    """テーブルが空かどうかを非同期で確認する（内部用）.

    Args:
        table_class: SQLAlchemy のモデルクラス

    Returns:
        テーブルが空である場合 True、1行以上のデータが存在する場合 False
    """
    from sqlalchemy import func, select

    engine, session = _new_verification_session()
    try:
        async with session:
            result = await session.execute(select(func.count()).select_from(table_class))
            count = result.scalar()
            return count is None or count == 0
    except Exception as e:
        import logging

        logging.warning(
            f"Failed to check if table {table_class.__tablename__} is empty: {e}",
            exc_info=True,
        )
        return False
    finally:
        await engine.dispose()


def verify_table_has_data(table_class: Any) -> bool:
    """テーブルに1行以上のデータが存在するかを確認する（同期ラッパー）.

    E2E テストから直接呼び出すことを想定します。

    Args:
        table_class: SQLAlchemy のモデルクラス

    Returns:
        テーブルに1行以上のデータが存在する場合 True、存在しない場合 False

    Example:
        from app.models.market_data.stock_price import Stocks1d
        assert verify_table_has_data(Stocks1d), "Stocks1d テーブルにデータが見つかりません"
    """
    return run_async_safely(_verify_table_has_data_async(table_class))


def verify_table_is_empty(table_class: Any) -> bool:
    """テーブルが空かどうかを確認する（同期ラッパー）.

    E2E テストから直接呼び出すことを想定します。

    Args:
        table_class: SQLAlchemy のモデルクラス

    Returns:
        テーブルが空である場合 True、1行以上のデータが存在する場合 False

    Example:
        from app.models.market_data.stock_price import Stocks1d
        assert verify_table_is_empty(Stocks1d), "Stocks1d テーブルがクリーンアップされていません"
    """
    return run_async_safely(_verify_table_is_empty_async(table_class))


def cleanup_table(table_class: Any) -> None:
    """テーブルをクリーンアップ（全行削除）する（同期ラッパー）.

    E2E テストから直接呼び出すことを想定します。

    Args:
        table_class: SQLAlchemy のモデルクラス

    Example:
        from app.models.market_data.stock_price import Stocks1d
        cleanup_table(Stocks1d)
    """
    run_async_safely(_cleanup_table_async(table_class))


# ========== Table-specific Verification Helpers ==========


def verify_stocks_1d_has_data() -> bool:
    """Stocks1d テーブルにデータが存在するかを確認する.

    Returns:
        Stocks1d テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_stocks_1d_has_data(), "Stocks1d テーブルにデータが見つかりません"
    """
    from app.models.market_data.stock_price import Stocks1d

    return verify_table_has_data(Stocks1d)


def verify_stock_master_has_data() -> bool:
    """StockMaster テーブルにデータが存在するかを確認する.

    Returns:
        StockMaster テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_stock_master_has_data(), "StockMaster テーブルにデータが見つかりません"
    """
    from app.models.market_data.stock_master import StockMaster

    return verify_table_has_data(StockMaster)


def verify_edinet_profit_and_loss_has_data() -> bool:
    """EdinetProfitAndLoss テーブルにデータが存在するかを確認する.

    Returns:
        EdinetProfitAndLoss テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_edinet_profit_and_loss_has_data(), "EdinetProfitAndLoss テーブルにデータが見つかりません"
    """
    from app.models.market_data.edinet import EdinetProfitAndLoss

    return verify_table_has_data(EdinetProfitAndLoss)


def verify_edinet_stock_dividend_has_data() -> bool:
    """EdinetStockDividend テーブルにデータが存在するかを確認する.

    Returns:
        EdinetStockDividend テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_edinet_stock_dividend_has_data(), "EdinetStockDividend テーブルにデータが見つかりません"
    """
    from app.models.market_data.edinet import EdinetStockDividend

    return verify_table_has_data(EdinetStockDividend)


def verify_edinet_cash_flow_statement_has_data() -> bool:
    """EdinetCashFlowStatement テーブルにデータが存在するかを確認する.

    Returns:
        EdinetCashFlowStatement テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_edinet_cash_flow_statement_has_data(), "EdinetCashFlowStatement テーブルにデータが見つかりません"
    """
    from app.models.market_data.edinet import EdinetCashFlowStatement

    return verify_table_has_data(EdinetCashFlowStatement)


def verify_edinet_balance_sheet_has_data() -> bool:
    """EdinetBalanceSheet テーブルにデータが存在するかを確認する.

    Returns:
        EdinetBalanceSheet テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_edinet_balance_sheet_has_data(), "EdinetBalanceSheet テーブルにデータが見つかりません"
    """
    from app.models.market_data.edinet import EdinetBalanceSheet

    return verify_table_has_data(EdinetBalanceSheet)


def verify_edinet_dividend_metrics_has_data() -> bool:
    """EdinetDividendMetrics テーブルにデータが存在するかを確認する.

    Returns:
        EdinetDividendMetrics テーブルに1行以上のデータが存在する場合 True

    Example:
        assert verify_edinet_dividend_metrics_has_data(), "EdinetDividendMetrics テーブルにデータが見つかりません"
    """
    from app.models.market_data.edinet import EdinetDividendMetrics

    return verify_table_has_data(EdinetDividendMetrics)


# ========== Artifact Verification Helpers ==========


def assert_artifact_written(artifact_name: str) -> bool:
    """Artifact ファイルが正しく生成されたことを確認する.

    Args:
        artifact_name: Artifact ファイル名のベース（拡張子なし）

    Returns:
        ファイルが存在する場合 True

    Raises:
        AssertionError: Artifact ファイルが見つからない場合、または空の場合

    Example:
        write_csv_artifact(data, name="test_xxx")
        assert_artifact_written("test_xxx")  # artifact ファイル確認が必須
    """
    base = _safe_name(artifact_name)
    filename = f"{base}.csv"
    path = os.path.join(ARTIFACT_DIR, filename)

    assert os.path.exists(path), (
        f"Artifact file not found: {path}. " f"Table data was updated but artifact was not written."
    )

    # ファイルが空でないことも確認
    file_size = os.path.getsize(path)
    assert file_size > 0, (
        f"Artifact file is empty: {path}. " f"Artifact must contain at least header row."
    )

    return True


async def fetch_edinet_dividend_metrics_rows() -> List[Dict[str, Any]]:
    """edinet_dividend_metrics テーブルから全データを取得する.

    Returns:
        edinet_dividend_metrics テーブルの全レコードを辞書のリストで返す
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.market_data.edinet import EdinetDividendMetrics, EdinetDocument
    from app.utils.database import get_database_url

    engine = create_async_engine(get_database_url())
    try:
        async with AsyncSession(engine) as session:
            stmt = select(EdinetDividendMetrics, EdinetDocument).join(EdinetDocument)
            result = await session.execute(stmt)
            rows = result.all()
            return [
                {
                    "id": row[0].id,
                    "sec_code": row[1].sec_code,
                    "doc_id": row[1].doc_id,
                    "period_end_date": (
                        row[0].period_end_date.isoformat() if row[0].period_end_date else None
                    ),
                    "submission_date": (
                        row[1].submission_date.isoformat() if row[1].submission_date else None
                    ),
                    "fiscal_year": row[0].fiscal_year,
                    "dividend_actual": (
                        float(row[0].dividend_actual)
                        if row[0].dividend_actual is not None
                        else None
                    ),
                    "eps": float(row[0].eps) if row[0].eps is not None else None,
                    "payout_ratio": (
                        float(row[0].payout_ratio) if row[0].payout_ratio is not None else None
                    ),
                    "is_consolidated": row[0].is_consolidated,
                    "created_at": row[0].created_at.isoformat() if row[0].created_at else None,
                    "updated_at": row[0].updated_at.isoformat() if row[0].updated_at else None,
                }
                for row in rows
            ]
    finally:
        await engine.dispose()
