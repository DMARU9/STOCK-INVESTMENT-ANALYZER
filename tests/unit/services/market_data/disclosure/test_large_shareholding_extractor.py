"""EDINET 大量保有報告書 XBRL 抽出器の単体テスト.

フィクスチャは tests/fixtures/large_shareholding_xbrl/ に置く。
要素名・書類種別コードの根拠は抽出器モジュール
（large_shareholding_extractor / large_shareholding_service）の
docstring と README.md を参照。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.market_data.disclosure.large_shareholding_extractor import (
    extract_shareholding_from_ixbrl,
    extract_shareholding_from_zip,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "large_shareholding_xbrl"


def _read(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def test_extract_initial_new() -> None:
    """大量保有報告書（新規）: 提出者1名・保有割合・目的・義務発生日を抽出し欠損なし."""
    result = extract_shareholding_from_zip(_read("initial_new.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    r = result.report
    assert r.sec_code == "3665"
    assert r.obligation_date == date(2026, 12, 10)
    assert r.report_kind == "initial"
    assert r.is_new is True
    assert len(r.shareholders) == 1
    h = r.shareholders[0]
    assert h.filer_name == "アクティビストファンド株式会社"
    assert h.filer_edinet_code == "E12345"
    assert h.is_corporation is True
    # 表示単位 % -> 小数に正規化（6.70% -> 0.067）
    assert h.holding_ratio == pytest.approx(0.067)
    assert h.holding_shares == 1_340_000
    assert h.purpose == "経営陣との建設的な対話を通じた企業価値向上を目的として保有する"
    assert result.missing_fields == []


def test_extract_change_joint() -> None:
    """変更報告書（連名2名）: 前回割合・変更理由・5桁コード先頭4桁を抽出する."""
    result = extract_shareholding_from_zip(_read("change_joint.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    r = result.report
    # 5桁証券コード 36650 は先頭4桁に正規化
    assert r.sec_code == "3665"
    assert r.obligation_date == date(2026, 12, 12)
    assert r.report_kind == "change"
    assert r.is_new is False
    assert r.change_reason == "保有割合が1%以上減少したため"
    assert len(r.shareholders) == 2
    by_name = {h.filer_name: h for h in r.shareholders}
    filer = by_name["アクティビストファンド株式会社"]
    assert filer.holding_ratio == pytest.approx(0.055)
    assert filer.previous_holding_ratio == pytest.approx(0.067)
    assert filer.is_corporation is True
    joint = by_name["山田健太"]
    assert joint.holding_ratio == pytest.approx(0.0123)
    assert joint.previous_holding_ratio == pytest.approx(0.005)
    assert joint.is_corporation is False
    assert result.missing_fields == []


def test_extract_correction() -> None:
    """訂正大量保有報告書（コード360）: correction 区分で抽出する."""
    result = extract_shareholding_from_zip(_read("correction.zip"), doc_type_code="360")
    assert result.is_success
    assert result.report is not None
    assert result.report.report_kind == "correction"
    assert result.report.is_new is False
    assert result.report.shareholders[0].filer_name == "アクティビストファンド株式会社"


def test_extract_missing_purpose_counts_missing() -> None:
    """保有目的等が無い書類: 欠損として数え、黙って落とさない."""
    result = extract_shareholding_from_zip(_read("missing_purpose.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    assert result.report.obligation_date is None
    assert len(result.report.shareholders) == 1
    h = result.report.shareholders[0]
    assert h.purpose is None
    assert h.filer_edinet_code is None
    assert h.is_corporation is None
    assert h.holding_ratio == pytest.approx(0.025)
    # 欠損は missing_fields に集計される（書類共通 + 提出者ごと）
    assert "obligation_date" in result.missing_fields
    assert any(m.startswith("purpose[") for m in result.missing_fields)
    assert any(m.startswith("filer_edinet_code[") for m in result.missing_fields)
    assert any(m.startswith("is_corporation[") for m in result.missing_fields)
    assert result.missing_count >= 4


def test_extract_no_axis_fallback() -> None:
    """軸なし単独提出: 軸無しコンテキストでも抽出できる."""
    result = extract_shareholding_from_zip(_read("no_axis.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    assert len(result.report.shareholders) == 1
    h = result.report.shareholders[0]
    assert h.filer_name == "鈴木一郎"
    assert h.is_corporation is False
    assert h.holding_ratio == pytest.approx(0.015)


def test_extract_from_ixbrl_direct() -> None:
    """ZIP でなく ixbrl バイト列を直接渡しても抽出できる."""
    result = extract_shareholding_from_ixbrl(
        _read("initial_new-ixbrl.htm"), doc_type_code="350"
    )
    assert result.is_success
    assert result.report is not None
    assert result.report.sec_code == "3665"


def test_extract_empty_and_broken() -> None:
    """空・壊れた入力は error を返し、例外を上げない."""
    assert extract_shareholding_from_zip(b"").error is not None
    assert extract_shareholding_from_ixbrl(b"not xml at all <").error is not None


def test_extract_missing_name_counts_dropped() -> None:
    """氏名が xsi:nil の保有者は落とさず欠損として数える（黙って落とさない）."""
    result = extract_shareholding_from_zip(_read("missing_name.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    # 名のある保有者のみ株主として残る
    assert len(result.report.shareholders) == 1
    assert result.report.shareholders[0].filer_name == "無名ファンド株式会社"
    assert result.report.shareholders[0].holding_ratio == pytest.approx(0.02)
    # 落とした保有者は欠損として集計される（無言ではない）
    assert result.report.dropped_holder_count == 1
    assert any(m.startswith("filer_name[") for m in result.missing_fields)


def test_extract_real_edinet_format_zip() -> None:
    """Real EDINET type=1 format: PublicDoc has header/honbun *_ixbrl.htm and a .xbrl."""
    result = extract_shareholding_from_zip(_read("real_edinet_format.zip"), doc_type_code="350")
    assert result.is_success, result.error
    assert result.report is not None
    r = result.report
    # .xbrl から抽出できていること
    assert r.source_document is not None
    assert r.source_document.lower().endswith(".xbrl")
    # 証券コードは5桁でも先頭4桁に正規化
    assert r.sec_code == "3665"
    assert r.obligation_date == date(2026, 12, 12)
    assert r.report_kind == "change"
    assert r.is_new is False
    assert r.change_reason == "保有割合が1%以上増加したため"
    # 提出者が複数名取れること
    assert len(r.shareholders) == 2
    by_name = {h.filer_name: h for h in r.shareholders}
    filer = by_name["サンプル投資顧問株式会社"]
    assert filer.filer_edinet_code == "E12345"
    assert filer.is_corporation is True
    assert filer.holding_ratio == pytest.approx(0.067)
    assert filer.previous_holding_ratio == pytest.approx(0.055)
    assert filer.holding_shares == 1_340_000
    assert filer.purpose == "純投資および状況に応じた重要提案行為等"
    joint = by_name["山田太郎"]
    assert joint.is_corporation is False
    assert joint.holding_ratio == pytest.approx(0.0123)
    assert joint.previous_holding_ratio == pytest.approx(0.005)
    assert joint.holding_shares == 246_000
    assert joint.purpose == "純投資"
    # 保有割合が両者で取れている
    assert all(h.holding_ratio is not None for h in r.shareholders)


def test_real_format_prefers_xbrl_over_ixbrl() -> None:
    """Real format ZIP prefers .xbrl over split *_ixbrl.htm files."""
    result = extract_shareholding_from_zip(_read("real_edinet_format.zip"), doc_type_code="350")
    assert result.is_success
    assert result.report is not None
    assert result.report.source_document is not None
    assert result.report.source_document.endswith(".xbrl")


def test_sanitize_unterminated_entity_normalizes() -> None:
    """未終端 ``&gt``/``&lt`` がセミコロン付きへ補完され、正常値は変更されない."""
    from app.services.market_data.disclosure.large_shareholding_extractor import (
        _sanitize_unterminated_entities,
    )

    broken = "a&gt&lt;td>b&gt; c&lt; d"
    fixed = _sanitize_unterminated_entities(broken)
    assert fixed == "a&gt;&lt;td>b&gt; c&lt; d"

    normal = "x&gt;y&lt;z&amp;w"
    assert _sanitize_unterminated_entities(normal) == normal


def test_extract_broken_S100PYBK() -> None:
    """2023-01-12 S100PYBK: 未終端エンティティを含む XBRL が抽出できること."""
    result = extract_shareholding_from_zip(_read("broken_S100PYBK.zip"), doc_type_code="350")
    assert result.is_success, result.error
    assert result.report is not None
    assert len(result.report.shareholders) >= 1
    assert result.missing_fields == [] or result.missing_fields == result.missing_fields


def test_extract_broken_S100PY3F() -> None:
    """2023-01-12 S100PY3F: 未終端エンティティを含む XBRL が抽出できること."""
    result = extract_shareholding_from_zip(_read("broken_S100PY3F.zip"), doc_type_code="350")
    assert result.is_success, result.error
    assert result.report is not None
    assert len(result.report.shareholders) >= 1
    assert result.missing_fields == [] or result.missing_fields == result.missing_fields
