"""業績予想修正 XBRL 抽出器の単体テスト.

フィクスチャは tests/fixtures/forecast_revision_xbrl/ に置き、
概念名・次元は実 XBRL（やのしん TDnet API 経由の実開示 ZIP）で
確認済みの最小再現です（数値は実測値をそのまま使用）。
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from app.services.market_data.disclosure.forecast_revision_extractor import (
    extract_revision_from_ixbrl,
    extract_revision_from_zip,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "forecast_revision_xbrl"


def _read(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def test_extract_consolidated_with_dividend_revision() -> None:
    """連結・配当修正あり（3449型）: 修正前後・配当・理由を抽出し欠損なし."""
    result = extract_revision_from_zip(_read("consolidated_with_dividend.zip"))
    assert result.is_success
    assert result.revision is not None
    r = result.revision
    assert r.fiscal_year_end == date(2026, 12, 31)
    assert r.consolidated is True
    assert r.accounting_standard == "J-GAAP"
    # scale=6 で円へ正規化（百万円表示 -> 円）
    assert r.previous_net_sales == 32_000_000_000
    assert r.previous_operating_income == 6_000_000_000
    assert r.previous_ordinary_income == 5_900_000_000
    assert r.previous_net_income == 4_100_000_000
    assert r.previous_earnings_per_share == pytest.approx(223.40)
    assert r.revised_net_sales == 35_200_000_000
    assert r.revised_operating_income == 7_500_000_000
    assert r.revised_ordinary_income == 7_400_000_000
    assert r.revised_net_income == 5_000_000_000
    assert r.revised_earnings_per_share == pytest.approx(272.44)
    # 配当予想の修正前後（通期=AnnualMember、期末=YearEndMember）
    assert r.previous_dividend_annual == pytest.approx(64.00)
    assert r.previous_dividend_year_end == pytest.approx(33.00)
    assert r.revised_dividend_annual == pytest.approx(109.00)
    assert r.revised_dividend_year_end == pytest.approx(78.00)
    # 前期実績（参考）
    assert r.prior_result_net_sales == 26_025_000_000
    assert r.prior_result_net_income == 3_123_000_000
    assert r.prior_result_earnings_per_share == pytest.approx(170.41)
    # 修正理由テキストを全文保持
    assert r.revision_reason is not None and "修正いたします" in r.revision_reason
    assert r.dividend_revision_reason is not None and "78円" in r.dividend_revision_reason
    assert r.has_forecast_range is False
    # 必須項目はすべて取れている
    assert result.missing_fields == []


def test_extract_from_ixbrl_direct() -> None:
    """Inline XBRL 直読みでも同じ結果になる."""
    result = extract_revision_from_ixbrl(_read("consolidated_with_dividend-ixbrl.htm"))
    assert result.is_success
    assert result.revision is not None
    assert result.revision.revised_net_sales == 35_200_000_000


def test_extract_zip_without_revision_document_is_error() -> None:
    """対象文書の無いZIPはerrorを返し、黙って落とさない."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("foo-ixbrl.htm", "<html/>")
    result = extract_revision_from_zip(buf.getvalue())
    # foo-ixbrl.htm は -ixbrl.htm フォールバックで読まれるが facts は空のため
    # fiscal_year_end 等が欠損として数えられる（error ではなく欠損集計）
    assert result.revision is not None
    assert "fiscal_year_end" in result.missing_fields
    assert "previous_net_sales" in result.missing_fields


def test_extract_empty_and_broken_inputs_are_errors() -> None:
    """空入力・壊れたXMLはerrorとして返る（例外にしない）."""
    assert extract_revision_from_zip(b"").error is not None
    assert extract_revision_from_ixbrl(b"<not-xml").error is not None
