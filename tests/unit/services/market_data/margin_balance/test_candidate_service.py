"""MarginCandidateService（信用買い残の減少候補抽出）の単体テスト.

判定ロジックは読み取り専用のため、残高リポジトリを差し替え、
株価・決算・予想修正・分割の各参照をメソッド単位で差し替えて
判定マトリクスと欠損の明示を検証します。
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

import pytest

from app.models.market_data.margin_balance import (
    BALANCE_TYPE_MARGIN_TOTAL,
    MarginBalance,
)
from app.services.market_data.margin_balance.candidate_service import (
    MarginCandidateService,
)

TODAY = date(2026, 12, 15)
#: 6営業日分（base_date = 5営業日前 = 2026-12-08）
DATES = [
    date(2026, 12, 8),
    date(2026, 12, 9),
    date(2026, 12, 10),
    date(2026, 12, 11),
    date(2026, 12, 14),
    date(2026, 12, 15),
]
AS_OF = datetime(2026, 12, 16, 20, 0)


def _row(target_date: date, sec_code: str, buy_shares: int) -> MarginBalance:
    return MarginBalance(
        target_date=target_date,
        sec_code=sec_code,
        isin_code="JP3257200000",
        balance_type=BALANCE_TYPE_MARGIN_TOTAL,
        margin_buy_shares=buy_shares,
        margin_buy_value=buy_shares * 100,
        margin_sell_shares=0,
        margin_sell_value=0,
        published_at=datetime(2026, 12, 16, 16, 0),
        fetched_at=datetime(2026, 12, 16, 17, 0),
        source="jpx",
        revision=1,
        is_latest=True,
        extract_version="1",
    )


class FakeMarginRepo:
    """対象日→(銘柄→買い残株数) を持つ読み取り専用リポジトリ."""

    def __init__(
        self,
        balances: Dict[date, Dict[str, int]],
        extra_dates: Sequence[date] = (),
    ) -> None:
        self.balances = balances
        self.dates = sorted(set(balances) | set(extra_dates), reverse=True)

    async def distinct_target_dates(self, limit: Optional[int] = None) -> List[date]:
        return self.dates[:limit] if limit else list(self.dates)

    async def list_on_date_asof(
        self,
        target_date: date,
        *,
        as_of: datetime,
        balance_type: str,
    ) -> List[MarginBalance]:
        # 本物のリポジトリ同様、as-of 時点で未公表の行は返さない。
        # 各対象日は当日 16:00 公表とみなす（テストの _row も 16:00 公表）。
        published_at = datetime(target_date.year, target_date.month, target_date.day, 16, 0)
        if published_at > as_of:
            return []
        return [
            _row(target_date, code, shares)
            for code, shares in self.balances.get(target_date, {}).items()
        ]


def _default_balances(sec_code: str = "13010", current: int = 800, base: int = 1000) -> Dict[date, Dict[str, int]]:
    balances = {d: {sec_code: base} for d in DATES[:-1]}
    balances[TODAY] = {sec_code: current}
    return balances


def _make_service(
    balances: Optional[Dict[date, Dict[str, int]]] = None,
    *,
    price_pct: Optional[float] = 0.01,
    op_income: Optional[int] = 100,
    forecast_op: Optional[int] = 50,
    revision_down: Optional[bool] = False,
    split: Optional[bool] = False,
) -> MarginCandidateService:
    service = MarginCandidateService.__new__(MarginCandidateService)
    service.session = None  # type: ignore[assignment]
    service.margin_repo = FakeMarginRepo(  # type: ignore[assignment]
        _default_balances() if balances is None else balances
    )

    async def _price_check(code4, target_date, base_date):
        if price_pct is None:
            return None, None, None
        close = Decimal("100")
        base_close = Decimal("100")
        return close, base_close, price_pct

    async def _earnings_check(code4, as_of):
        return op_income, forecast_op, revision_down

    async def _split_check(code4, base_date, target_date):
        return split

    service._price_check = _price_check  # type: ignore[method-assign]
    service._earnings_check = _earnings_check  # type: ignore[method-assign]
    service._split_check = _split_check  # type: ignore[method-assign]
    return service


@pytest.mark.asyncio
class TestCandidateMatrix:
    """判定マトリクス（-20%以上減・株価+3%未満・黒字・下方修正なし・分割除外）."""

    async def test_all_conditions_met_is_candidate(self) -> None:
        service = _make_service()
        report = await service.extract(as_of=AS_OF)
        assert report.target_date == TODAY
        assert [c.sec_code for c in report.candidates] == ["13010"]
        check = report.candidates[0]
        assert check.base_date == date(2026, 12, 8)
        assert check.buy_balance_change_pct == pytest.approx(-0.2)
        assert check.missing == []

    async def test_insufficient_drop_is_excluded(self) -> None:
        service = _make_service(_default_balances(current=900))
        report = await service.extract(as_of=AS_OF)
        assert report.candidates == []
        assert report.checks[0].excluded_reason == "buy_balance_drop_insufficient"

    async def test_price_rise_is_excluded(self) -> None:
        service = _make_service(price_pct=0.03)
        report = await service.extract(as_of=AS_OF)
        assert report.candidates == []
        assert report.checks[0].excluded_reason == "price_rise"

    async def test_operating_loss_is_excluded(self) -> None:
        service = _make_service(op_income=0)
        report = await service.extract(as_of=AS_OF)
        assert report.candidates == []
        assert report.checks[0].excluded_reason == "operating_loss"

    async def test_forecast_revision_down_is_excluded(self) -> None:
        service = _make_service(revision_down=True)
        report = await service.extract(as_of=AS_OF)
        assert report.candidates == []
        assert report.checks[0].excluded_reason == "forecast_revision_down"

    async def test_stock_split_is_excluded(self) -> None:
        service = _make_service(split=True)
        report = await service.extract(as_of=AS_OF)
        assert report.candidates == []
        assert report.checks[0].excluded_reason == "stock_split"


@pytest.mark.asyncio
class TestMissingDataIsExplicit:
    """判定できない項目は欠損として明示し、勝手に除外・合格させない."""

    async def test_missing_price_is_reported(self) -> None:
        service = _make_service(price_pct=None)
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert "stock_price" in check.missing
        assert check.is_candidate is False
        assert report.incomplete == [check]

    async def test_missing_earnings_is_reported(self) -> None:
        service = _make_service(op_income=None, forecast_op=None)
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert set(check.missing) >= {
            "operating_income",
            "forecast_operating_income",
        }
        assert check.is_candidate is False

    async def test_no_revision_record_is_not_missing(self) -> None:
        """修正レコードが無い場合は欠損ではなく「下方修正なし」と扱う."""
        service = _make_service(revision_down=False)
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert "forecast_revision" not in check.missing
        assert check.forecast_revision_down is False

    async def test_missing_base_balance_when_history_short(self) -> None:
        balances = {TODAY: {"13010": 800}}  # 5営業日分の履歴が無い
        service = _make_service(balances)
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert check.base_date is None
        assert "base_margin_balance" in check.missing
        assert check.is_candidate is False

    async def test_lookback_gap_is_explicit_when_accumulation_has_hole(self) -> None:
        """蓄積に欠損日があると基準日が5営業日前からずれるため missing に明示する."""
        # 株価日足は 1営業日抜けの無い営業日を返す想定（12/10 を含む）。
        # 一方で信用残高には 12/10 が無いため、6番目の公表日は 5営業日前より古くなる。
        balances = {
            date(2026, 12, 7): {"13010": 1000},
            date(2026, 12, 8): {"13010": 1000},
            date(2026, 12, 9): {"13010": 1000},
            date(2026, 12, 11): {"13010": 1000},
            date(2026, 12, 14): {"13010": 1000},
            date(2026, 12, 15): {"13010": 800},
        }
        service = _make_service(balances)

        trading_days = [
            date(2026, 12, 15),
            date(2026, 12, 14),
            date(2026, 12, 11),
            date(2026, 12, 10),
            date(2026, 12, 9),
            date(2026, 12, 8),
            date(2026, 12, 7),
        ]

        async def _trading_days_before(target_date, business_days):
            return [d for d in trading_days if d < target_date]

        service._trading_days_before = _trading_days_before  # type: ignore[method-assign]
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert check.base_date is None
        assert any(m.startswith("base_margin_balance:lookback_gap") for m in check.missing)
        assert check.is_candidate is False
        # ずれた比較（変化率）は行わない
        assert check.buy_balance_change_pct is None

    async def test_no_gap_when_base_date_matches_trading_days(self) -> None:
        """欠損が無く基準日が株価営業日と一致すれば通常どおり比較する."""
        service = _make_service()
        trading_days = [
            date(2026, 12, 15),
            date(2026, 12, 14),
            date(2026, 12, 11),
            date(2026, 12, 10),
            date(2026, 12, 9),
            date(2026, 12, 8),
        ]

        async def _trading_days_before(target_date, business_days):
            return [d for d in trading_days if d < target_date]

        service._trading_days_before = _trading_days_before  # type: ignore[method-assign]
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert check.base_date == date(2026, 12, 8)
        assert check.missing == []
        assert check.is_candidate is True

    async def test_no_gap_check_when_stock_dates_unavailable(self) -> None:
        """株価日足が無い場合は検算できず、従来どおり比較する（限界はコメントに明記）."""
        service = _make_service()

        async def _trading_days_before(target_date, business_days):
            return []

        service._trading_days_before = _trading_days_before  # type: ignore[method-assign]
        report = await service.extract(as_of=AS_OF)
        check = report.checks[0]
        assert check.base_date == date(2026, 12, 8)
        assert check.missing == []

    async def test_no_data_raises(self) -> None:
        service = _make_service({})
        with pytest.raises(ValueError):
            await service.extract(as_of=AS_OF)

    async def test_explicit_target_unpublished_at_as_of_raises(self) -> None:
        """明示指定日が as-of 時点で未公表なら 0件レポートではなく ValueError."""
        # 対象日 12/15 の残高は 12/15 16:00 公表。その前の as_of（同日 15:00）で引く。
        service = _make_service()
        before_publish = datetime(2026, 12, 15, 15, 0)
        with pytest.raises(ValueError, match="published as of"):
            await service.extract(target_date=TODAY, as_of=before_publish)

    async def test_explicit_target_published_at_as_of_is_used(self) -> None:
        """明示指定日が as-of 時点で公表済みなら通常どおり判定する."""
        service = _make_service()
        report = await service.extract(target_date=TODAY, as_of=AS_OF)
        assert report.target_date == TODAY
        assert [c.sec_code for c in report.candidates] == ["13010"]

    async def test_unspecified_target_falls_back_to_published_latest(self) -> None:
        """未指定時は as-of で未公表の最新日を選ばず、公表済みの最新日へ遡る."""
        # 最新日 12/16 は as-of（12/16 15:00、公表前）では未公表。
        balances = _default_balances()
        balances[date(2026, 12, 16)] = {"13010": 800}
        service = _make_service(balances)
        before_publish = datetime(2026, 12, 16, 15, 0)
        report = await service.extract(as_of=before_publish)
        assert report.target_date == TODAY


@pytest.mark.asyncio
class TestFilters:
    """銘柄の絞り込み."""

    async def test_sec_codes_filter(self) -> None:
        balances = _default_balances()
        for d in balances:
            balances[d]["72030"] = balances[d].get("72030", 1000)
        service = _make_service(balances)
        report = await service.extract(as_of=AS_OF, sec_codes=["72030"])
        assert [c.sec_code for c in report.checks] == ["72030"]

    async def test_report_to_dict(self) -> None:
        service = _make_service()
        report = await service.extract(as_of=AS_OF)
        data = report.to_dict()
        assert data["target_date"] == "2026-12-15"
        assert data["candidate_count"] == 1
        assert data["candidates"][0]["sec_code"] == "13010"
