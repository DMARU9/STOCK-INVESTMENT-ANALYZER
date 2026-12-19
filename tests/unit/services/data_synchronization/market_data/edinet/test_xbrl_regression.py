"""実 XBRL 構造に基づく EDINET パーサーの回帰テスト.

フィクスチャは `tests/fixtures/edinet_xbrl/` にあり、EDINET 有価証券報告書 XBRL の
構造（名前空間・コンテキスト軸・DEI）と公表値を再現している（出典は同ディレクトリの README）。

検証の狙い:
- 連結（無印コンテキスト）が個別（NonConsolidatedMember）・セグメントより優先される
- 連結判定が NonConsolidated を連結と誤判定しない
- parser の is_consolidated が converter で正しくモデルへ格納される
- IFRS 企業は jpigp_cor の要素（売上収益・営業利益・EPS・営業CF・資産等）から取得できる
- 銀行の経常収益は売上とは別概念として net_sales に入れない
- 証券など売上高を持たない業種は営業収益を net_sales に入れる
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

FIXTURES = Path(__file__).resolve().parents[6] / "tests" / "fixtures" / "edinet_xbrl"

TOYOTA = FIXTURES / "toyota_7203_fy2025_jpgaap_consolidated.xbrl"
TOYOTA_IFRS_EXT = FIXTURES / "toyota_7203_fy2025_ifrs_extension_consolidated.xbrl"
SONY_IFRS = FIXTURES / "sony_6758_fy2025_ifrs_consolidated.xbrl"
MUFG_BANK = FIXTURES / "mufg_8306_fy2025_bank_consolidated.xbrl"
NOMURA_SEC = FIXTURES / "nomura_8604_fy2025_securities_consolidated.xbrl"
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


def test_sony_ifrs_extracts_pl_eps_and_cf_from_jpigp() -> None:
    """IFRS: 連結判定・売上収益・営業利益・EPS・営業CF・資産を jpigp_cor から取得する."""
    result = _parse_with(EdinetProfitAndLossParser(), SONY_IFRS)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 公表値 売上高及び営業収益 12,967,187 百万円 / 営業利益 1,407,093 百万円 / EPS 174.41 円
    assert current["net_sales"] == pytest.approx(12_967_187_000_000, rel=1e-6)
    assert current["operating_income"] == pytest.approx(1_407_093_000_000, rel=1e-6)
    assert current["eps"] == pytest.approx(174.41, rel=1e-6)

    cf = _parse_with(EdinetCashFlowStatementParser(), SONY_IFRS)["current"]
    assert cf["operating_cf"] == pytest.approx(2_058_000_000_000, rel=1e-6)

    bs = _parse_with(EdinetBalanceSheetParser(), SONY_IFRS)["current"]
    assert bs["total_assets"] == pytest.approx(35_805_000_000_000, rel=1e-6)
    assert bs["net_assets"] == pytest.approx(12_000_000_000_000, rel=1e-6)
    assert bs["shareholders_equity"] == pytest.approx(11_000_000_000_000, rel=1e-6)


# --- 銀行業 ---


def test_mufg_bank_ordinary_income_is_not_net_sales() -> None:
    """銀行: 経常収益は売上とは別概念のため net_sales には入れない（連結コンテキストは選ぶ）."""
    result = _parse_with(EdinetProfitAndLossParser(), MUFG_BANK)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 経常収益 9,700,000 百万円（連結）は net_sales に入れない
    assert current["net_sales"] is None
    assert current["eps"] == pytest.approx(150.00, rel=1e-6)


# --- 営業収益系業種（証券）---


def test_nomura_securities_uses_operating_revenue() -> None:
    """証券: 売上高の代わりに営業収益（OperatingRevenueSEC）を net_sales に入れる."""
    result = _parse_with(EdinetProfitAndLossParser(), NOMURA_SEC)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 公表値 営業収益 4,736,743 百万円（個別 1,500,000 百万円ではない）
    assert current["net_sales"] == pytest.approx(4_736_743_000_000, rel=1e-6)
    assert current["net_sales"] != pytest.approx(1_500_000_000_000)
    # 経常利益は売上ではないので入れない
    assert current["eps"] == pytest.approx(115.3, rel=1e-6)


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


# --- PR12: トヨタ型（IFRS 拡張タクソノミ）の売上・EPS 取りこぼし ---


def test_toyota_ifrs_extension_extracts_consolidated_net_sales_and_eps() -> None:
    """トヨタ型: 拡張タクソノミの連結売上収益と IFRS 概要表 EPS を取得する（PR12）.

    実書類 S100VWVY（提出 2025-06-18、期末 2025-03-31）実測に基づく最小再構成。
    修正前は net_sales / eps が None（標準要素は単体のみ）だった。
    """
    result = _parse_with(EdinetProfitAndLossParser(), TOYOTA_IFRS_EXT)
    current = result["current"]

    assert current["is_consolidated"] is True
    assert current["candidate_contexts"] == "CurrentYearDuration"
    # 連結売上収益 48,036,704,000,000 円（拡張 TotalNetRevenuesIFRS 等、member なし）
    assert current["net_sales"] == pytest.approx(48_036_704_000_000, rel=1e-6)
    # 連結 EPS（基本）359.56 円（jpcrp IFRS 概要表 / jpigp BasicAndDiluted）
    assert current["eps"] == pytest.approx(359.56, rel=1e-6)


def test_toyota_ifrs_extension_does_not_pick_segment_or_standalone_sales() -> None:
    """トヨタ型: セグメント値・単体値・製品売上のみの要素を拾わない（PR12 誤拾い対策）."""
    result = _parse_with(EdinetProfitAndLossParser(), TOYOTA_IFRS_EXT)
    current = result["current"]

    # SalesRevenuesIFRS のセグメント値（自動車 43.20 兆円）ではない
    assert current["net_sales"] != pytest.approx(43_200_000_000_000)
    # OperatingRevenueFromExternalCustomersIFRS のセグメント値でもない
    assert current["net_sales"] != pytest.approx(43_200_000_000_000)
    # SalesOfProductsIFRS（製品売上のみ 43,598,877,000,000 円）は売上総額ではない
    assert current["net_sales"] != pytest.approx(43_598_877_000_000)
    # IntersegmentOperatingRevenuesIFRS（消去対象）は売上ではない
    assert current["net_sales"] != pytest.approx(-1_090_000_000_000)
    # 単体 NetSales（18.28 兆円）と単体 EPS（290.15 円）ではない
    assert current["net_sales"] != pytest.approx(18_277_671_000_000)
    assert current["eps"] != pytest.approx(290.15)


# --- PR13: 投資CF・純利益・発行済株式数 ---

from app.services.data_synchronization.market_data.edinet.edinet_cash_flow_statement.converter import (  # noqa: E402
    EdinetCashFlowStatementConverter,
)


def test_toyota_pr13_three_items_prefer_consolidated() -> None:
    """PR13 日本基準: 純利益・投資CF・株式数は連結値を選ぶ（単体ではない）."""
    current = _parse_with(EdinetProfitAndLossParser(), TOYOTA)["current"]
    assert current["is_consolidated"] is True
    # 純利益は親会社帰属（ProfitLossAttributableToOwnersOfParent 4.70 兆円）を優先
    assert current["net_income"] == pytest.approx(4_700_000_000_000, rel=1e-6)
    assert current["net_income"] != pytest.approx(4_765_086_000_000)
    assert current["net_income"] != pytest.approx(1_450_000_000_000)

    cf_current = _parse_with(EdinetCashFlowStatementParser(), TOYOTA)["current"]
    assert cf_current["investing_cf"] == pytest.approx(-1_696_000_000_000, rel=1e-6)
    assert cf_current["investing_cf"] != pytest.approx(-500_000_000_000)

    bs_current = _parse_with(EdinetBalanceSheetParser(), TOYOTA)["current"]
    assert bs_current["shares_outstanding"] == 12_647_725_000
    assert bs_current["shares_outstanding"] != 13_000_000_000


def test_pr13_converters_carry_new_fields() -> None:
    """PR13: converter 経由で新フィールドがモデルに残る."""
    pl = EdinetProfitAndLossConverter().to_pydantic(
        {**_parse_with(EdinetProfitAndLossParser(), TOYOTA)["current"], **META}
    )
    assert pl.net_income is not None
    assert int(pl.net_income) == 4_700_000_000_000

    cf = EdinetCashFlowStatementConverter().to_pydantic(
        {
            **_parse_with(EdinetCashFlowStatementParser(), TOYOTA)["current"],
            **META,
        }
    )
    assert cf.investing_cf is not None
    assert int(cf.investing_cf) == -1_696_000_000_000

    from app.services.data_synchronization.market_data.edinet.balance_sheet.converter import (
        EdinetBalanceSheetConverter as _BsConv,
    )

    bs = _BsConv().to_pydantic(
        {**_parse_with(EdinetBalanceSheetParser(), TOYOTA)["current"], **META}
    )
    assert bs.shares_outstanding == 12_647_725_000


def test_sony_pr13_ifrs_three_items() -> None:
    """PR13 IFRS: 純利益・投資CF・株式数を jpigp/概要表から取得する."""
    current = _parse_with(EdinetProfitAndLossParser(), SONY_IFRS)["current"]
    assert current["net_income"] == pytest.approx(1_020_000_000_000, rel=1e-6)
    assert current["net_income"] != pytest.approx(1_078_915_000_000)

    cf_current = _parse_with(EdinetCashFlowStatementParser(), SONY_IFRS)["current"]
    assert cf_current["investing_cf"] == pytest.approx(-800_000_000_000, rel=1e-6)

    bs_current = _parse_with(EdinetBalanceSheetParser(), SONY_IFRS)["current"]
    assert bs_current["shares_outstanding"] == 6_120_000_000


def test_standalone_pr13_items_marked_not_consolidated() -> None:
    """PR13 単体のみ: 3項目を取得しつつ is_consolidated=False のまま."""
    current = _parse_with(EdinetProfitAndLossParser(), STANDALONE_ONLY)["current"]
    assert current["is_consolidated"] is False
    assert current["net_income"] == pytest.approx(190_000_000)
    cf_current = _parse_with(EdinetCashFlowStatementParser(), STANDALONE_ONLY)["current"]
    assert cf_current["is_consolidated"] is False
    assert cf_current["investing_cf"] == pytest.approx(-120_000_000)
    bs_current = _parse_with(EdinetBalanceSheetParser(), STANDALONE_ONLY)["current"]
    assert bs_current["is_consolidated"] is False
    assert bs_current["shares_outstanding"] == 20_000_000


# --- 発行済株式数: 単体 Instant コンテキストへのフォールバック ---


def test_toyota_shares_fallback_to_nonconsolidated_instant() -> None:
    """トヨタ型: 株式数が単体 Instant にしか無くても、連結優先の選択に負けず取得できる.

    実書類では TotalNumberOfIssuedSharesSummaryOfBusinessResults /
    TotalNumberOfIssuedShares は単体（NonConsolidatedMember）の Instant コンテキストに
    しか存在しない。共通のコンテキスト選択は連結を優先するため、株式数だけの
    フォールバックが無いと未入力になる（連結行 106,415 件の再現）。
    """
    bs_current = _parse_with(EdinetBalanceSheetParser(), TOYOTA)["current"]
    # 連結コンテキストが選択されている（株式数以外は従来どおり）
    assert bs_current["candidate_contexts"] == "CurrentYearInstant"
    # 概要表（単体 Instant）12,647,725,000 を優先し、jppfs の 13,000,000,000 ではない
    assert bs_current["shares_outstanding"] == 12_647_725_000
    assert bs_current["shares_outstanding"] != 13_000_000_000
    # 4期前（Prior4YearInstant）の 16,314,987,000 ではない
    assert bs_current["shares_outstanding"] != 16_314_987_000
    # 他項目は連結値のまま（単体へ漏れていない）
    assert bs_current["total_assets"] == pytest.approx(93_703_140_000_000, rel=1e-6)
    assert bs_current["total_assets"] != pytest.approx(50_000_000_000_000)


def test_sony_shares_fallback_to_nonconsolidated_instant() -> None:
    """ソニー型: IFRS 企業でも概要表の株式数が単体 Instant にのみあれば取得できる."""
    bs_current = _parse_with(EdinetBalanceSheetParser(), SONY_IFRS)["current"]
    assert bs_current["shares_outstanding"] == 6_120_000_000
    # 4期前（Prior4YearInstant）の 1,261,082,000 ではない
    assert bs_current["shares_outstanding"] != 1_261_082_000


def test_shares_prior_period_only_is_not_returned(tmp_path: Path) -> None:
    """当期の株式数が無く過去期間にしか無い場合、過去値を返さず None になる."""
    xbrl = tmp_path / "prior_only.xbrl"
    xbrl.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
    xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
    xmlns:jpcrp_cor="http://disclosure.edinet-fsa.go.jp/taxonomy/jpcrp/2024-12-31/jpcrp_cor"
    xmlns:jppfs_cor="http://disclosure.edinet-fsa.go.jp/taxonomy/jppfs/2024-12-31/jppfs_cor">
  <xbrli:context id="FilingDateInstant">
    <xbrli:entity><xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">E00000-000</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-06-20</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="CurrentYearInstant">
    <xbrli:entity><xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">E00000-000</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-03-31</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="Prior4YearInstant_NonConsolidatedMember">
    <xbrli:entity>
      <xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">E00000-000</xbrli:identifier>
      <xbrli:segment>
        <xbrldi:explicitMember dimension="jpcrp_cor:ConsolidatedOrNonConsolidatedAxis">jpcrp_cor:NonConsolidatedMember</xbrldi:explicitMember>
      </xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2021-03-31</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:unit id="Shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>
  <xbrli:unit id="JPY"><xbrli:measure>iso4217:JPY</xbrli:measure></xbrli:unit>
  <jppfs_cor:Assets contextRef="CurrentYearInstant" unitRef="JPY" decimals="-6">1000000000</jppfs_cor:Assets>
  <jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults contextRef="Prior4YearInstant_NonConsolidatedMember" unitRef="Shares" decimals="0">16314987000</jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults>
</xbrli:xbrl>
""",
        encoding="utf-8",
    )
    bs_current = _parse_with(EdinetBalanceSheetParser(), xbrl)["current"]
    assert bs_current is not None
    assert bs_current["shares_outstanding"] is None
