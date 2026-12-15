"""決算短信サマリー抽出器の単体テスト.

フィクスチャは tests/fixtures/earnings_summary_xbrl/ に置き、
概念名・次元は実 XBRL（JPX 恒久アーカイブ）で確認済みの最小再現です。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.market_data.disclosure.earnings_summary_extractor import (
    extract_summary_from_ixbrl,
    extract_summary_from_zip,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "earnings_summary_xbrl"


def _read(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def test_extract_consolidated_2q_jgaap_counts_missing() -> None:
    """連結2Q J-GAAP: 実績・財政は抽出、現金・予想は欠損として数える."""
    result = extract_summary_from_zip(_read("consolidated_2q_jgaap.zip"))
    assert result.is_success
    assert result.summary is not None
    s = result.summary
    assert s.quarter == "2Q"
    assert s.consolidated is True
    assert s.accounting_standard == "J-GAAP"
    assert s.fiscal_year_end == date(2027, 3, 31)
    # scale=6 で円へ正規化
    assert s.net_sales == 49_274_000_000
    assert s.operating_income == 2_055_000_000
    assert s.net_income == 1_578_000_000
    assert s.earnings_per_share == pytest.approx(33.36)
    assert s.total_assets == 71_788_000_000
    # 自己資本比率は scale=-2 で分数（42.0% -> 0.42）
    assert s.capital_adequacy_ratio == pytest.approx(0.42)
    # 現金は2Q短信に概念なし、予想は nil のため欠損
    assert s.cash_and_equivalents is None
    assert s.forecast_net_sales is None
    assert "cash_and_equivalents" in result.missing_fields
    assert "forecast_net_sales" in result.missing_fields
    assert "forecast_2q_net_sales" in result.missing_fields
    # 株式数は単体次元から読む
    assert s.issued_shares == 42_684_880
    assert s.treasury_shares == 2_571_678


def test_extract_ifrs_fy_sign_and_concepts() -> None:
    """IFRS本決算: IFRS拡張概念・sign="-"の負数・配当予想（0円）を抽出する."""
    result = extract_summary_from_ixbrl(_read("consolidated_fy_ifrs-ixbrl.htm"))
    assert result.is_success
    assert result.summary is not None
    s = result.summary
    assert s.quarter == "FY"
    assert s.consolidated is True
    assert s.accounting_standard == "IFRS"
    assert s.net_sales == 6_924_000_000
    # sign="-" は負値として適用される（表示は正の数値）
    assert s.operating_income == -484_000_000
    assert s.net_income == -901_000_000
    assert s.earnings_per_share == pytest.approx(-79.16)
    assert s.owners_equity == 1_118_000_000
    assert s.capital_adequacy_ratio == pytest.approx(0.181)
    assert s.cash_and_equivalents == 1_089_000_000
    assert s.forecast_net_sales == 7_534_000_000
    assert s.forecast_dividend_interim == pytest.approx(0.0)
    assert s.forecast_dividend_year_end == pytest.approx(0.0)
    # IFRSに経常利益は無いため欠損として数える（黙って落とさない）
    assert s.ordinary_income is None
    assert "ordinary_income" in result.missing_fields
    assert s.issued_shares == 11_493_548


def test_extract_nonconsolidated_uses_net_income_concept() -> None:
    """単体短信: 連結factが無くても単体を採用し、純利益はNetIncomeから読む."""
    result = extract_summary_from_ixbrl(_read("nonconsolidated_fy_jgaap-ixbrl.htm"))
    assert result.is_success
    assert result.summary is not None
    s = result.summary
    assert s.consolidated is False
    assert s.accounting_standard == "J-GAAP"
    assert s.net_income == 80_000_000
    assert s.forecast_net_income == 95_000_000
    assert s.cash_and_equivalents == 900_000_000


def test_extract_zip_without_summary_is_error() -> None:
    """Summaryの無いZIP（数値データ訂正相当）はerrorを返し、黙って落とさない."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("XBRLData/Attachment/foo-ixbrl.htm", "<html/>")
    result = extract_summary_from_zip(buf.getvalue())
    assert not result.is_success
    assert result.summary is None
    assert result.error is not None
    assert "Summary" in result.error


def test_extract_empty_and_broken_inputs_are_errors() -> None:
    """空入力・壊れたXMLはerrorとして返る（例外にしない）."""
    assert extract_summary_from_zip(b"").error is not None
    assert extract_summary_from_ixbrl(b"<not-xml").error is not None
