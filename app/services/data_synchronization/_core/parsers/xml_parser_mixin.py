"""XML/XBRL 解析ユーティリティ.

`XMLParserMixin` は `lxml` を利用した共通パーシング/抽出メソッドを提供します.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from lxml import etree


class XMLParserMixin:
    """XML/XBRL解析で共通に使うユーティリティを提供するMixin.

    `lxml` を使ってパースとテキスト抽出を行います.
    """

    @staticmethod
    def parse_xml(file_path: str) -> etree._Element:
        """ファイルをパースしてルート要素を返す.

        Args:
            file_path: XML/XBRL ファイルパス

        Returns:
            lxml のルート要素
        """
        parser = etree.XMLParser(recover=True, ns_clean=True)
        with open(file_path, "rb") as fh:
            tree = etree.parse(fh, parser=parser)
        return tree.getroot()

    @staticmethod
    def extract_text(
        element: etree._Element,
        xpath: str,
        namespaces: Optional[Dict[str, str]] = None,
    ) -> List[str]:
        """XPath で要素を抽出してテキストを返す.

        Args:
            element: 検索対象のルート要素
            xpath: XPath 式
            namespaces: 名前空間辞書

        Returns:
            マッチした要素のテキスト一覧（空文字は除外）
        """
        nodes = element.xpath(xpath, namespaces=namespaces)
        texts: List[str] = []
        for n in nodes:
            if isinstance(n, etree._ElementUnicodeResult) or isinstance(n, str):
                text = str(n).strip()
            elif isinstance(n, etree._Element):
                text = (n.text or "").strip()
            else:
                text = str(n).strip()
            if text:
                texts.append(text)
        return texts

    # --- context 選択（連結/個別の厳密化） ---
    # 連結財務諸表の無印コンテキストは member を持たない。個別（NonConsolidatedMember）・
    # セグメント等は member（explicitMember/typedMember）を持つ。
    _MEMBER_MARKERS = ("Member", "Axis")

    # XBRL の context 定義（xbrli:context）から member を判定するための名前空間
    _XBRLI_NS = "http://www.xbrl.org/2003/instance"
    _XBRLDI_NS = "http://xbrl.org/2006/xbrldi"

    def _context_has_member(self, context_id: str, root: Optional[etree._Element] = None) -> bool:
        """コンテキストが member（個別・セグメント等）を持つか判定する.

        実 EDINET の context ID は `jppfs_cor_CurrentYearDuration` のように
        連結/個別を名前で示さないため、root が与えられた場合は context 定義の
        explicitMember / typedMember も参照する。
        """
        if any(marker in context_id for marker in self._MEMBER_MARKERS):
            return True
        return bool(root is not None and self._context_definition_members(root, context_id))

    def _context_definition_members(self, root: etree._Element, context_id: str) -> List[str]:
        """context 定義内の explicitMember/typedMember の内容を返す（無ければ空）."""
        members: List[str] = []
        for node in root.iter(f"{{{self._XBRLI_NS}}}context"):
            if node.get("id") != context_id:
                continue
            for elem in node.iter():
                if not isinstance(elem.tag, str):
                    continue
                if elem.tag in (
                    f"{{{self._XBRLDI_NS}}}explicitMember",
                    f"{{{self._XBRLDI_NS}}}typedMember",
                ):
                    members.append((elem.text or "").strip())
        return members

    def _context_is_standalone(
        self, context_id: str, root: Optional[etree._Element] = None
    ) -> bool:
        """個別（NonConsolidated）コンテキストか判定する."""
        if "NonConsolidated" in context_id:
            return True
        return (
            any(
                "NonConsolidated" in member
                for member in self._context_definition_members(root, context_id)
            )
            if root is not None
            else False
        )

    def _context_is_consolidated_member(
        self, context_id: str, root: Optional[etree._Element] = None
    ) -> bool:
        """連結を示す member（ConsolidatedMember 等）を持つか判定する."""
        if "Consolidated" in context_id:
            return True
        return (
            any(
                "Consolidated" in member
                for member in self._context_definition_members(root, context_id)
            )
            if root is not None
            else False
        )

    def _get_all_available_contexts(self, root: etree._Element) -> List[str]:
        """XBRL ルート要素から利用可能な contextRef を決定的な順序で抽出して返す.

        従来は `set` 由来で順序が不定だったため、文書中の出現順（重複除去）で返す。
        """
        context_refs: List[str] = []
        for elem in root.xpath(".//*[@contextRef]"):
            ref = elem.get("contextRef")
            if ref and ref not in context_refs:
                context_refs.append(ref)
        return context_refs

    def select_contexts(
        self,
        matched_contexts: List[str],
        all_contexts: Optional[List[str]] = None,
        root: Optional[etree._Element] = None,
    ) -> List[str]:
        """パターン一致した候補を連結優先・member除外で厳密化した順序付きリストを返す.

        選定ルール（決定的）:
        1. 無印（memberなし・連結）コンテキストがあれば、それだけを返す
        2. 無ければ個別（NonConsolidated）コンテキストを返す（単体のみ提出の企業）
        3. 無ければ連結を示す member 付きコンテキスト（例: ConsolidatedMember）を返す
        4. それも無ければその他 member 付き（セグメント等）を返す

        さらに期間軸（CurrentYear/Prior1Year...）が異なるコンテキストは、
        `matched_contexts` の先頭要素と同じ期間軸を持つものに限定する。
        root を渡すと、context ID に現れない member も context 定義から判定する。
        """
        ordered: List[str] = []
        for ctx in matched_contexts:
            if ctx not in ordered:
                ordered.append(ctx)
        if not ordered:
            return []

        # 先頭候補の期間軸（CurrentYear / Prior1Year など）に揃える
        first = ordered[0]
        for marker in (
            "CurrentYear",
            "CurrentQuarter",
            "Prior1Year",
            "Prior2Year",
            "Prior3Year",
            "Prior4Year",
        ):
            if marker in first:
                ordered = [c for c in ordered if marker in c]
                break

        memberless = [c for c in ordered if not self._context_has_member(c, root)]
        if memberless:
            return memberless

        standalone = [c for c in ordered if self._context_is_standalone(c, root)]
        if standalone:
            return standalone

        consolidated_member = [
            c
            for c in ordered
            if self._context_is_consolidated_member(c, root) and self._context_has_member(c, root)
        ]
        if consolidated_member:
            return consolidated_member

        # セグメント等しか無い場合の最後の手段（member付き）
        return ordered

    # 連結財務諸表の作成有無を示す DEI 要素（local name で照合）
    _DEI_CONSOLIDATED_FLAG = "WhetherConsolidatedFinancialStatementsArePreparedDEI"

    @classmethod
    def _dei_reports_no_consolidated(cls, root: etree._Element) -> bool:
        """DEI が「連結財務諸表を作成していない」と示す場合は True."""
        for elem in root.iter():
            tag = elem.tag
            if not isinstance(tag, str) or not tag.endswith(cls._DEI_CONSOLIDATED_FLAG):
                continue
            value = (elem.text or "").strip()
            if value in {"無", "false", "False", "0"}:
                return True
        return False

    def determine_consolidation(self, root: etree._Element, contexts: List[str]) -> Optional[bool]:
        """与えられたコンテキストから連結/非連結を判定して True/False/None を返す共通実装.

        NonConsolidated は連結とみなさない。無印コンテキスト（memberなし）は
        通常は連結財務諸表を表すが、DEI が連結財務諸表の非作成を示す企業
        （単体のみ提出）では単体値とみなして False を返す。
        """
        has_memberless = False
        has_standalone = False
        has_consolidated_member = False
        for ctx in contexts:
            if self._context_is_standalone(ctx, root):
                has_standalone = True
            elif self._context_has_member(ctx, root):
                if self._context_is_consolidated_member(ctx, root):
                    has_consolidated_member = True
            else:
                has_memberless = True

        if has_consolidated_member:
            return True
        if has_memberless:
            return not self._dei_reports_no_consolidated(root)
        if has_standalone:
            return False
        return None

    def get_period_end_date(self, root: etree._Element, contexts: List[str]) -> Optional[date]:
        """コンテキストから期間終了日を抽出する共通実装.

        - まず `xbrli:endDate` (duration ベース) を試みる。
        - 見つからなければ `instant`（balance_sheet の形式）を試行する。
        - 最後にドキュメント内の最初の `instant` をフォールバックとして使う。
        """
        # duration ベースの endDate を優先して探す
        for context_ref in contexts:
            try:
                xpath_query = f"//xbrli:context[@id='{context_ref}']//xbrli:endDate"
                elements = root.xpath(
                    xpath_query, namespaces={"xbrli": "http://www.xbrl.org/2003/instance"}
                )
                if elements:
                    date_text = elements[0].text
                    if date_text:
                        return datetime.strptime(date_text, "%Y-%m-%d").date()
            except Exception:
                continue

        # instant ベースでコンテキストから探す（balance_sheet と同様）
        for ctx_id in contexts:
            try:
                context_xpath = f".//*[local-name() = 'context'][@id = '{ctx_id}']"
                context_nodes = root.xpath(context_xpath)
                if not context_nodes:
                    continue

                instant_nodes = context_nodes[0].xpath(".//*[local-name() = 'instant']")
                if instant_nodes and instant_nodes[0].text:
                    date_str = instant_nodes[0].text.strip()
                    try:
                        dt = datetime.fromisoformat(date_str)
                        return dt.date()
                    except Exception:
                        try:
                            dt = datetime.strptime(date_str, "%Y-%m-%d")
                            return dt.date()
                        except Exception:
                            pass
            except Exception:
                continue

        # ドキュメント全体の最初の instant をフォールバックとして使用
        instant_nodes = root.xpath(".//*[local-name() = 'instant']")
        if instant_nodes and instant_nodes[0].text:
            date_str = instant_nodes[0].text.strip()
            try:
                dt = datetime.fromisoformat(date_str)
                return dt.date()
            except Exception:
                try:
                    dt = datetime.strptime(date_str, "%Y-%m-%d")
                    return dt.date()
                except Exception:
                    pass

        return None

    def extract_numeric_from_xbrl(
        self, parsed_xbrl: Any, tag_candidates: List[str], contexts: List[str]
    ) -> Optional[float]:
        """単純な数値抽出ユーティリティ.

        `parsed_xbrl.get_data_by_context_ref(tag, ctx)` を試し、取得値を float に変換して返す。
        フォールバックの複雑な探索は行わない。
        """
        for tag in tag_candidates:
            for ctx in contexts:
                try:
                    data = parsed_xbrl.get_data_by_context_ref(tag, ctx)
                    if not data:
                        continue
                    candidate = data
                    if isinstance(data, (list, tuple)) and data:
                        candidate = data[0]

                    val = None
                    if hasattr(candidate, "get_value"):
                        val = candidate.get_value()
                    elif hasattr(candidate, "value"):
                        val = candidate.value
                    elif hasattr(candidate, "text"):
                        val = candidate.text

                    if val is not None:
                        try:
                            return float(str(val).replace(",", ""))
                        except Exception:
                            continue
                except Exception:
                    continue
        return None
