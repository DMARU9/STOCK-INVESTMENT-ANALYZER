"""EDINET の XBRL から貸借対照表を抽出するパーサーモジュール.

当モジュールは XBRL を解析し、指定した年度キー（current）に
対応する貸借対照表の主要値を抽出して辞書で返します。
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


class EdinetBalanceSheetParser(BaseParser, XMLParserMixin):
    """XBRL から貸借対照表を抽出するパーサー.

    現行年度（current）の1年分を返します。
    実運用では XBRL の名前空間・要素名に合わせて XPath を調整してください。
    """

    # 年度キーを balance_sheet に合わせる
    YEARS = ["current"]

    # XBRL インスタンス名前空間（context の期間判定に使用）
    _XBRLI_NS = "http://www.xbrl.org/2003/instance"

    # コンテキスト候補パターン（balance_sheet は Instant ベース）
    # 年次（CurrentYearInstant）＋四半期末（CurrentQuarterInstant）。
    # 半期報告書の BS も半期末の Instant として入るため同一候補で拾える。
    CONTEXT_PATTERNS = {
        "current": [
            "CurrentYearInstant",
            "CurrentYearInstant_ConsolidatedMember",
            "CurrentYearInstant_NonConsolidatedMember",
            "CurrentQuarterInstant",
            "CurrentQuarterInstant_ConsolidatedMember",
            "CurrentQuarterInstant_NonConsolidatedMember",
        ],
    }

    # XBRLタグの候補マッピング
    #
    # 優先順位（決定的）: 各指標のリストは上から順に試し、最初に値が取れた候補を採用する。
    # 日本基準（jppfs_cor）→ IFRS（jpigp_cor）→ 概要表（jpcrp_cor）の順。
    # 要素名は EDINET タクソノミ 2026-12-01 の
    # jppfs_cor_2026-12-01.xsd / jpigp_cor_2026-12-01.xsd / jpcrp_cor_2026-12-01.xsd で実在を確認済み。
    XBRL_TAGS = {
        "total_assets": [
            "jppfs_cor:Assets",
            "jpigp_cor:AssetsIFRS",
            "jpcrp_cor:TotalAssetsSummaryOfBusinessResults",
        ],
        "net_assets": [
            "jppfs_cor:NetAssets",
            "jpigp_cor:EquityIFRS",
            "jpcrp_cor:NetAssetsSummaryOfBusinessResults",
        ],
        "shareholders_equity": [
            "jppfs_cor:ShareholdersEquity",
            # IFRS には「株主資本」に対応する単一要素が無いため、
            # 親会社の所有者に帰属する持分を入れる
            "jpigp_cor:EquityAttributableToOwnersOfParentIFRS",
            "jpcrp_cor:ShareholdersEquitySummaryOfBusinessResults",
        ],
        "bps": [
            "jppfs_cor:NetAssetsPerShareSummary",
            "jpcrp_cor:NetAssetsPerShareSummaryOfBusinessResults",
        ],
        "equity_ratio": [
            "jppfs_cor:EquityToAssetRatio",
            "jpcrp_cor:EquityToAssetRatioSummaryOfBusinessResults",
        ],
        # 発行済株式数（期末）（PR13）。概要表要素を優先し、無い場合は
        # 財務諸表の TotalNumberOfIssuedShares にフォールバックする。
        # 「発行日現在」の株式数は対象外（混同回避のため含めない）。
        "shares_outstanding": [
            "jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults",
            "jppfs_cor:TotalNumberOfIssuedShares",
        ],
    }

    def parse_root(self, root: etree._Element, parsed_xbrl: Any) -> Dict[str, Any]:
        """パース済の lxml ルート要素と事前に作成された `parsed_xbrl` を受け取り年度別の貸借対照表辞書を返す.

        注意: `parsed_xbrl` は外部で一度だけ構築して渡すことを想定します。
        """
        # ファイルから実際に使用可能なコンテキストを抽出
        all_contexts = self._get_all_available_contexts(root)

        result: Dict[str, Any] = {}
        # 現行年度分のデータを取得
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
                    # Collect all contexts that contain the pattern
                    matched_contexts.append(context)
        return self.select_contexts(matched_contexts, all_contexts, root)

    def parse_single_year(
        self,
        parsed_xbrl: Any,
        root: etree._Element,
        contexts: List[str],
        year_key: str,
    ) -> Dict[str, Any]:
        """指定年度（contexts）から貸借対照表関連の各項目を抽出して辞書で返す."""
        total_assets = self.extract_total_assets(parsed_xbrl, root, contexts)
        net_assets = self.extract_net_assets(parsed_xbrl, root, contexts)
        shareholders_equity = self.extract_shareholders_equity(parsed_xbrl, root, contexts)
        bps = self.extract_bps(parsed_xbrl, root, contexts)
        equity_ratio = self.extract_equity_ratio(parsed_xbrl, root, contexts)
        shares_outstanding = self.extract_shares_outstanding(parsed_xbrl, root, contexts)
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
            "total_assets": total_assets,
            "net_assets": net_assets,
            "shareholders_equity": shareholders_equity,
            "bps": bps,
            "equity_ratio": equity_ratio,
            "shares_outstanding": (
                int(shares_outstanding) if shares_outstanding is not None else None
            ),
            "period_end": period_end,
            "period_end_date": period_end_date,
            "is_consolidated": consolidation,
            # 実際に優先使用したコンテキスト（連結厳密化の結果を判別できるようにする）
            "candidate_contexts": contexts[0] if contexts else None,
        }

    def extract_total_assets(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """総資産（Total Assets）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("total_assets", []), contexts
        )

    def extract_net_assets(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """純資産（Net Assets）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("net_assets", []), contexts
        )

    def extract_shareholders_equity(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """株主資本（Shareholders Equity）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("shareholders_equity", []), contexts
        )

    def extract_bps(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """BPS（1株当たり純資産）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(parsed_xbrl, self.XBRL_TAGS.get("bps", []), contexts)

    def extract_shares_outstanding(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """発行済株式数（期末）（Shares Outstanding）を抽出して返す。見つからなければ None を返す.

        実書類では jppfs_cor:TotalNumberOfIssuedShares が単体（NonConsolidatedMember）の
        Instant コンテキストにしか存在しないことがある。共通のコンテキスト選択は連結を
        優先するため単体コンテキストが候補から落ち、株式数だけが未入力になる。
        そのため株式数の抽出に限り、選択コンテキストで取得できない場合は
        NonConsolidatedMember の Instant コンテキストへフォールバックする。
        他項目の抽出挙動は変えない。

        フォールバック先は当期のコンテキストに限定する。過去期間
        （Prior1YearInstant 〜 Prior4YearInstant 等）の単体 Instant には
        4期前などの株式数が入っていることがあり、期間を区別しないと
        当期ではなく過去の値を返してしまう。
        """
        value = self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("shares_outstanding", []), contexts
        )
        if value is not None:
            return value

        standalone_contexts = [
            ctx
            for ctx in self._get_all_available_contexts(root)
            if ctx not in contexts
            and self._context_is_standalone(ctx, root)
            and self._context_is_instant(root, ctx)
            and self._context_is_current_period(ctx)
        ]
        if not standalone_contexts:
            return None
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("shares_outstanding", []), standalone_contexts
        )

    def _context_is_instant(self, root: etree._Element, context_id: str) -> bool:
        """コンテキストが Instant（時点）期間を持つか判定する."""
        for node in root.iter(f"{{{self._XBRLI_NS}}}context"):
            if node.get("id") != context_id:
                continue
            for elem in node.iter():
                if isinstance(elem.tag, str) and elem.tag == f"{{{self._XBRLI_NS}}}instant":
                    return True
            return False
        return False

    # 過去期間を示すコンテキストのマーカー（Prior1Year 〜 Prior4Year 等）。
    # 当期（CurrentYear / CurrentQuarter）はこれらに一致しない。
    _PRIOR_PERIOD_MARKERS = ("Prior", "Previous", "Last")

    def _context_is_current_period(self, context_id: str) -> bool:
        """コンテキストが当期（CurrentYear/CurrentQuarter 系）か判定する.

        過去期間（Prior1Year〜Prior4Year 等）や判定不能なコンテキストは False。
        発行済株式数のフォールバックで、4期前などの株式数を拾わないための限定。
        """
        if any(marker in context_id for marker in self._PRIOR_PERIOD_MARKERS):
            return False
        return "Current" in context_id

    def extract_equity_ratio(
        self, parsed_xbrl: Any, root: etree._Element, contexts: List[str]
    ) -> Optional[float]:
        """自己資本比率（Equity to Asset Ratio）を抽出して返す。見つからなければ None を返す."""
        return self.extract_numeric_from_xbrl(
            parsed_xbrl, self.XBRL_TAGS.get("equity_ratio", []), contexts
        )


__all__ = ["EdinetBalanceSheetParser"]
