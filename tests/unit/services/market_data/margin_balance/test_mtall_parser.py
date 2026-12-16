"""mtall_parser（JPX 銘柄別信用取引残高 PDF 解析）の単体テスト.

実 PDF の bbox XML（tests/fixtures/jpx_margin/、先頭2ページ）と、
手で組み立てた最小 XML で行・列の解釈を検証します。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from app.services.market_data.margin_balance.mtall_parser import (
    _is_isin,
    parse_mtall_bbox_xml,
    published_datetime,
)

FIXTURE_DIR = Path(__file__).resolve().parents[4] / "fixtures" / "jpx_margin"


def _fixture(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def _word(x_min: float, x_max: float, text: str, y: float) -> str:
    return (
        f'<word xMin="{x_min}" yMin="{y}" xMax="{x_max}" yMax="{y + 8}">{text}</word>'
    )


def _page(rows: list[tuple[float, list[tuple[float, float, str]]]]) -> str:
    words = []
    for y, tokens in rows:
        for x_min, x_max, text in tokens:
            words.append(_word(x_min, x_max, text, y))
    return f'<page width="595" height="842">{"".join(words)}</page>'


def _document(*pages: str) -> str:
    body = "".join(pages)
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><doc>'
        f"{body}</doc></body></html>"
    )


class TestIsIsin:
    """ISIN 判定（形式＋チェックディジット）."""

    @pytest.mark.parametrize(
        "value",
        ["JP3257200000", "JP3122800000", "JP3051650004", "JP3752900005"],
    )
    def test_valid_isin(self, value: str) -> None:
        assert _is_isin(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "BELLSYSTEM24",  # 12文字の社名。形式は ISIN に一致するがチェックディジット不正
            "HOLDINGS,INC.",
            "13010",
            "JP3257200001",  # チェックディジットだけ誤り
            "",
        ],
    )
    def test_invalid_isin(self, value: str) -> None:
        assert _is_isin(value) is False


class TestParseRealFixture:
    """実 PDF の先頭2ページを使った解析."""

    def test_header_dates(self) -> None:
        result = parse_mtall_bbox_xml(_fixture("mtall_p1-2_20261215.xml"))
        assert result.target_date == date(2026, 12, 15)
        assert result.published_at == date(2026, 12, 16)

    def test_issues_have_code_and_isin(self) -> None:
        result = parse_mtall_bbox_xml(_fixture("mtall_p1-2_20261215.xml"))
        assert len(result.issues) == 76
        assert result.warnings == []
        for issue in result.issues:
            assert issue.sec_code
            # 外国株・ETF は US などの ISIN もあるため、国コードではなく形式で確認
            assert issue.isin_code is not None
            assert _is_isin(issue.isin_code)

    def test_first_issue_values(self) -> None:
        first = parse_mtall_bbox_xml(_fixture("mtall_p1-2_20261215.xml")).issues[0]
        assert first.sec_code == "13010"
        assert first.isin_code == "JP3257200000"
        assert first.margin_buy_shares == 104400
        assert first.margin_buy_value == 474061500
        assert first.margin_sell_shares == 1300
        # 合計 = 一般信用 + 制度信用
        assert first.margin_buy_shares == (
            first.negotiable_buy_shares + first.standardized_buy_shares
        )

    def test_previous_day_fixture_parses(self) -> None:
        result = parse_mtall_bbox_xml(_fixture("mtall_p1-2_20261214.xml"))
        assert result.target_date == date(2026, 12, 14)
        assert len(result.issues) > 0
        assert result.warnings == []


class TestCompanyNameNotMistakenForIsin:
    """社名が ISIN 形式に一致しても銘柄行を取りこぼさない（回帰テスト）."""

    def test_bellsystem_row_is_parsed(self) -> None:
        # BELLSYSTEM24 は ISIN 形式（2英字+9英数+1数字）に一致する社名。
        # 修正前は ISIN 位置の誤認でこの行が isin_without_code として捨てられていた。
        header = (84, 291, "As of 2026/12/15 application Tokyo Stock Exchange")
        shares_row = [
            (48.4, 74.3, "BELLSYSTEM24"),
            (76.4, 104.5, "HOLDINGS,INC."),
            (119.0, 129.8, "Prime"),
            (156.0, 164.6, "Loan"),
            (181.9, 192.7, "61830"),
            (199.7, 225.6, "JP3835760004"),
            (227.8, 236.4, "株数"),
            (238.6, 247.2, "Shs."),
            (271.3, 290.7, "5,410,700"),
            (317.0, 332.1, "404,000"),
            (360.8, 363.0, "-"),
            (380.6, 404.4, "112,999,300"),
            (424.2, 428.5, "▲"),
            (430.7, 445.8, "130,000"),
            (474.5, 476.6, "-"),
            (515.9, 518.0, "0"),
            (557.3, 559.4, "0"),
            (581.4, 600.8, "5,410,700"),
            (627.1, 642.2, "404,000"),
        ]
        xml = _document(_page([(64, [header]), (536, shares_row)]))
        result = parse_mtall_bbox_xml(xml)
        assert "page1:isin_without_code" not in result.warnings
        codes = [i.sec_code for i in result.issues]
        assert "61830" in codes


class TestWarnings:
    """欠損・重複の警告."""

    def test_no_issue_rows_warning(self) -> None:
        result = parse_mtall_bbox_xml(_document(_page([])))
        assert "no_issue_rows" in result.warnings
        assert result.issues == []

    def test_duplicate_shares_row_warns(self) -> None:
        row = [
            (182, 193, "13010"),
            (200, 226, "JP3257200000"),
            (228, 236, "株数"),
            (239, 247, "Shs."),
            (278, 291, "100"),
            (326, 332, "10"),
            (389, 404, "200"),
            (433, 446, "20"),
            (496, 518, "50"),
            (540, 559, "5"),
            (581, 601, "50"),
            (627, 642, "5"),
            (662, 684, "150"),
            (709, 725, "15"),
            (744, 766, "50"),
            (797, 808, "5"),
        ]
        xml = _document(_page([(100, row), (140, row)]))
        result = parse_mtall_bbox_xml(xml)
        assert any(w.startswith("page1:duplicate_shares_row") for w in result.warnings)

    def test_issue_level_warnings_are_merged_into_result(self) -> None:
        # 株数行だけがあり金額行が無い銘柄 → 金額行欠落の警告が銘柄単位に付く。
        # その警告が全体の result.warnings に合流していることを確認する。
        row = [
            (182, 193, "13010"),
            (200, 226, "JP3257200000"),
            (228, 236, "株数"),
            (239, 247, "Shs."),
            (278, 291, "100"),
            (326, 332, "10"),
            (389, 404, "200"),
            (433, 446, "20"),
            (496, 518, "50"),
            (540, 559, "5"),
            (581, 601, "50"),
            (627, 642, "5"),
            (662, 684, "150"),
            (709, 725, "15"),
            (744, 766, "50"),
            (797, 808, "5"),
        ]
        result = parse_mtall_bbox_xml(_document(_page([(100, row)])))
        merged = [w for w in result.warnings if w.startswith("missing_value_row")]
        assert merged == ["missing_value_row:13010"]
        # 行単位の warnings にも同じ内容が残る
        assert "missing_value_row:13010" in result.issues[0].warnings

    def test_issue_warning_includes_sec_code(self) -> None:
        # missing_column の警告は集約時に銘柄コードを落とせるよう末尾へ付ける。
        row = [
            (182, 193, "13010"),
            (200, 226, "JP3257200000"),
            (228, 236, "株数"),
            (239, 247, "Shs."),
            # 合計（sell_total / buy_total）列を意図的に省く
            (581, 601, "50"),
            (627, 642, "5"),
        ]
        result = parse_mtall_bbox_xml(_document(_page([(100, row)])))
        assert any(
            w.startswith("missing_column:shares:") and w.endswith(":13010")
            for w in result.warnings
        )


class TestExtractBboxXml:
    """pdftotext による実 PDF からの XML 抽出（環境に pdftotext がある場合）."""

    def test_extracts_xml_from_real_pdf(self) -> None:
        import shutil

        if shutil.which("pdftotext") is None:
            pytest.skip("pdftotext is not installed")
        pdf = FIXTURE_DIR / "real_20261215_mtall.pdf"
        if not pdf.exists():
            pytest.skip("real PDF fixture is not present")
        from app.services.market_data.margin_balance.pdf_text_extractor import (
            extract_bbox_xml,
        )

        xml = extract_bbox_xml(str(pdf))
        result = parse_mtall_bbox_xml(xml)
        assert result.target_date == date(2026, 12, 15)
        assert result.page_count > 100
        # 全銘柄行（株数行と金額行が同数）が取れ、警告が無いこと
        assert len(result.issues) > 4000
        assert result.warnings == []


class TestPublishedDatetime:
    """公表日から公表日時を決める."""

    def test_known_date_uses_16h(self) -> None:
        assert published_datetime(date(2026, 12, 16), datetime(2026, 12, 16, 9)) == datetime(
            2026, 12, 16, 16, 0
        )

    def test_unknown_date_falls_back(self) -> None:
        fallback = datetime(2026, 12, 16, 9, 30)
        assert published_datetime(None, fallback) == fallback
