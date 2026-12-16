"""信用買い残の減少候補を抽出する読み取り専用サービス.

判定ルール（候補抽出のみ。売買指示はしません）:

1. 信用買い残（合計株数）が直近5営業日で -20% 以上減少
2. 株価の変化が +3% 未満（横ばい〜下落）
3. 本業黒字（FY 固定ではなく、直近の決算短信スナップショットの営業利益が 0 超）
   ・下方修正なし（時点 as-of で最新の営業利益の予想修正が無い、または
   修正後 >= 修正前。「修正レコードが無い」は欠損ではなく下方修正なしと扱う）
4. 株式分割による見かけの減少を除外（分割発効日が判定期間内なら除外。
   分割データが無い場合も欠損にはせず、分割なしとして扱う）

既存データ（株価・決算短信・予想修正）で判定できない部分は
``missing`` に欠損理由を明示し、除外せず残します（判断を勝手に埋めない）。
5営業日比較の基準日が欠損で取れない場合も ``base_margin_balance`` として
明示します（静かに比較をずらしません）。
すべて SELECT のみで、DB を書き換えません。

時刻はすべて JST の naive datetime として扱います（既存テーブルの流儀）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.margin_balance import BALANCE_TYPE_MARGIN_TOTAL
from app.repositories.market_data.margin_balance import MarginBalanceRepository
from app.utils.logger import get_logger

logger = get_logger(__name__)

#: 判定に必要な営業日数（5営業日前と比較する）
LOOKBACK_BUSINESS_DAYS = 5
#: 信用買い残の減少率しきい値（-20% 以上減）
BUY_BALANCE_DROP_THRESHOLD = -0.20
#: 株価の上昇率しきい値（+3% 未満のみ候補）
PRICE_RISE_THRESHOLD = 0.03


@dataclass
class CandidateCheck:
    """1銘柄分の判定結果."""

    sec_code: str
    isin_code: Optional[str]
    target_date: date
    base_date: Optional[date]
    buy_balance_shares: int
    base_buy_balance_shares: Optional[int]
    buy_balance_change_pct: Optional[float]
    price_close: Optional[Decimal]
    base_price_close: Optional[Decimal]
    price_change_pct: Optional[float]
    operating_income: Optional[int]
    forecast_operating_income: Optional[int]
    forecast_revision_down: Optional[bool]
    split_in_period: Optional[bool]
    is_candidate: bool
    # 判定できなかった項目（空でなければ is_candidate は False で残す）
    missing: List[str] = field(default_factory=list)
    # 除外理由（分割など）
    excluded_reason: Optional[str] = None


@dataclass
class CandidateReport:
    """候補抽出の全体結果."""

    as_of: datetime
    target_date: date
    checks: List[CandidateCheck]

    @property
    def candidates(self) -> List[CandidateCheck]:
        """条件をすべて満たした候補."""
        return [c for c in self.checks if c.is_candidate]

    @property
    def incomplete(self) -> List[CandidateCheck]:
        """判定に必要なデータが欠けている銘柄."""
        return [c for c in self.checks if c.missing and not c.is_candidate]

    def to_dict(self) -> dict:
        """レポート用の辞書に変換します."""

        def _entry(c: CandidateCheck) -> dict:
            return {
                "sec_code": c.sec_code,
                "isin_code": c.isin_code,
                "target_date": c.target_date.isoformat(),
                "base_date": c.base_date.isoformat() if c.base_date else None,
                "buy_balance_shares": c.buy_balance_shares,
                "base_buy_balance_shares": c.base_buy_balance_shares,
                "buy_balance_change_pct": c.buy_balance_change_pct,
                "price_change_pct": c.price_change_pct,
                "missing": c.missing,
                "excluded_reason": c.excluded_reason,
            }

        return {
            "as_of": self.as_of.isoformat(),
            "target_date": self.target_date.isoformat(),
            "candidate_count": len(self.candidates),
            "incomplete_count": len(self.incomplete),
            "candidates": [_entry(c) for c in self.candidates],
            "incomplete": [_entry(c) for c in self.incomplete],
        }


def _now_jst_naive() -> datetime:
    """現在時刻（JST・naive）を返します（既存コードの流儀に合わせる）."""
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Tokyo")).replace(tzinfo=None)


def _to_4digit(sec_code: str) -> str:
    """JPX 5桁コード（13010）を既存テーブルの4桁コード（1301）に変換します.

    既存の株価・開示テーブルは4桁コード（新形式は英字入りの4桁: 137A）で
    持つため、5桁の末尾1桁を落とします（13010→1301、137A0→137A）。
    """
    code = sec_code.strip()
    if len(code) == 5:
        return code[:4]
    return code


def _pct_change(new: Optional[float], old: Optional[float]) -> Optional[float]:
    if new is None or old is None or old == 0:
        return None
    return (new - old) / old


class MarginCandidateService:
    """信用買い残の減少候補を抽出する読み取り専用サービス."""

    def __init__(
        self,
        session: AsyncSession,
        margin_repo: Optional[MarginBalanceRepository] = None,
    ) -> None:
        """初期化.

        Args:
            session: DB セッション（読み取りのみ）
            margin_repo: 信用残高リポジトリ（未指定時は生成）
        """
        self.session = session
        self.margin_repo = margin_repo or MarginBalanceRepository(session)

    async def extract(
        self,
        target_date: Optional[date] = None,
        as_of: Optional[datetime] = None,
        sec_codes: Optional[Sequence[str]] = None,
    ) -> CandidateReport:
        """候補を抽出します（読み取り専用）.

        Args:
            target_date: 判定基準日（未指定時は as-of 時点で公表済みの最新日）
            as_of: 時点整合の基準日時（JST・naive。未指定時は現在時刻JST。
                published_at <= as_of のみ使う）
            sec_codes: 対象銘柄の絞り込み（未指定時は全銘柄）

        Returns:
            CandidateReport: 判定結果一覧

        Raises:
            ValueError: 蓄積データが無い、または as_of 時点で未公表の
                target_date が指定された場合
        """
        as_of_dt = as_of or _now_jst_naive()
        if target_date is None:
            dates = await self.margin_repo.distinct_target_dates(limit=1)
            if not dates:
                raise ValueError("no margin balance data stored")
            target_date = dates[0]
            # as-of で未公表の日付は選ばない（公表済みの最新日に遡る）
            published = await self.margin_repo.list_on_date_asof(
                target_date, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
            )
            if not published:
                asof_dates = [
                    d
                    for d in await self.margin_repo.distinct_target_dates()
                    if await self.margin_repo.list_on_date_asof(
                        d, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
                    )
                ]
                if not asof_dates:
                    raise ValueError(f"no margin balance data published as of {as_of_dt}")
                target_date = max(asof_dates)
        else:
            # 明示指定日は遡らない。as-of 時点で未公表なら 0件レポートにせず異常とする
            # （未公表の日を黙って別の日に置き換えたり、空の結果を正常扱いしない）。
            published = await self.margin_repo.list_on_date_asof(
                target_date, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
            )
            if not published:
                raise ValueError(
                    f"no margin balance data for {target_date} published as of {as_of_dt}"
                )

        # 5営業日前の基準日: as-of 時点で公表済みの、対象日以前で数えて6番目に古い日付。
        # 未公表の日付を数えると比較がずれるため、蓄積日付からではなく
        # as-of で実際に残高が取れる日付から選ぶ。
        published_dates = []
        for d in await self.margin_repo.distinct_target_dates():
            if d > target_date:
                continue
            if await self.margin_repo.list_on_date_asof(
                d, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
            ):
                published_dates.append(d)
        base_date: Optional[date] = (
            published_dates[LOOKBACK_BUSINESS_DAYS]
            if len(published_dates) > LOOKBACK_BUSINESS_DAYS
            else None
        )
        # 蓄積に欠損日があると「6番目に古い公表日」は暦上の5営業日前からずれる。
        # ずれたまま比較すると変化率の意味が変わるため、基準日が期待どおりかを
        # 既存の株価日付（Stocks1d の営業日）で検算し、ずれていれば基準日を
        # 採らずに missing として明示する。
        # 限界: 株価日足が無い銘柄・期間では検算できず、その場合は営業日を
        # 信用残高の公表日だけから推定する（祝日等でずれる可能性は残る）。
        lookback_gap: Optional[int] = None
        if base_date is not None:
            trading_days = await self._trading_days_before(target_date, LOOKBACK_BUSINESS_DAYS)
            expected_date = (
                trading_days[LOOKBACK_BUSINESS_DAYS - 1]
                if len(trading_days) >= LOOKBACK_BUSINESS_DAYS
                else None
            )
            if expected_date is not None and base_date != expected_date:
                # 基準日が実際に何営業日前か（株価日付に無い日はその前後の営業日で数える）
                actual = sum(1 for d in trading_days if d > base_date) + 1
                lookback_gap = actual
                logger.warning(
                    "margin candidate: base_date %s is %d business days before %s "
                    "(expected %d); marking missing",
                    base_date,
                    actual,
                    target_date,
                    LOOKBACK_BUSINESS_DAYS,
                )
                base_date = None

        current_rows = await self.margin_repo.list_on_date_asof(
            target_date, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
        )
        base_rows: Dict[str, int] = {}
        if base_date is not None:
            for row in await self.margin_repo.list_on_date_asof(
                base_date, as_of=as_of_dt, balance_type=BALANCE_TYPE_MARGIN_TOTAL
            ):
                base_rows[row.sec_code] = row.margin_buy_shares

        wanted = set(sec_codes) if sec_codes else None
        checks: List[CandidateCheck] = []
        for row in current_rows:
            if wanted is not None and row.sec_code not in wanted:
                continue
            checks.append(
                await self._check_issue(
                    row.sec_code,
                    row.isin_code,
                    target_date,
                    base_date,
                    row.margin_buy_shares,
                    base_rows.get(row.sec_code),
                    as_of_dt,
                    lookback_gap=lookback_gap,
                )
            )
        return CandidateReport(as_of=as_of_dt, target_date=target_date, checks=checks)

    async def _trading_days_before(
        self, target_date: date, business_days: int
    ) -> List[date]:
        """株価日足に存在する対象日より前の営業日を新しい順に返します.

        株価日足（``Stocks1d``）に存在する日付を営業日とみなします。祝日・
        休場日は行が無いため自然に除かれます。株価データが無い場合は空リストを
        返し、呼び出し側は判定を保留します。

        Args:
            target_date: 対象日（この日より前を数える）
            business_days: 必要な営業日数の目安（取得範囲の決定に使う）

        Returns:
            List[date]: 対象日より前の営業日（新しい順）
        """
        from app.models.market_data.stock_price.stock_data import Stocks1d

        # 祝日込みで余裕を取る: 営業日 n 日の遡りは概ね暦日 n*2 に収まる
        since = target_date - timedelta(days=business_days * 2 + 10)
        try:
            result = await self.session.execute(
                select(func.distinct(func.date(Stocks1d.timestamp)))
                .where(
                    Stocks1d.timestamp >= datetime.combine(since, datetime.min.time()),
                    Stocks1d.timestamp < datetime.combine(target_date, datetime.min.time()),
                )
                .order_by(func.date(Stocks1d.timestamp).desc())
            )
        except Exception as exc:  # noqa: BLE001 - 検算不能でも抽出は続行する
            logger.warning(
                "margin candidate: trading-day lookup failed: %s", exc
            )
            return []
        days: List[date] = []
        for (raw,) in result.all():
            if isinstance(raw, date):
                days.append(raw)
            elif raw is not None:
                days.append(date.fromisoformat(str(raw)))
        return days

    async def _check_issue(
        self,
        sec_code: str,
        isin_code: Optional[str],
        target_date: date,
        base_date: Optional[date],
        buy_shares: int,
        base_buy_shares: Optional[int],
        as_of: datetime,
        lookback_gap: Optional[int] = None,
    ) -> CandidateCheck:
        """1銘柄分の判定を行います（DB は読むだけ）.

        ``lookback_gap`` は蓄積欠損により基準日が期待する営業日数からずれた場合の
        実際の営業日数です。ずれた比較は行わず ``missing`` に明示します。
        """
        missing: List[str] = []
        code4 = _to_4digit(sec_code)

        change_pct: Optional[float] = None
        if lookback_gap is not None:
            missing.append(
                f"base_margin_balance:lookback_gap(expected={LOOKBACK_BUSINESS_DAYS},"
                f"actual={lookback_gap})"
            )
        elif base_buy_shares is None:
            missing.append("base_margin_balance")
        else:
            change_pct = _pct_change(float(buy_shares), float(base_buy_shares))

        price_close, base_price_close, price_pct = await self._price_check(
            code4, target_date, base_date
        )
        if price_pct is None:
            missing.append("stock_price")

        op_income, forecast_op, revision_down = await self._earnings_check(
            code4, as_of
        )
        if op_income is None:
            missing.append("operating_income")
        if forecast_op is None:
            missing.append("forecast_operating_income")
        # revision_down の None は「修正レコードが無い」＝下方修正なしと扱う
        # （株式分割の扱いと統一）。欠損にはしない。

        split = await self._split_check(code4, base_date, target_date)
        # split の None は「分割データが無い」＝分割なしとして扱う（欠損にしない）。

        excluded_reason: Optional[str] = None
        if split:
            excluded_reason = "stock_split"
        elif change_pct is None or change_pct > BUY_BALANCE_DROP_THRESHOLD:
            excluded_reason = "buy_balance_drop_insufficient"
        elif price_pct is None or price_pct >= PRICE_RISE_THRESHOLD:
            excluded_reason = "price_rise"
        elif op_income is not None and op_income <= 0:
            excluded_reason = "operating_loss"
        elif revision_down:
            excluded_reason = "forecast_revision_down"

        is_candidate = (
            excluded_reason is None
            and not missing
            and change_pct is not None
            and change_pct <= BUY_BALANCE_DROP_THRESHOLD
            and price_pct is not None
            and price_pct < PRICE_RISE_THRESHOLD
        )

        return CandidateCheck(
            sec_code=sec_code,
            isin_code=isin_code,
            target_date=target_date,
            base_date=base_date,
            buy_balance_shares=buy_shares,
            base_buy_balance_shares=base_buy_shares,
            buy_balance_change_pct=change_pct,
            price_close=price_close,
            base_price_close=base_price_close,
            price_change_pct=price_pct,
            operating_income=op_income,
            forecast_operating_income=forecast_op,
            forecast_revision_down=revision_down,
            split_in_period=split,
            is_candidate=is_candidate,
            missing=missing,
            excluded_reason=excluded_reason,
        )

    async def _price_check(
        self, code4: str, target_date: date, base_date: Optional[date]
    ) -> tuple[Optional[Decimal], Optional[Decimal], Optional[float]]:
        """株価（終値）の変化率を返します（データが無ければ None）."""
        if base_date is None:
            return None, None, None
        try:
            current = await self._daily_close(code4, target_date)
            base = await self._daily_close(code4, base_date)
        except Exception as exc:  # noqa: BLE001 - 欠損は明示して続行
            logger.warning("margin candidate: price lookup failed for %s: %s", code4, exc)
            return None, None, None
        cur_close = _close_of(current)
        base_close = _close_of(base)
        pct = _pct_change(
            float(cur_close) if cur_close is not None else None,
            float(base_close) if base_close is not None else None,
        )
        return cur_close, base_close, pct

    async def _daily_close(self, code4: str, target_date: date) -> Optional[object]:
        """日足テーブルから対象日の終値行を取得します.

        ``Stocks1d`` は日足も ``timestamp`` 列で持つため、日付範囲で引きます
        （タイムゾーンの有無に左右されない）。
        """
        from app.models.market_data.stock_price.stock_data import Stocks1d

        next_day = target_date + timedelta(days=1)
        result = await self.session.execute(
            select(Stocks1d)
            .where(
                Stocks1d.symbol == code4,
                Stocks1d.timestamp >= datetime.combine(target_date, datetime.min.time()),
                Stocks1d.timestamp < datetime.combine(next_day, datetime.min.time()),
            )
            .order_by(Stocks1d.timestamp.asc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _earnings_check(
        self, code4: str, as_of: datetime
    ) -> tuple[Optional[int], Optional[int], Optional[bool]]:
        """本業黒字と下方修正の有無を判定します（データが無ければ None）.

        営業利益は FY 固定ではなく、as-of 時点で知り得る最新の決算短信
        スナップショット（四半期を問わず disclosed_at が最大のもの）から取ります。
        下方修正は as-of 時点で最新の営業利益の予想修正で判定し、
        修正レコードが無い場合は False（下方修正なし）を返します。
        """
        from app.models.market_data.disclosure.earnings_summary_snapshot import (
            EarningsSummarySnapshot,
        )
        from app.repositories.market_data.disclosure.forecast_revision_repository import (
            ForecastRevisionRepository,
        )

        op_income: Optional[int] = None
        forecast_op: Optional[int] = None
        try:
            # 連結優先。直近短信（四半期不問）の disclosed_at 最大を取る。
            stmt = (
                select(EarningsSummarySnapshot)
                .where(
                    EarningsSummarySnapshot.sec_code == code4,
                    EarningsSummarySnapshot.disclosed_at <= as_of,
                )
                .order_by(
                    EarningsSummarySnapshot.consolidated.desc(),
                    EarningsSummarySnapshot.disclosed_at.desc(),
                )
                .limit(1)
            )
            result = await self.session.execute(stmt)
            snapshot = result.scalar_one_or_none()
            if snapshot is not None:
                op_income = snapshot.operating_income
                forecast_op = snapshot.forecast_operating_income
        except Exception as exc:  # noqa: BLE001 - 欠損は明示して続行
            logger.warning("margin candidate: earnings lookup failed for %s: %s", code4, exc)

        # 修正レコードが無い場合は欠損ではなく「下方修正なし」（分割の扱いと統一）
        revision_down: Optional[bool] = False
        try:
            revision_repo = ForecastRevisionRepository(self.session)
            revision = await revision_repo.get_asof(
                code4, consolidated=True, as_of=as_of
            )
            if revision is None:
                revision = await revision_repo.get_asof(
                    code4, consolidated=False, as_of=as_of
                )
            if revision is not None:
                prev = revision.previous_operating_income
                revised = revision.revised_operating_income
                if prev is not None and revised is not None:
                    revision_down = revised < prev
                if revised is not None and forecast_op is None:
                    forecast_op = revised
        except Exception as exc:  # noqa: BLE001 - 欠損は明示して続行
            logger.warning(
                "margin candidate: forecast revision lookup failed for %s: %s",
                code4,
                exc,
            )
        return op_income, forecast_op, revision_down

    async def _split_check(
        self, code4: str, base_date: Optional[date], target_date: date
    ) -> Optional[bool]:
        """判定期間内に株式分割があるかを返します（データが無ければ None）."""
        from sqlalchemy import select

        from app.models.market_data.edinet.stock_split import StockSplit

        if base_date is None:
            return None
        try:
            result = await self.session.execute(
                select(StockSplit).where(
                    StockSplit.code == code4,
                    StockSplit.effective_date >= base_date,
                    StockSplit.effective_date <= target_date,
                )
            )
            return result.first() is not None
        except Exception as exc:  # noqa: BLE001 - 欠損は明示して続行
            logger.warning("margin candidate: split lookup failed for %s: %s", code4, exc)
            return None


def _close_of(row: object) -> Optional[Decimal]:
    """株価行から終値を取り出します（行・終値が無ければ None）."""
    if row is None:
        return None
    close = getattr(row, "close", None)
    if isinstance(close, Decimal):
        return close
    if isinstance(close, (int, float)):
        return Decimal(str(close))
    return None


__all__ = [
    "BUY_BALANCE_DROP_THRESHOLD",
    "CandidateCheck",
    "CandidateReport",
    "LOOKBACK_BUSINESS_DAYS",
    "MarginCandidateService",
    "PRICE_RISE_THRESHOLD",
]
