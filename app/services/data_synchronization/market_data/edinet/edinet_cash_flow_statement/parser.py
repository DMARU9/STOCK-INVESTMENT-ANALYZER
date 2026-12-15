"""EDINET XBRL からキャッシュフロー（営業活動）を抽出するパーサーモジュール."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from lxml import etree

from app.services.data_synchronization._core.parsers.base_parser import BaseParser
from app.services.data_synchronization._core.parsers.xml_parser_mixin import XMLParserMixin

# Module-level placeholder for external XBRL parser class; tests may monkeypatch this.
XbrlParser = None


class EdinetCashFlowStatementParser(BaseParser, XMLParserMixin):
    """XBRL からキャッシュフローを抽出する簡易パーサー."""

    # 年度キーを profit_and_loss と揃える（将来の拡張性のため）
    YEARS = ["current"]
    # YEARS = ["current", "prior1", "prior2", "prior3", "prior4"]

    # コンテキスト候補パターン（balance_sheet / profit_and_loss と互換性を持たせる）
    # 年次 + 四半期累計（YTD）。半期は上期累計として CurrentQuarterDuration に入る。
    CONTEXT_PATTERNS = {
        "current": [
            "CurrentYearDuration",
            "CurrentYearDuration_ConsolidatedMember",
            "CurrentYearDuration_NonConsolidatedMember",
            "CurrentQuarterDuration",
            "CurrentQuarterDuration_ConsolidatedMember",
            "CurrentQuarterDuration_NonConsolidatedMember",
        ],
    }
    # CONTEXT_PATTERNS = {
    #     "current": [
    #         "CurrentYearDuration",
    #         "CurrentYearDuration_ConsolidatedMember",
    #         "CurrentYearDuration_NonConsolidatedMember",
    #     ],
    #     "prior1": [
    #         "Prior1YearDuration",
    #         "Prior1YearDuration_ConsolidatedMember",
    #         "Prior1YearDuration_NonConsolidatedMember",
    #     ],
    #     "prior2": [
    #         "Prior2YearDuration",
    #         "Prior2YearDuration_ConsolidatedMember",
    #         "Prior2YearDuration_NonConsolidatedMember",
    #     ],
    #     "prior3": [
    #         "Prior3YearDuration",
    #         "Prior3YearDuration_ConsolidatedMember",
    #         "Prior3YearDuration_NonConsolidatedMember",
    #     ],
    #     "prior4": [
    #         "Prior4YearDuration",
    #         "Prior4YearDuration_ConsolidatedMember",
    #         "Prior4YearDuration_NonConsolidatedMember",
    #     ],
    # }

    # 優先順位: 上から順に試し、最初に値が取れた候補を採用する（決定的）。
    # 日本基準 → IFRS の順。要素名は EDINET タクソノミ 2026-12-01 の
    # jppfs_cor_2026-12-01.xsd / jpigp_cor_2026-12-01.xsd で実在を確認済み。
    XBRL_TAGS = {
        "operating_cf": [
            "jppfs_cor:NetCashProvidedByUsedInOperatingActivities",
            # IFRS（営業活動によるキャッシュ・フロー）
            "jpigp_cor:NetCashProvidedByUsedInOperatingActivitiesIFRS",
        ],
        # 投資活動によるキャッシュ・フロー（PR13）。
        # 日本基準の標準要素は InvestmentActivities 形式（2018-03-31 以降の
        # タクソノミで確認）。旧形式 InvestingActivities も保険として後段に置く。
        "investing_cf": [
            "jppfs_cor:NetCashProvidedByUsedInInvestmentActivities",
            "jppfs_cor:NetCashProvidedByUsedInInvestingActivities",
            # IFRS（投資活動によるキャッシュ・フロー）
            "jpigp_cor:NetCashProvidedByUsedInInvestingActivitiesIFRS",
            # 概要表（日本基準）
            "jpcrp_cor:NetCashProvidedByUsedInInvestingActivitiesSummaryOfBusinessResults",
            # 概要表（IFRS）
            "jpcrp_cor:CashFlowsFromUsedInInvestingActivitiesIFRSSummaryOfBusinessResults",
        ],
    }

    def parse_root(self, root: etree._Element, parsed_xbrl: Any) -> Dict[str, Any]:
        """Parse the root XML element and extract data for configured years."""
        all_contexts = self._get_all_available_contexts(root)

        result: Dict[str, Any] = {}
        for year_key in self.YEARS:
            contexts = self._get_contexts_for_year(year_key, all_contexts, root)
            if contexts:
                result[year_key] = self.parse_single_year(parsed_xbrl, root, contexts, year_key)
            else:
                result[year_key] = None
        return result

    def _get_contexts_for_year(
        self, year_key: str, all_contexts: List[str], root: etree._Element
    ) -> List[str]:
        patterns = self.CONTEXT_PATTERNS.get(year_key, [])
        prioritized: List[str] = []
        for pattern in patterns:
            for ctx in all_contexts:
                if pattern in ctx and ctx not in prioritized:
                    prioritized.append(ctx)
        return self.select_contexts(prioritized, all_contexts, root)

    def parse_single_year(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str], year_key: str
    ) -> Dict[str, Any]:
        """Parse a single year's data from XBRL for given contexts."""
        operating_cf = self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS["operating_cf"], contexts
        )
        investing_cf = self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS["investing_cf"], contexts
        )
        period_end = self.get_period_end_date(root, contexts)
        consolidation = self.determine_consolidation(root, contexts)

        period_end_date: Optional[date] = None
        try:
            if isinstance(period_end, datetime):
                period_end_date = period_end.date()
            elif isinstance(period_end, date):
                period_end_date = period_end
            elif isinstance(period_end, str):
                try:
                    period_end_date = datetime.fromisoformat(period_end).date()
                except Exception:
                    try:
                        period_end_date = datetime.strptime(period_end, "%Y-%m-%d").date()
                    except Exception:
                        period_end_date = None
        except Exception:
            period_end_date = None

        return {
            "operating_cf": operating_cf,
            "investing_cf": investing_cf,
            "period_end": period_end,
            "period_end_date": period_end_date,
            "is_consolidated": consolidation,
            # 実際に優先使用したコンテキスト（連結厳密化の結果を判別できるようにする）
            "candidate_contexts": contexts[0] if contexts else None,
        }

    def validate_data(self, data: Any) -> bool:
        """Validate that provided data is parseable XBRL content.

        Returns True when the XML contains expected context elements.
        """
        try:
            root = data if isinstance(data, etree._Element) else self.parse_xml(data)
        except Exception:
            return False
        context_refs = root.xpath(".//*[@contextRef]")
        contexts = root.xpath(".//*[local-name() = 'context']")
        return len(context_refs) > 0 and len(contexts) > 0


__all__ = ["EdinetCashFlowStatementParser"]
