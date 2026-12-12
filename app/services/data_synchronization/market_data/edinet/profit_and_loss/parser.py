"""EDINET の XBRL から損益・キャッシュフローを抽出するパーサーモジュール.

当モジュールは XBRL を解析し、指定した年度キー（current, prior1..prior4）に
対応する損益計算書とキャッシュフロー計算書の主要値を抽出して辞書で返します。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from lxml import etree

from app.services.data_synchronization._core.parsers.base_parser import BaseParser
from app.services.data_synchronization._core.parsers.xml_parser_mixin import XMLParserMixin

# Module-level placeholder for external XBRL parser class; tests may monkeypatch this.
XbrlParser = None


class EdinetProfitAndLossParser(BaseParser, XMLParserMixin):
    """XBRL から損益・キャッシュフローを抽出するパーサー.

    現行年度（current）と過去4年（prior1..prior4）の計5年分を返します。
    実運用では XBRL の名前空間・要素名に合わせて XPath を調整してください。
    """

    # 年度キーを profit_and_loss と揃える（将来の拡張性のため）
    YEARS = ["current"]
    # YEARS = ["current", "prior1", "prior2", "prior3", "prior4"]

    # コンテキスト候補パターン（balance_sheet / profit_and_loss と互換性を持たせる）
    # 年次（CurrentYearDuration）＋四半期累計（CurrentQuarterDuration）。
    # 四半期報告書の PL は事業年度開始〜四半期末の累計（YTD）値が入る。
    # 半期報告書は CurrentQuarterDuration（第2四半期の累計＝上期累計）として入るため同一候補で拾える。
    # 年次書類にも四半期コンテキストは通常含まれないため、両方を候補にしても年次は従来どおり優先される。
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

    # XBRLタグの候補マッピング
    #
    # 優先順位（決定的）: 各指標のリストは上から順に試し、最初に値が取れた候補を採用する。
    # 会計基準は 日本基準（jppfs_cor）→ IFRS（jpigp_cor）→ 概要表（jpcrp_cor）の順。
    # 1社の書類で両方が立つことは実務上ないが、概要表は営業利益を持たず、
    # IFRS 企業でも概要表の売上高だけは出るため、財務諸表の要素を概要表より優先する。
    # 最終手段として、数値が取れた候補のうち最初の 1 つを返す（extract_numeric_from_xbrl）。
    #
    # 要素名は EDINET タクソノミ 2026-12-01（下の XSD パス）で実在を確認済み:
    #   jppfs_cor_2026-12-01.xsd / jpigp_cor_2026-12-01.xsd / jpcrp_cor_2026-12-01.xsd
    XBRL_TAGS = {
        "eps": [
            # 日本基準・IFRS 共通の概要表要素（表示は「1株当たり当期純利益」）
            "jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults",
            # IFRS 財務諸表の基本 EPS
            "jpigp_cor:BasicEarningsLossPerShareIFRS",
        ],
        # map to new semantic name `operating_income` (営業利益)
        "operating_income": [
            "jppfs_cor:OperatingIncome",
            "jpigp_cor:OperatingProfitLossIFRS",
        ],
        # 売上高（Net Sales）
        "net_sales": [
            # 日本基準
            "jppfs_cor:NetSales",
            # IFRS（売上収益）
            "jpigp_cor:RevenueIFRS",
            "jpigp_cor:NetSalesIFRS",
            # 概要表
            "jpcrp_cor:NetSalesSummaryOfBusinessResults",
            "jpcrp_cor:OperatingRevenue1SummaryOfBusinessResults",
            # 売上高を持たない業種（証券・保険・銀行など）の営業収益。
            # 銀行の経常収益（OrdinaryIncomeBNK）は売上とは別概念なので含めない。
            "jppfs_cor:OperatingRevenueSEC",
            "jppfs_cor:NetOperatingRevenueSEC",
            "jppfs_cor:OperatingRevenueELE",
            "jppfs_cor:OperatingRevenueFND",
            "jppfs_cor:OperatingRevenueINV",
            "jppfs_cor:OperatingRevenueIVT",
            "jppfs_cor:OperatingRevenueCMD",
            "jppfs_cor:OperatingRevenueCNA",
            "jppfs_cor:OperatingRevenueSPF",
            "jppfs_cor:OperatingIncomeINS",
            "jppfs_cor:GrossOperatingRevenue",
        ],
    }

    def parse_root(self, root: etree._Element, parsed_xbrl: Any) -> Dict[str, Any]:
        """パース済の lxml ルート要素と事前に作成された `parsed_xbrl` を受け取り年度別の損益辞書を返す.

        注意: `parsed_xbrl` は外部で一度だけ構築して渡すことを想定します。
        """
        # ファイルから実際に使用可能なコンテキストを抽出
        all_contexts = self._get_all_available_contexts(root)

        result: Dict[str, Any] = {}
        # 全5年分のデータを取得。balance_sheet と同様に、年キーに対応する
        # コンテキストが見つからなければ None を格納する形式に合わせる。
        for year_key in self.YEARS:
            year_contexts = self._get_contexts_for_year(year_key, all_contexts, root)
            if year_contexts:
                result[year_key] = self.parse_single_year(
                    parsed_xbrl, root, year_contexts, year_key
                )
            else:
                result[year_key] = None
        return result

    def validate_data(self, data: Any) -> bool:
        """データの妥当性を検証する（BaseParserの抽象メソッドの実装）."""
        if data is None:
            return False
        if isinstance(data, (str, Path)):
            # ファイルパスの場合、ファイルが存在するかチェック
            if isinstance(data, str):
                path = Path(data)
            else:
                path = data
            return path.exists() and path.is_file()
        elif isinstance(data, etree._Element):
            # lxml要素の場合は有効とみなす
            return True
        return False

    def _get_contexts_for_year(
        self, year_key: str, all_contexts: List[str], root: etree._Element
    ) -> List[str]:
        """特定年度で利用・マッチするコンテキスト群を連結優先・member除外で返す."""
        patterns = self.CONTEXT_PATTERNS.get(year_key, [])
        matched_contexts = []

        for pattern in patterns:
            for context in all_contexts:
                if pattern in context:
                    # Collect all contexts that contain the pattern (do not stop at first match)
                    matched_contexts.append(context)
                    # continue scanning other contexts to gather all relevant matches
        return self.select_contexts(matched_contexts, all_contexts, root)

    def parse_single_year(
        self,
        parsed_xbrl: Any,
        root: etree._Element,
        contexts: List[str],
        year_key: str,
    ) -> Dict[str, Any]:
        """指定年度（contexts）から損益関連の各項目を抽出して辞書で返す."""
        eps = self.extract_eps(parsed_xbrl, root, contexts)
        operating_income = self.extract_operating_income(parsed_xbrl, root, contexts)
        net_sales = self.extract_net_sales(parsed_xbrl, root, contexts)
        consolidation = self.determine_consolidation(root, contexts)
        period_end = self.get_period_end_date(root, contexts)

        # 正規化: period_end_date を常に含める（可能な限り date 型にする）
        period_end_date = None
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
            "eps": eps,
            "net_sales": net_sales,
            "operating_income": operating_income,
            "period_end": period_end,
            "period_end_date": period_end_date,
            "is_consolidated": consolidation,
            # 実際に優先使用したコンテキスト（連結厳密化の結果を判別できるようにする）
            "candidate_contexts": contexts[0] if contexts else None,
        }

    def extract_eps(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """EPS（1株当たり当期純利益）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(parsed_xbrl, self.XBRL_TAGS.get("eps", []), contexts)

    def extract_operating_income(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """営業利益（または営業活動によるキャッシュフロー等の近い指標）を抽出して返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("operating_income", []), contexts
        )

    def extract_net_sales(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """売上高（Net Sales）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("net_sales", []), contexts
        )


__all__ = ["EdinetProfitAndLossParser"]
