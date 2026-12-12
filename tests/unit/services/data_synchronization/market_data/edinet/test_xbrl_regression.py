"""実 XBRL 構造に基づく EDINET パーサーの回帰テスト.

フィクスチャは `tests/fixtures/edinet_xbrl/` にあり、EDINET 有価証券報告書 XBRL の
構造（名前空間・コンテキスト軸・DEI）と公表値を再現している（出典は同ディレクトリの README）。

検証の狙い:
- 連結（無印コンテキスト）が個別（NonConsolidatedMember）・セグメントより優先される
- 連結判定が NonConsolidated を連結と誤判定しない
- parser の is_consolidated が converter で正しくモデルへ格納される
- IFRS 企業は現状未対応であることが明示される（PR6 で対応予定）
- 銀行は売上高タグが異なることが明示される
- 単体のみ提出の企業は is_consolidated=False で判別できる
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.services.data_synchronization.market_data.edinet.balance_sheet.converter import (
    EdinetBalanceSheetConverter,
)
from app.services.data_synchronization.market_data.edinet.balance_sheet.parser import (
    EdinetBalanceSheetParser,
)
from app.services.data_synchronization.market_data.edinet.edinet_cash_flow_statement.parser import (
    EdinetCashFlowStatementParser,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.converter import (
    EdinetProfitAndLossConverter,
)
from app.services.data_synchronization.market_data.edinet.profit_and_loss.parser import (
    EdinetProfitAndLossParser,
)
from app.services.data_synchronization.market_data.edinet.stock_dividend.parser import (
    EdinetStockDividendParser,
)

FIXTURES = (
    Path(__file__).resolve().parents[6] / "tests" / "fixtures" / "edinet_xbrl"
)

TOYOTA = FIXTURES / "toyota_7203_fy2025_jpgaap_consolidated.xbrl"
SONY_IFRS = FIXTURES / "sony_6758_fy2025_ifrs_consolidated.xbrl"
MUFG_BANK = FIXTURES / "mufg_8306_fy2025_bank_consolidated.xbrl"
STANDALONE_ONLY = FIXTURES / "standalone_only_fy2025_jpgaap_nonconsolidated.xbrl"

META = {
    "doc_id": "S100TEST",
    "sec_code": "72030",
    "submission_date": "2025-06-20",
    "filer_name": "テスト",
}


def _parse_with(parser: Any, path: Path) -> dict:
    """外部 XBRL パーサー（edinet_xbrl）を通して実ファイルをパースする."""
    root = parser.parse_xml(str(path))
    from edinet_xbrl.edinet_xbrl_parser import EdinetXbrlParser

    parsed_xbrl = EdinetXbrlParser().parse_file(str(path))
    return parser.parse_root(root, parsed_xbrl)


# --- 日本基準・連結企業 ---


def test_toyota_pl_prefers_consolidated_context() -> None:
    """PL: 連結（無印）を選び、個別・セグメントは選ばない."""
    result = _parse_with(EdinetProfitAndLossParser(), TOYOTA)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 公表値 売上高 48,036,717 百万円 / 営業利益 4,795,586 百万円 / EPS 369.24 円
    assert current["net_sales"] == pytest.approx(48_036_717_000_000, rel=1e-6)
    assert current["operating_income"] == pytest.approx(4_795_586_000_000, rel=1e-6)
    assert current["eps"] == pytest.approx(369.24, rel=1e-6)
    # 単体値（18,280,000 百万円）やセグメント値（38,000,000 百万円）ではない
    assert current["net_sales"] != pytest.approx(18_280_000_000_000)
    assert current["net_sales"] != pytest.approx(38_000_000_000_000)


def test_toyota_pl_converter_stores_is_consolidated() -> None:
    """parser→converter: is_consolidated がキー不一致で潰れずにモデルへ入る."""
    current = _parse_with(EdinetProfitAndLossParser(), TOYOTA)["current"]
    model = EdinetProfitAndLossConverter().to_pydantic({**current, **META})

    assert model.is_consolidated is True
    assert model.candidate_contexts == "CurrentYearDuration"
    assert model.net_sales is not None
    assert int(model.net_sales) == 48_036_717_000_000


def test_toyota_bs_prefers_consolidated_instant() -> None:
    """BS: Instant 無印（CurrentYearInstant）を選び、個別を選ばない."""
    result = _parse_with(EdinetBalanceSheetParser(), TOYOTA)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearInstant"
    # 公表値 総資産 93,703,140 百万円 / 純資産 36,709,719 百万円
    assert current["total_assets"] == pytest.approx(93_703_140_000_000, rel=1e-6)
    assert current["net_assets"] == pytest.approx(36_709_719_000_000, rel=1e-6)
    assert current["total_assets"] != pytest.approx(50_000_000_000_000)

    model = EdinetBalanceSheetConverter().to_pydantic({**current, **META})
    assert model.is_consolidated is True


def test_toyota_cf_prefers_consolidated() -> None:
    """CF: 連結の営業CFを選ぶ（単体 900,000 百万円ではない）."""
    result = _parse_with(EdinetCashFlowStatementParser(), TOYOTA)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["operating_cf"] == pytest.approx(4_119_863_000_000, rel=1e-6)
    assert current["operating_cf"] != pytest.approx(900_000_000_000)


def test_toyota_dividend_prefers_consolidated() -> None:
    """配当: 連結コンテキストから年間配当 90 円を取得する."""
    result = _parse_with(EdinetStockDividendParser(), TOYOTA)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["dividend_actual"] == pytest.approx(90.0)


# --- IFRS 企業（現状未対応の明示）---


def test_sony_ifrs_is_detected_as_consolidated_but_elements_unmapped() -> None:
    """IFRS: 連結判定はできる。売上高は概要表要素で取れるが、営業利益・EPS は未対応（PR6 で対応予定）."""
    result = _parse_with(EdinetProfitAndLossParser(), SONY_IFRS)
    current = result["current"]

    assert current["is_consolidated"] is True
    # 概要表の共通要素（NetSalesSummaryOfBusinessResults）からは取得できる
    assert current["net_sales"] == pytest.approx(12_967_187_000_000, rel=1e-6)
    # jpigp_cor（IFRS タクソノミ）の営業利益・EPS は現行の XBRL_TAGS に無い
    assert current["operating_income"] is None
    assert current["eps"] is None


# --- 銀行業 ---


def test_mufg_bank_uses_ordinary_income_as_net_sales() -> None:
    """銀行: 売上高は経常収益（OrdinaryIncome）タグで取得し、連結コンテキストを選ぶ."""
    result = _parse_with(EdinetProfitAndLossParser(), MUFG_BANK)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 経常収益 9,700,000 百万円（個別 3,000,000 百万円ではない）
    assert current["net_sales"] == pytest.approx(9_700_000_000_000, rel=1e-6)
    assert current["net_sales"] != pytest.approx(3_000_000_000_000)


# --- 単体のみ提出 ---


def test_standalone_only_is_marked_not_consolidated() -> None:
    """単体のみ: 無印コンテキストでも DEI=無 なら is_consolidated=False."""
    result = _parse_with(EdinetProfitAndLossParser(), STANDALONE_ONLY)
    current = result["current"]

    assert current["is_consolidated"] is False
    assert current["net_sales"] == pytest.approx(5_000_000_000)
    assert current["operating_income"] == pytest.approx(300_000_000)


def test_standalone_only_bs_is_marked_not_consolidated() -> None:
    """単体のみ: BS でも is_consolidated=False."""
    result = _parse_with(EdinetBalanceSheetParser(), STANDALONE_ONLY)
    current = result["current"]

    assert current["is_consolidated"] is False
    assert current["total_assets"] == pytest.approx(8_000_000_000)
