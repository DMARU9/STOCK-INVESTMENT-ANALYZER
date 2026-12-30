"""IRBANK 補完データ取り込みサービス.

対象:
- jsf-margin-daily (period=1y)
- weekly-margin-balance (period=52w)
- dividends (edinet_code 必須)

設計方針:
- 新規IRBANKテーブルへ upsert（再実行で重複を作らない）
- 台帳 irbank_fetch_ledger で銘柄×データ種別の最終取得を管理
- 1回の実行は予算(request budget)内で未取得→古い順に処理
- 429 を受けたらその日の処理を打ち切って正常終了（台帳に状態を残す）
- DB書き込みは既存流儀に合わせて commit 前リトライ
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.irbank import (
    DividendHistory,
    IrbankFetchLedger,
    JsfMarginDaily,
    JsfReverseFee,
    WeeklyMarginBalance,
)
from app.models.market_data.irbank.irbank_models import IRBANK_SOURCE
from app.models.market_data.stock_master.stock_code_mapping import StockCodeMapping
from app.models.market_data.stock_master.stock_master import IS_ACTIVE, StockMaster
from app.utils.logger import get_logger

from .irbank_client import IrbankApiError, IrbankClient, IrbankRateLimitError

logger = get_logger(__name__)

DATA_KIND_JSF_MARGIN = "jsf_margin_daily"
DATA_KIND_WEEKLY_MARGIN = "weekly_margin_balance"
DATA_KIND_DIVIDEND = "dividend_history"
ALL_DATA_KINDS = (DATA_KIND_JSF_MARGIN, DATA_KIND_WEEKLY_MARGIN, DATA_KIND_DIVIDEND)

LEDGER_PENDING = "pending"
LEDGER_OK = "ok"
LEDGER_ERROR = "error"
LEDGER_RATE_LIMITED = "rate_limited"
LEDGER_SKIPPED = "skipped"

DEFAULT_REQUEST_BUDGET = 800
DEFAULT_RESERVE_REQUESTS = 200
DEFAULT_USAGE_LIMIT = 1000


@dataclass
class IrbankSyncSummary:
    """1回の実行サマリー."""

    data_kind: str
    budget: int
    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    rate_limited: bool = False
    remaining_before: Optional[int] = None
    remaining_after: Optional[int] = None
    notes: list[str] = field(default_factory=list)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _to_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, (int, float)):
        # yyyymmdd numeric
        s = str(int(value))
        if len(s) == 8:
            try:
                return datetime.strptime(s, "%Y%m%d").date()
            except ValueError:
                return None
    s = str(value).strip()
    # ISO datetime
    if "T" in s:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    # YYYYMMDD embedded
    if len(s) >= 8 and s[:8].isdigit():
        try:
            return datetime.strptime(s[:8], "%Y%m%d").date()
        except ValueError:
            pass
    # YYYY-MM などは日付化しない
    return None


def _to_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        return int(value)
    s = str(value).strip().replace(",", "")
    if s == "" or s.lower() in {"null", "none", "-"}:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value != value:
            return None
        return float(value)
    s = str(value).strip().replace(",", "").replace("%", "")
    if s == "" or s.lower() in {"null", "none", "-"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _pick(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
    # case-insensitive fallback
    lowered = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        lk = key.lower()
        if lk in lowered and lowered[lk] not in (None, ""):
            return lowered[lk]
    return None


def _normalize_rows(payload: Any) -> list[dict[str, Any]]:
    """APIレスポンスを row dict のリストに正規化する."""
    if payload is None:
        return []
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        # よくある包み: {data:[...]}, {items:[...]}, {result:[...]}
        for key in ("data", "items", "result", "rows", "values", "list"):
            v = payload.get(key)
            if isinstance(v, list):
                return [r for r in v if isinstance(r, dict)]
        # 日付キー -> 値 のマップ形式の場合
        rows: list[dict[str, Any]] = []
        for k, v in payload.items():
            if isinstance(v, dict):
                row = {"date": k, **v}
                rows.append(row)
        if rows:
            return rows
        # 単一オブジェクト
        if any(isinstance(v, (str, int, float)) for v in payload.values()):
            return [payload]
    return []


def _normalize_stock_code(code: str) -> str:
    s = str(code).strip()
    # 5桁末尾0のJPX表記を4桁に寄せる（既存DBが4桁中心のため）
    if len(s) == 5 and s.isdigit() and s.endswith("0"):
        return s[:4]
    return s


class IrbankSyncService:
    """IRBANK 取り込みの実行サービス."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        client: Optional[IrbankClient] = None,
        request_budget: int = DEFAULT_REQUEST_BUDGET,
        reserve_requests: int = DEFAULT_RESERVE_REQUESTS,
        usage_limit: int = DEFAULT_USAGE_LIMIT,
    ) -> None:
        self._session = session
        self._client = client
        self._request_budget = max(0, int(request_budget))
        self._reserve_requests = max(0, int(reserve_requests))
        self._usage_limit = max(1, int(usage_limit))

    @property
    def client(self) -> IrbankClient:
        if self._client is None:
            self._client = IrbankClient()
        return self._client

    async def run(self, *, data_kinds: Sequence[str] = ALL_DATA_KINDS) -> list[IrbankSyncSummary]:
        """指定データ種別を順に、予算内で取り込む."""
        summaries: list[IrbankSyncSummary] = []
        remaining_budget = self._request_budget

        # usage を見て予算を縮める（取れなければ既定予算で続行）
        remaining_remote = await self._safe_get_remaining()
        if remaining_remote is not None:
            allowed = max(remaining_remote - self._reserve_requests, 0)
            remaining_budget = min(remaining_budget, allowed)
            logger.info(
                "IRBANK usage: remaining=%s reserve=%s effective_budget=%s",
                remaining_remote,
                self._reserve_requests,
                remaining_budget,
            )

        for kind in data_kinds:
            if kind not in ALL_DATA_KINDS:
                raise ValueError(f"unknown data_kind: {kind}")
            if remaining_budget <= 0:
                summary = IrbankSyncSummary(data_kind=kind, budget=0, remaining_before=remaining_remote)
                summary.notes.append("budget_exhausted_before_start")
                summaries.append(summary)
                continue

            summary = IrbankSyncSummary(
                data_kind=kind,
                budget=remaining_budget,
                remaining_before=remaining_remote,
            )
            consumed = await self._run_kind(kind, remaining_budget, summary)
            remaining_budget = max(remaining_budget - consumed, 0)
            if remaining_remote is not None:
                remaining_remote = max(remaining_remote - consumed, 0)
                summary.remaining_after = remaining_remote
            summaries.append(summary)
            if summary.rate_limited:
                # 429: 当日分は打ち切って正常終了
                for rest in data_kinds[data_kinds.index(kind) + 1 :]:
                    s = IrbankSyncSummary(data_kind=rest, budget=remaining_budget, remaining_before=remaining_remote)
                    s.notes.append("stopped_due_to_rate_limit")
                    summaries.append(s)
                break
        return summaries

    async def _safe_get_remaining(self) -> Optional[int]:
        try:
            usage = await asyncio.to_thread(self.client.get_usage)
        except IrbankRateLimitError:
            return 0
        except Exception as e:  # noqa: BLE001
            logger.warning("IRBANK usage check failed; continue with local budget only: %s", e)
            return None
        return usage.remaining

    async def _run_kind(self, kind: str, budget: int, summary: IrbankSyncSummary) -> int:
        consumed = 0
        targets = await self._select_targets(kind, budget)
        if not targets:
            summary.notes.append("no_targets")
            return 0

        for target in targets:
            if consumed >= budget:
                break
            stock_code, edinet_code = target
            summary.attempted += 1
            try:
                record_count = await self._fetch_and_store(kind, stock_code, edinet_code)
                consumed += 1
                summary.succeeded += 1
                await self._upsert_ledger(
                    kind,
                    stock_code,
                    edinet_code,
                    status=LEDGER_OK,
                    error=None,
                    record_count=record_count,
                )
                await self._commit_with_retry()
            except IrbankRateLimitError as e:
                consumed += 1
                summary.rate_limited = True
                summary.notes.append("rate_limited_429")
                await self._upsert_ledger(
                    kind,
                    stock_code,
                    edinet_code,
                    status=LEDGER_RATE_LIMITED,
                    error=str(e)[:500],
                    record_count=None,
                )
                await self._commit_with_retry()
                logger.warning("IRBANK rate limited; stopping today's run: %s", e)
                break
            except Exception as e:  # noqa: BLE001
                consumed += 1
                summary.failed += 1
                await self._upsert_ledger(
                    kind,
                    stock_code,
                    edinet_code,
                    status=LEDGER_ERROR,
                    error=str(e)[:500],
                    record_count=None,
                )
                await self._commit_with_retry()
                logger.warning("IRBANK fetch failed kind=%s code=%s: %s", kind, stock_code, e)
        return consumed

    async def _select_targets(self, kind: str, budget: int) -> list[tuple[str, Optional[str]]]:
        """未取得優先・最終取得が古い順で対象を返す."""
        if kind == DATA_KIND_DIVIDEND:
            return await self._select_dividend_targets(budget)
        return await self._select_security_targets(kind, budget)

    async def _select_security_targets(self, kind: str, budget: int) -> list[tuple[str, Optional[str]]]:
        # 有効銘柄をベースに台帳を左結合し、未取得(NULL)→古い順
        ledger = IrbankFetchLedger
        stmt = (
            select(StockMaster.stock_code, ledger.last_fetched_at)
            .outerjoin(
                ledger,
                (ledger.stock_code == StockMaster.stock_code) & (ledger.data_kind == kind),
            )
            .where(StockMaster.is_active == IS_ACTIVE)
            .order_by(ledger.last_fetched_at.is_(None).desc(), ledger.last_fetched_at.asc(), StockMaster.stock_code.asc())
            .limit(budget)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(str(code), None) for code, _ in rows]

    async def _select_dividend_targets(self, budget: int) -> list[tuple[str, Optional[str]]]:
        # 配当は edinet_code 必須。stock_code_mapping から取得できる銘柄のみ対象。
        ledger = IrbankFetchLedger
        stmt = (
            select(StockMaster.stock_code, StockCodeMapping.sec_code, ledger.last_fetched_at)
            .join(StockCodeMapping, StockCodeMapping.stock_code == StockMaster.stock_code)
            .outerjoin(
                ledger,
                (ledger.stock_code == StockMaster.stock_code) & (ledger.data_kind == DATA_KIND_DIVIDEND),
            )
            .where(StockMaster.is_active == IS_ACTIVE)
            .order_by(ledger.last_fetched_at.is_(None).desc(), ledger.last_fetched_at.asc(), StockMaster.stock_code.asc())
            .limit(budget)
        )
        rows = (await self._session.execute(stmt)).all()
        # edinet_code は 'E01234' 形式/数字のみなど差異があり得るのでそのまま保持
        return [(str(code), str(sec) if sec else None) for code, sec, _ in rows]

    async def _fetch_and_store(self, kind: str, stock_code: str, edinet_code: Optional[str]) -> int:
        fetched_at = _utcnow()
        if kind == DATA_KIND_JSF_MARGIN:
            payload = await asyncio.to_thread(self.client.get_jsf_margin_daily, stock_code, period="1y")
            rows = _normalize_rows(payload)
            return await self._store_jsf_margin(stock_code, rows, fetched_at)
        if kind == DATA_KIND_WEEKLY_MARGIN:
            payload = await asyncio.to_thread(self.client.get_weekly_margin_balance, stock_code, period="52w")
            rows = _normalize_rows(payload)
            return await self._store_weekly_margin(stock_code, rows, fetched_at)
        if kind == DATA_KIND_DIVIDEND:
            if not edinet_code:
                raise IrbankApiError(f"edinet_code is required for dividend fetch: stock_code={stock_code}")
            payload = await asyncio.to_thread(self.client.get_dividends, edinet_code)
            rows = _normalize_rows(payload)
            return await self._store_dividends(stock_code, edinet_code, rows, fetched_at)
        raise ValueError(f"unknown kind: {kind}")

    async def _store_jsf_margin(self, stock_code: str, rows: list[dict[str, Any]], fetched_at: datetime) -> int:
        code = _normalize_stock_code(stock_code)
        margin_records: list[dict[str, Any]] = []
        fee_records: list[dict[str, Any]] = []
        for row in rows:
            target_date = _to_date(_pick(row, "date", "target_date", "day", "settlement_date", "record_date"))
            if target_date is None:
                continue
            margin_records.append(
                {
                    "stock_code": code,
                    "target_date": target_date,
                    "loan_new": _to_int(_pick(row, "loan_new", "new_loan", "financing_new", "lending_new")),
                    "loan_return": _to_int(_pick(row, "loan_return", "return_loan", "financing_return", "repayment")),
                    "loan_balance": _to_int(_pick(row, "loan_balance", "balance_loan", "financing_balance", "loan")),
                    "stock_new": _to_int(_pick(row, "stock_new", "new_stock", "borrowing_new", "stock_lending_new")),
                    "stock_return": _to_int(_pick(row, "stock_return", "return_stock", "borrowing_return", "stock_lending_return")),
                    "stock_balance": _to_int(_pick(row, "stock_balance", "balance_stock", "borrowing_balance", "stock_loan")),
                    "net_balance": _to_int(_pick(row, "net_balance", "net", "balance_net")),
                    "loan_ratio": _to_float(_pick(row, "loan_ratio", "ratio", "lending_ratio")),
                    "source": IRBANK_SOURCE,
                    "fetched_at": fetched_at,
                }
            )
            # 逆日歩は同レスポンスに含まれる場合がある。無ければスキップ。
            reverse_fee = _to_float(_pick(row, "reverse_fee", "reverse_daily_fee", "fee", "reverse_fee_value"))
            days = _to_int(_pick(row, "days", "day_count", "reverse_days"))
            total_fee = _to_float(_pick(row, "total_fee", "reverse_total_fee", "total"))
            market = _pick(row, "market", "market_name")
            if reverse_fee is not None or days is not None or total_fee is not None:
                fee_records.append(
                    {
                        "stock_code": code,
                        "target_date": target_date,
                        "reverse_fee": reverse_fee,
                        "days": days,
                        "total_fee": total_fee,
                        "market": str(market) if market is not None else "",
                        "source": IRBANK_SOURCE,
                        "fetched_at": fetched_at,
                    }
                )

        await self._sqlite_upsert(
            JsfMarginDaily.__table__,
            margin_records,
            index_elements=["stock_code", "target_date"],
            update_cols=[
                "loan_new", "loan_return", "loan_balance", "stock_new", "stock_return", "stock_balance",
                "net_balance", "loan_ratio", "source", "fetched_at", "updated_at",
            ],
        )
        await self._sqlite_upsert(
            JsfReverseFee.__table__,
            fee_records,
            index_elements=["stock_code", "target_date", "market"],
            update_cols=["reverse_fee", "days", "total_fee", "source", "fetched_at", "updated_at"],
        )
        return len(margin_records)

    async def _store_weekly_margin(self, stock_code: str, rows: list[dict[str, Any]], fetched_at: datetime) -> int:
        code = _normalize_stock_code(stock_code)
        records: list[dict[str, Any]] = []
        for row in rows:
            published_date = _to_date(
                _pick(row, "date", "published_date", "week_end", "week", "public_date", "record_date")
            )
            if published_date is None:
                continue
            records.append(
                {
                    "stock_code": code,
                    "published_date": published_date,
                    "margin_buy": _to_int(_pick(row, "margin_buy", "buy_balance", "long", "margin_buy_balance")),
                    "margin_sell": _to_int(_pick(row, "margin_sell", "sell_balance", "short", "margin_sell_balance")),
                    "margin_buy_institutional": _to_int(_pick(row, "margin_buy_institutional", "buy_institutional", "institutional_buy")),
                    "margin_sell_institutional": _to_int(_pick(row, "margin_sell_institutional", "sell_institutional", "institutional_sell")),
                    "margin_buy_general": _to_int(_pick(row, "margin_buy_general", "buy_general", "general_buy")),
                    "margin_sell_general": _to_int(_pick(row, "margin_sell_general", "sell_general", "general_sell")),
                    "margin_buy_adjusted": _to_int(_pick(row, "margin_buy_adjusted", "buy_adjusted", "long_adjusted")),
                    "margin_sell_adjusted": _to_int(_pick(row, "margin_sell_adjusted", "sell_adjusted", "short_adjusted")),
                    "margin_buy_institutional_adjusted": _to_int(_pick(row, "margin_buy_institutional_adjusted", "buy_institutional_adjusted")),
                    "margin_sell_institutional_adjusted": _to_int(_pick(row, "margin_sell_institutional_adjusted", "sell_institutional_adjusted")),
                    "margin_buy_general_adjusted": _to_int(_pick(row, "margin_buy_general_adjusted", "buy_general_adjusted")),
                    "margin_sell_general_adjusted": _to_int(_pick(row, "margin_sell_general_adjusted", "sell_general_adjusted")),
                    "source": IRBANK_SOURCE,
                    "fetched_at": fetched_at,
                }
            )
        await self._sqlite_upsert(
            WeeklyMarginBalance.__table__,
            records,
            index_elements=["stock_code", "published_date"],
            update_cols=[
                "margin_buy", "margin_sell", "margin_buy_institutional", "margin_sell_institutional",
                "margin_buy_general", "margin_sell_general", "margin_buy_adjusted", "margin_sell_adjusted",
                "margin_buy_institutional_adjusted", "margin_sell_institutional_adjusted",
                "margin_buy_general_adjusted", "margin_sell_general_adjusted", "source", "fetched_at", "updated_at",
            ],
        )
        return len(records)

    async def _store_dividends(
        self,
        stock_code: str,
        edinet_code: str,
        rows: list[dict[str, Any]],
        fetched_at: datetime,
    ) -> int:
        code = _normalize_stock_code(stock_code)
        records: list[dict[str, Any]] = []
        for row in rows:
            fiscal_period = _pick(row, "fiscal_period", "period", "fy", "fiscal_year", "year", "term")
            if fiscal_period is None:
                # 日付しかない場合はYYYY-MMで代用
                d = _to_date(_pick(row, "date", "announcement_date"))
                fiscal_period = d.strftime("%Y-%m") if d else None
            if fiscal_period is None:
                continue
            fiscal_period_str = str(fiscal_period).strip()
            fiscal_year_end = _to_date(_pick(row, "fiscal_year_end", "year_end", "period_end", "end_date"))
            records.append(
                {
                    "stock_code": code,
                    "edinet_code": edinet_code,
                    "fiscal_period": fiscal_period_str,
                    "fiscal_year_end": fiscal_year_end,
                    "annual_dividend": _to_float(_pick(row, "annual_dividend", "dividend", "dps", "dividend_per_share")),
                    "adjusted_dividend": _to_float(_pick(row, "adjusted_dividend", "adjusted_dps", "dividend_adjusted")),
                    "payout_ratio": _to_float(_pick(row, "payout_ratio", "dividend_payout_ratio")),
                    "doe": _to_float(_pick(row, "doe")),
                    "consecutive_increase_years": _to_int(_pick(row, "consecutive_increase_years", "continuous_increase_years", "increase_years")),
                    "source_doc_id": (str(_pick(row, "source_doc_id", "doc_id", "document_id")) if _pick(row, "source_doc_id", "doc_id", "document_id") is not None else None),
                    "source": IRBANK_SOURCE,
                    "fetched_at": fetched_at,
                }
            )
        await self._sqlite_upsert(
            DividendHistory.__table__,
            records,
            index_elements=["stock_code", "fiscal_period"],
            update_cols=[
                "edinet_code", "fiscal_year_end", "annual_dividend", "adjusted_dividend", "payout_ratio", "doe",
                "consecutive_increase_years", "source_doc_id", "source", "fetched_at", "updated_at",
            ],
        )
        return len(records)

    async def _upsert_ledger(
        self,
        kind: str,
        stock_code: str,
        edinet_code: Optional[str],
        *,
        status: str,
        error: Optional[str],
        record_count: Optional[int],
    ) -> None:
        now = _utcnow()
        stmt = sqlite_insert(IrbankFetchLedger.__table__).values(
            data_kind=kind,
            stock_code=_normalize_stock_code(stock_code),
            edinet_code=edinet_code,
            last_fetched_at=now,
            last_status=status,
            last_error=error,
            last_record_count=record_count,
            created_at=now,
            updated_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["data_kind", "stock_code"],
            set_={
                "edinet_code": edinet_code,
                "last_fetched_at": now,
                "last_status": status,
                "last_error": error,
                "last_record_count": record_count,
                "updated_at": now,
            },
        )
        await self._session.execute(stmt)

    async def _sqlite_upsert(
        self,
        table: Any,
        records: list[dict[str, Any]],
        *,
        index_elements: list[str],
        update_cols: list[str],
    ) -> None:
        if not records:
            return
        # updated_at を必ず入れる
        now = _utcnow()
        for r in records:
            r.setdefault("updated_at", now)
            r.setdefault("created_at", now)
        stmt = sqlite_insert(table).values(records)
        update = {c: getattr(stmt.excluded, c) for c in update_cols if c in records[0]}
        if update:
            stmt = stmt.on_conflict_do_update(index_elements=index_elements, set_=update)
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=index_elements)
        await self._session.execute(stmt)

    async def _commit_with_retry(self, attempts: int = 3, delay_seconds: float = 0.5) -> None:
        last_err: Optional[Exception] = None
        for i in range(attempts):
            try:
                await self._session.commit()
                return
            except Exception as e:  # noqa: BLE001
                last_err = e
                await self._session.rollback()
                logger.warning("DB commit failed (attempt %s/%s): %s", i + 1, attempts, e)
                await asyncio.sleep(delay_seconds * (i + 1))
        if last_err:
            raise last_err
