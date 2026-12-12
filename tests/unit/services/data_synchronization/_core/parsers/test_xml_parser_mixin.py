"""Tests for XMLParserMixin parsing and text extraction."""

from __future__ import annotations

from pathlib import Path

from lxml import etree

from app.services.data_synchronization._core.parsers.xml_parser_mixin import XMLParserMixin


def test_parse_xml_and_extract_text(tmp_path: Path):
    """Parse simple XML file and extract child text."""
    xml = "<root><child>hello</child></root>"
    p = tmp_path / "sample.xml"
    p.write_bytes(xml.encode("utf-8"))

    root = XMLParserMixin.parse_xml(str(p))
    assert isinstance(root, etree._Element)
    assert root.tag == "root"

    texts = XMLParserMixin.extract_text(root, "./child/text()")
    assert texts == ["hello"]


def test_parse_xml_recover_on_malformed(tmp_path: Path):
    """Malformed XML should be parsed with recovery enabled."""
    bad = "<root><child>oops"
    p = tmp_path / "bad.xml"
    p.write_bytes(bad.encode("utf-8"))

    root = XMLParserMixin.parse_xml(str(p))
    assert isinstance(root, etree._Element)


def test_extract_text_with_namespace():
    """Extract text using namespace-aware XPath."""
    xml = '<root xmlns:ns="http://example.com"><ns:item>val</ns:item></root>'
    root = etree.fromstring(xml.encode("utf-8"))
    texts = XMLParserMixin.extract_text(
        root, ".//ns:item/text()", namespaces={"ns": "http://example.com"}
    )
    assert texts == ["val"]


# --- 連結厳密化（select_contexts / determine_consolidation） ---


def test_select_contexts_prefers_memberless_and_is_deterministic():
    """無印（連結）だけを返し、入力順に関わらず決定的であること."""
    mixin = XMLParserMixin()
    candidates = [
        "CurrentYearDuration_NonConsolidatedMember",
        "CurrentYearDuration_SegmentMember",
        "CurrentYearDuration",
        "CurrentYearDuration_ConsolidatedMember",
    ]
    expected = ["CurrentYearDuration"]
    assert mixin.select_contexts(candidates) == expected
    assert mixin.select_contexts(list(reversed(candidates))) == expected


def test_select_contexts_falls_back_to_standalone():
    """連結が存在せず個別のみの企業では個別コンテキストを返す."""
    mixin = XMLParserMixin()
    candidates = [
        "CurrentYearDuration_NonConsolidatedMember",
        "CurrentYearDuration_SegmentMember",
    ]
    assert mixin.select_contexts(candidates) == ["CurrentYearDuration_NonConsolidatedMember"]


def test_select_contexts_keeps_period_axis():
    """先頭候補の期間軸に揃え、別年度のコンテキストは混ぜない."""
    mixin = XMLParserMixin()
    candidates = [
        "CurrentYearDuration_NonConsolidatedMember",
        "Prior1YearDuration_NonConsolidatedMember",
    ]
    assert mixin.select_contexts(candidates) == ["CurrentYearDuration_NonConsolidatedMember"]


def test_determine_consolidation_not_fooled_by_non_consolidated():
    """NonConsolidated を連結（True）と誤判定しない."""
    root = etree.fromstring(
        '<root xmlns:xbrli="http://www.xbrl.org/2003/instance"></root>'.encode("utf-8")
    )
    mixin = XMLParserMixin()
    assert (
        mixin.determine_consolidation(root, ["CurrentYearDuration_NonConsolidatedMember"]) is False
    )
    # 無印は連結
    assert mixin.determine_consolidation(root, ["CurrentYearDuration"]) is True


def test_select_contexts_detects_member_from_context_definition():
    """context ID が無機質（実 EDINET 形式）でも context 定義の member で判定できること."""
    xml = (
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"'
        ' xmlns:xbrldi="http://xbrl.org/2006/xbrldi"'
        ' xmlns:jppfs_cor="http://disclosure.edinet-fsa.go.jp/taxonomy/jppfs/2024-12-31/jppfs_cor">'
        '<xbrli:context id="jppfs_cor_CurrentYearDuration">'
        '<xbrli:entity><xbrli:identifier scheme="s">E1</xbrli:identifier></xbrli:entity>'
        "<xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate>"
        "<xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period>"
        "</xbrli:context>"
        '<xbrli:context id="jppfs_cor_CurrentYearDuration_1">'
        '<xbrli:entity><xbrli:identifier scheme="s">E1</xbrli:identifier>'
        "<xbrli:segment><xbrldi:explicitMember"
        ' dimension="jppfs_cor:ConsolidatedOrNonConsolidatedAxis">'
        "jppfs_cor:NonConsolidatedMember</xbrldi:explicitMember></xbrli:segment>"
        "</xbrli:entity>"
        "<xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate>"
        "<xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period>"
        "</xbrli:context>"
        '<xbrli:context id="jppfs_cor_CurrentYearDuration_2">'
        '<xbrli:entity><xbrli:identifier scheme="s">E1</xbrli:identifier>'
        "<xbrli:segment><xbrldi:explicitMember"
        ' dimension="jppfs_cor:ConsolidatedOrNonConsolidatedAxis">'
        "jppfs_cor:ConsolidatedMember</xbrldi:explicitMember></xbrli:segment>"
        "</xbrli:entity>"
        "<xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate>"
        "<xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period>"
        "</xbrli:context>"
        "</xbrli:xbrl>"
    )
    root = etree.fromstring(xml.encode("utf-8"))
    mixin = XMLParserMixin()
    candidates = [
        "jppfs_cor_CurrentYearDuration_1",
        "jppfs_cor_CurrentYearDuration_2",
        "jppfs_cor_CurrentYearDuration",
    ]
    # 無印（member なし）が連結として最優先される
    assert mixin.select_contexts(candidates, root=root) == ["jppfs_cor_CurrentYearDuration"]
    # 無印が無ければ ConsolidatedMember より NonConsolidated を優先しない…ではなく
    # 個別のみの企業判定: 個別が存在する場合は個別を返す（ルール2）
    assert mixin.select_contexts(candidates[:2], root=root) == ["jppfs_cor_CurrentYearDuration_1"]
    assert mixin.determine_consolidation(root, ["jppfs_cor_CurrentYearDuration_1"]) is False


def test_determine_consolidation_respects_dei_no():
    """DEI が連結財務諸表の非作成（無）を示す企業は無印でも False."""
    xml = (
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"'
        ' xmlns:jpdei_cor="http://disclosure.edinet-fsa.go.jp/taxonomy/jpdei/2024-12-31/jpdei_cor">'
        '<jpdei_cor:WhetherConsolidatedFinancialStatementsArePreparedDEI contextRef="FilingDateInstant">'
        "無</jpdei_cor:WhetherConsolidatedFinancialStatementsArePreparedDEI>"
        "</xbrli:xbrl>"
    )
    root = etree.fromstring(xml.encode("utf-8"))
    mixin = XMLParserMixin()
    assert mixin.determine_consolidation(root, ["CurrentYearDuration"]) is False
