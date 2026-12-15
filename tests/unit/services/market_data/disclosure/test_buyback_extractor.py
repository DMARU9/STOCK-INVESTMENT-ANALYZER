"""自己株式開示 PDF 抽出器の単体テスト.

フィクスチャは tests/fixtures/buyback_pdf/ に置き、実 PDF を
pdftotext -layout でテキスト化したものです（数値・ラベルは実測値）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.market_data.disclosure.buyback_extractor import extract_buyback_from_text

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "buyback_pdf"


def _read(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def test_extract_decision_park24() -> None:
    """取得枠決定（4666型）: 枠株数・金額・期間・割合を抽出し欠損なし."""
    result = extract_buyback_from_text(
        _read("buyback_decision_4666.txt"),
        title="自己株式取得に係る事項の決定に関するお知らせ",
        category="buyback_decision",
    )
    assert result.is_success
    assert result.buyback is not None
    b = result.buyback
    assert b.kind == "decision"
    assert b.authorized_shares == 7_000_000
    assert b.authorized_amount_yen == 10_000_000_000
    assert b.authorized_period_start == date(2026, 12, 16)
    assert b.authorized_period_end == date(2027, 3, 31)
    assert b.authorized_ratio_pct == pytest.approx(4.1)
    assert b.acquisition_method is not None and "取引一任" in b.acquisition_method
    assert result.missing_fields == []


def test_extract_status_jig() -> None:
    """取得状況（5244型）: 当該期間＋累計を抽出し欠損なし."""
    result = extract_buyback_from_text(
        _read("buyback_status_5244.txt"),
        title="自己株式の取得状況に関するお知らせ",
        category="buyback_status",
    )
    assert result.is_success
    assert result.buyback is not None
    b = result.buyback
    assert b.kind == "status"
    assert b.period_shares == 280_000
    assert b.period_amount_yen == 49_746_900
    assert b.period_start == date(2026, 11, 1)
    assert b.period_end == date(2026, 11, 30)
    assert b.cumulative_shares == 964_900
    assert b.cumulative_amount_yen == 171_580_800
    assert b.cumulative_asof == date(2026, 11, 30)
    # ご参考節の枠再掲（決議内容）から枠を取得し、進捗率が算出できること
    assert b.authorized_shares == 1_200_000
    assert b.authorized_amount_yen == 280_000_000
    assert b.authorized_period_start == date(2026, 8, 26)
    assert b.authorized_period_end == date(2026, 12, 24)
    assert b.authorized_ratio_pct == pytest.approx(2.88)
    assert b.progress_ratio == pytest.approx(964_900 / 1_200_000)
    assert result.missing_fields == []


def test_extract_completion_resona() -> None:
    """取得状況＋終了（8308型）: 終了フラグと累計を抽出し欠損なし."""
    result = extract_buyback_from_text(
        _read("buyback_status_end_8308.txt"),
        title="自己株式の取得状況および取得終了に関するお知らせ",
        category="buyback_status",
    )
    assert result.is_success
    assert result.buyback is not None
    b = result.buyback
    assert b.kind == "completion"
    assert b.is_completed is True
    assert b.period_shares == 3_225_000
    assert b.period_amount_yen == 6_494_517_150
    assert b.period_start == date(2026, 12, 1)
    assert b.period_end == date(2026, 12, 14)
    assert b.cumulative_shares == 22_118_500
    assert b.cumulative_amount_yen == 49_999_797_300
    assert b.cumulative_asof == date(2026, 12, 14)
    # ご参考節の枠再掲（取得する株式の総数／億円表示）を取得すること
    assert b.authorized_shares == 30_000_000
    assert b.authorized_amount_yen == 50_000_000_000
    assert b.authorized_period_start == date(2026, 8, 3)
    assert b.authorized_period_end == date(2027, 1, 31)
    assert b.progress_ratio == pytest.approx(22_118_500 / 30_000_000)
    assert result.missing_fields == []


def test_extract_cancellation_shimano() -> None:
    """消却（7309型）: 消却数・消却後総数・予定日を抽出し欠損なし."""
    result = extract_buyback_from_text(
        _read("buyback_cancellation_7309.txt"),
        title="自己株式の消却に関するお知らせ",
        category="other",
    )
    assert result.is_success
    assert result.buyback is not None
    b = result.buyback
    assert b.kind == "cancellation"
    assert b.cancellation_shares == 2_819_000
    assert b.issued_shares_after == 83_711_000
    assert b.cancellation_date == date(2026, 12, 22)
    assert result.missing_fields == []


def test_extract_empty_text_is_error() -> None:
    """空テキストはerrorとして返る（例外にしない）."""
    result = extract_buyback_from_text("", title="自己株式の取得状況に関するお知らせ", category="buyback_status")
    assert not result.is_success
    assert result.buyback is None
    assert result.error is not None


def test_missing_fields_counted_for_incomplete_status() -> None:
    """必須項目が取れない場合は欠損として数える（黙って落とさない）."""
    text = "自己株式の取得状況に関するお知らせ\n(2)取得した株式の総数 100 株\n"
    result = extract_buyback_from_text(text, title="自己株式の取得状況に関するお知らせ", category="buyback_status")
    assert result.is_success
    assert result.buyback is not None
    # 当該期間の金額・期間と累計が取れないため欠損に含まれる
    assert "period_amount_yen" in result.missing_fields
    assert "cumulative_shares" in result.missing_fields
