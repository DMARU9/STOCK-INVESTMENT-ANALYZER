"""決算短信サマリー XBRL（Inline XBRL）からの抽出器.

JPX 恒久アーカイブの決算短信 ZIP 内 ``XBRLData/Summary/*-ixbrl.htm`` を読み、
連結/単体・実績・財政・予想・株式数を ``ExtractedSummary`` に変換します。

設計上の要点:
- 概念は local name で比較します（名前空間URIの年版差を吸収するため）。
- コンテキストの次元で連結/単体・実績/予想・配当期間を判別します。
  - ConsolidatedNonconsolidatedAxis: ConsolidatedMember / NonConsolidatedMember
  - ResultForecastAxis: ResultMember / ForecastMember（レンジの上限/下限は除外）
  - AnnualDividendPaymentScheduleAxis: 1Q/2Q/3Q/期末/通期
- 金額は ``scale`` を適用して円に正規化し、``sign="-"`` を負号として適用します。
- 抽出できない概念・期間は欠損として数えます（黙って落としません）。
  ``ExtractionResult.missing_fields`` に欠損した項目名の一覧と件数を保持します。
- 会計基準は XBRL に直接の軸が無いため、IFRS 専用概念
  （``SalesIFRS`` 等）の有無で判定します。US-GAAP は本基盤では検出せず
  J-GAAP になります（US-GAAP 概念で提出された場合は別途確認が必要です）。
- 訂正 ZIP（数値データ訂正）には Summary が無い場合があります。
  その場合は ``ExtractionError`` を上げ、呼び出し側が欠損として集計します。
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from typing import Optional
from xml.etree import ElementTree as ET

from app.models.market_data.disclosure.earnings_summary_snapshot import (
    EXTRACT_VERSION,
    QUARTER_1Q,
    QUARTER_2Q,
    QUARTER_3Q,
    QUARTER_FY,
    STANDARD_IFRS,
    STANDARD_J_GAAP,
)

# ZIP bomb 対策の上限（展開後合計）。
MAX_TOTAL_UNCOMPRESSED = 20 * 1024 * 1024
MAX_MEMBER_UNCOMPRESSED = 10 * 1024 * 1024

CONSOLIDATED_AXIS = "ConsolidatedNonconsolidatedAxis"
RESULT_FORECAST_AXIS = "ResultForecastAxis"
DIVIDEND_SCHEDULE_AXIS = "AnnualDividendPaymentScheduleAxis"

MEMBER_CONSOLIDATED = "ConsolidatedMember"
MEMBER_NON_CONSOLIDATED = "NonConsolidatedMember"
MEMBER_RESULT = "ResultMember"
MEMBER_FORECAST = "ForecastMember"

# IFRS 専用概念（会計基準判定用。いずれか1つでもあれば IFRS）。
# 以下の概念名は実 XBRL（G-ハイブリッドテク4260 IFRS本決算）で確認済みです。
IFRS_CONCEPT_MARKERS = frozenset(
    {
        "SalesIFRS",
        "RevenueIFRS",
        "OperatingIncomeIFRS",
        "ProfitBeforeTaxIFRS",
        "ProfitIFRS",
        "ProfitAttributableToOwnersOfParentIFRS",
        "BasicEarningsPerShareIFRS",
        "DilutedEarningsPerShareIFRS",
        "TotalAssetsIFRS",
        "TotalEquityIFRS",
        "EquityAttributableToOwnersOfParentIFRS",
        "EquityAttributableToOwnersOfParentPerShareIFRS",
        "CashAndCashEquivalentsAtEndOfPeriodIFRS",
    }
)

# J-GAAP / IFRS の同義マッピング（概念名 -> 論理項目）。
# IFRS 側の概念名は実 XBRL（4260）で確認済みです。
SALES_CONCEPTS = ("NetSales", "SalesIFRS", "RevenueIFRS")
OPERATING_INCOME_CONCEPTS = ("OperatingIncome", "OperatingIncomeIFRS")
ORDINARY_INCOME_CONCEPTS = ("OrdinaryIncome",)
NET_INCOME_CONS_CONCEPTS = (
    "ProfitAttributableToOwnersOfParent",
    "ProfitAttributableToOwnersOfParentIFRS",
)
NET_INCOME_NON_CONS_CONCEPTS = ("NetIncome", "ProfitIFRS")
EPS_CONCEPTS = (
    "NetIncomePerShare",
    "BasicEarningsPerShareIFRS",
    "EarningsPerShareIFRS",
)
TOTAL_ASSETS_CONCEPTS = ("TotalAssets", "TotalAssetsIFRS")
OWNERS_EQUITY_CONCEPTS = (
    "OwnersEquity",
    "EquityAttributableToOwnersOfParentIFRS",
)
BPS_CONCEPTS = (
    "NetAssetsPerShare",
    "EquityAttributableToOwnersOfParentPerShareIFRS",
)
CASH_CONCEPTS = (
    "CashAndEquivalentsEndOfPeriod",
    "CashAndCashEquivalentsAtEndOfPeriodIFRS",
)
# IFRS の自己資本比率は EquityAttributableToOwnersOfParentToTotalAssetsRatioIFRS
# （親会社所有者帰属持分比率）。J-GAAP は CapitalAdequacyRatio。
CAPITAL_RATIO_CONCEPTS = (
    "CapitalAdequacyRatio",
    "EquityAttributableToOwnersOfParentToTotalAssetsRatioIFRS",
)
# 株式数は連結短信でも単体次元（NonConsolidatedMember）で提出されます
# （会社全体の株式数であり連結/単体の区別が無いため）。
ISSUED_SHARES_CONCEPTS = (
    "NumberOfIssuedAndOutstandingSharesAtTheEndOfFiscalYearIncludingTreasuryStock",
)
TREASURY_SHARES_CONCEPTS = ("NumberOfTreasuryStockAtTheEndOfFiscalYear",)

VECTOR_FIELDS = (
    "net_sales",
    "operating_income",
    "ordinary_income",
    "net_income",
    "earnings_per_share",
    "total_assets",
    "owners_equity",
    "capital_adequacy_ratio",
    "net_assets_per_share",
    "cash_and_equivalents",
    "forecast_net_sales",
    "forecast_operating_income",
    "forecast_net_income",
    "forecast_earnings_per_share",
    "forecast_2q_net_sales",
    "forecast_2q_operating_income",
    "forecast_2q_net_income",
    "forecast_2q_earnings_per_share",
    "forecast_dividend_interim",
    "forecast_dividend_year_end",
    "issued_shares",
    "treasury_shares",
)


class ExtractionError(RuntimeError):
    """XBRL の取得・解析に失敗したことを表す例外（欠損として集計されます）."""


@dataclass
class ExtractedSummary:
    """決算短信サマリーから抽出された1銘柄分のスナップショット値."""

    fiscal_year_end: Optional[date] = None
    quarter: str = ""
    consolidated: bool = True
    accounting_standard: str = STANDARD_J_GAAP
    net_sales: Optional[int] = None
    operating_income: Optional[int] = None
    ordinary_income: Optional[int] = None
    net_income: Optional[int] = None
    earnings_per_share: Optional[float] = None
    total_assets: Optional[int] = None
    owners_equity: Optional[int] = None
    capital_adequacy_ratio: Optional[float] = None
    net_assets_per_share: Optional[float] = None
    cash_and_equivalents: Optional[int] = None
    forecast_net_sales: Optional[int] = None
    forecast_operating_income: Optional[int] = None
    forecast_net_income: Optional[int] = None
    forecast_earnings_per_share: Optional[float] = None
    forecast_2q_net_sales: Optional[int] = None
    forecast_2q_operating_income: Optional[int] = None
    forecast_2q_net_income: Optional[int] = None
    forecast_2q_earnings_per_share: Optional[float] = None
    forecast_dividend_interim: Optional[float] = None
    forecast_dividend_year_end: Optional[float] = None
    issued_shares: Optional[int] = None
    treasury_shares: Optional[int] = None
    source_document: Optional[str] = None


@dataclass
class ExtractionResult:
    """抽出結果。欠損した項目を明示的に数えます."""

    summary: Optional[ExtractedSummary] = None
    missing_fields: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """抽出が成功したかどうか（Summary が存在し fatal error が無いこと）."""
        return self.summary is not None and self.error is None

    @property
    def missing_count(self) -> int:
        """欠損項目の件数."""
        return len(self.missing_fields)


@dataclass(frozen=True)
class _Context:
    """XBRL コンテキストの次元情報."""

    dims: dict[str, str]
    instant: Optional[str] = None


def _local(name: str) -> str:
    """``{namespace}local`` / ``prefix:local`` の local 部分を返します."""
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _is_nil(elem: ET.Element) -> bool:
    """xsi:nil="true" かどうか."""
    for key, value in elem.attrib.items():
        if _local(key) == "nil" and value.strip().lower() == "true":
            return True
    return False


def _parse_number(elem: ET.Element, *, integer: bool) -> Optional[float]:
    """Inline XBRL 数値 fact を scale/sign 込みで float 化します.

    nil・空テキストの場合は None を返します（欠損）。
    """
    if _is_nil(elem):
        return None
    text = "".join(elem.itertext()).strip()
    if not text:
        return None
    cleaned = text.replace(",", "").replace("，", "").strip()
    # 表示上の負号（▲ や () 等）は通常 sign 属性で表現されますが、
    # テキスト側に残っている場合にも対応します。
    negative_text = False
    if cleaned.startswith("▲") or cleaned.startswith("△"):
        negative_text = True
        cleaned = cleaned[1:].strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative_text = True
        cleaned = cleaned[1:-1].strip()
    try:
        value = float(cleaned)
    except ValueError:
        return None
    scale_raw = elem.get("scale")
    if scale_raw is not None:
        try:
            scale = int(scale_raw)
        except ValueError:
            scale = 0
        if scale:
            value = value * (10**scale)
    if elem.get("sign") == "-" or negative_text:
        value = -abs(value)
    return value


def _parse_int_value(elem: ET.Element) -> Optional[int]:
    """金額・株式数を int（円／株）として返します."""
    value = _parse_number(elem, integer=True)
    if value is None:
        return None
    return int(round(value))


def _parse_float_value(elem: ET.Element) -> Optional[float]:
    """EPS・BPS・比率・配当を float として返します."""
    return _parse_number(elem, integer=False)


def _parse_date(text: str) -> Optional[date]:
    """YYYY-MM-DD 形式を date に変換します（失敗時は None）."""
    text = text.strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _load_summary_ixbrl(zip_bytes: bytes) -> tuple[str, ET.Element]:
    """決算短信 ZIP から Summary の Inline XBRL を読み込みます.

    Returns:
        (ZIP 内文書名, ルート要素)

    Raises:
        ExtractionError: ZIP が壊れている／Summary が存在しない場合
    """
    try:
        archive = zipfile.ZipFile(BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ExtractionError(f"Invalid ZIP archive: {exc}") from exc
    total = sum(info.file_size for info in archive.infolist())
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise ExtractionError(f"XBRL ZIP too large after expansion: {total} bytes")
    summary_names = [
        name
        for name in archive.namelist()
        if name.lower().endswith("-ixbrl.htm") and "summary" in name.lower()
    ]
    if not summary_names:
        raise ExtractionError("Summary Inline XBRL not found in archive")
    # Summary は通常1件のみ。複数ある場合は先頭を採用します。
    name = sorted(summary_names)[0]
    info = archive.getinfo(name)
    if info.file_size > MAX_MEMBER_UNCOMPRESSED:
        raise ExtractionError(f"Summary document too large: {info.file_size} bytes")
    data = archive.read(name)
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except ET.ParseError as exc:
        raise ExtractionError(f"Failed to parse Inline XBRL: {exc}") from exc
    return name, root


def _collect_contexts(root: ET.Element) -> dict[str, _Context]:
    """contextId -> 次元マップを構築します."""
    contexts: dict[str, _Context] = {}
    for elem in root.iter():
        if _local(elem.tag) != "context":
            continue
        cid = elem.get("id")
        if not cid:
            continue
        dims: dict[str, str] = {}
        instant: Optional[str] = None
        for child in elem.iter():
            local = _local(child.tag)
            if local in ("explicitMember", "typedMember"):
                dim = child.get("dimension")
                if dim:
                    dims[_local(dim)] = _local("".join(child.itertext()).strip())
            elif local == "instant":
                instant = "".join(child.itertext()).strip() or None
        contexts[cid] = _Context(dims=dims, instant=instant)
    return contexts


def _collect_facts(
    root: ET.Element, contexts: dict[str, _Context]
) -> dict[tuple[str, str], ET.Element]:
    """(概念local名, contextRef) -> fact要素 の辞書を作ります.

    同一キーで重複する場合は最初に見つかったものを保持します。
    """
    facts: dict[tuple[str, str], ET.Element] = {}
    for elem in root.iter():
        if _local(elem.tag) != "nonFraction":
            continue
        name = elem.get("name") or ""
        ref = elem.get("contextRef") or ""
        if not name or not ref:
            continue
        key = (_local(name), ref)
        if key not in facts:
            facts[key] = elem
    return facts


def _find_fact(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    result_forecast: str,
    dividend_member: Optional[str] = None,
    require_instant: bool = False,
) -> Optional[ET.Element]:
    """条件に合う fact を探します.

    Args:
        concepts: 候補概念 local 名（優先順）
        consolidated: 連結(True)／単体(False)
        result_forecast: ResultMember / ForecastMember
        dividend_member: 配当期間メンバを指定する場合のみ一致を要求します
        require_instant: 時点（instant）コンテキストのみを対象にします
    """
    want_member = MEMBER_CONSOLIDATED if consolidated else MEMBER_NON_CONSOLIDATED
    for concept in concepts:
        for (fact_concept, ref), elem in facts.items():
            if fact_concept != concept:
                continue
            ctx = contexts.get(ref)
            if ctx is None:
                continue
            dims = ctx.dims
            if dims.get(CONSOLIDATED_AXIS) != want_member:
                continue
            if dims.get(RESULT_FORECAST_AXIS) != result_forecast:
                continue
            if dividend_member is not None:
                if dims.get(DIVIDEND_SCHEDULE_AXIS) != dividend_member:
                    continue
            if require_instant and ctx.instant is None:
                continue
            # nil は「値なし」として扱い、次の候補を探します。
            if _is_nil(elem):
                continue
            if not "".join(elem.itertext()).strip():
                continue
            return elem
    return None


def _find_text_fact(root: ET.Element, contexts: dict[str, _Context], concept: str) -> Optional[str]:
    """nonNumeric テキスト fact（例: FiscalYearEnd）を探します."""
    for elem in root.iter():
        if _local(elem.tag) != "nonNumeric":
            continue
        if _local(elem.get("name") or "") != concept:
            continue
        if _is_nil(elem):
            continue
        text = "".join(elem.itertext()).strip()
        if text:
            return text
    return None


def _has_concept(facts: dict[tuple[str, str], ET.Element], concepts: frozenset[str]) -> bool:
    """指定概念が1つでも存在するか."""
    return any(concept in concepts for concept, _ref in facts)


def _determine_quarter(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    root: ET.Element,
) -> str:
    """quarter（1Q/2Q/3Q/FY）を判定します.

    QuarterlyPeriod concept があればそれを優先し、なければ
    コンテキストID（CurrentAccumulatedQn / CurrentQuarterQn）から推測します。
    """
    # QuarterlyPeriod（quarterly の短信のみ存在。FY では nil の場合がある）
    for (concept, ref), elem in facts.items():
        if concept != "QuarterlyPeriod":
            continue
        if _is_nil(elem):
            continue
        text = "".join(elem.itertext()).strip()
        if text in ("1", "2", "3"):
            return {1: QUARTER_1Q, 2: QUARTER_2Q, 3: QUARTER_3Q}[int(text)]
        if text:
            try:
                period = int(float(text))
            except ValueError:
                continue
            if period in (1, 2, 3):
                return {1: QUARTER_1Q, 2: QUARTER_2Q, 3: QUARTER_3Q}[period]
    # コンテキストID からの推測（FY は CurrentYear* のみ）
    text_ids = " ".join(contexts.keys())
    if "AccumulatedQ1" in text_ids or "CurrentQuarterQ1" in text_ids:
        return QUARTER_1Q
    if "AccumulatedQ2" in text_ids or "CurrentQuarterQ2" in text_ids:
        return QUARTER_2Q
    if "AccumulatedQ3" in text_ids or "CurrentQuarterQ3" in text_ids:
        return QUARTER_3Q
    return QUARTER_FY


def _pick_int(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    result_forecast: str,
    require_instant: bool = False,
) -> Optional[int]:
    elem = _find_fact(
        facts,
        contexts,
        concepts,
        consolidated=consolidated,
        result_forecast=result_forecast,
        require_instant=require_instant,
    )
    if elem is None:
        return None
    return _parse_int_value(elem)


def _pick_float(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    result_forecast: str,
    require_instant: bool = False,
) -> Optional[float]:
    elem = _find_fact(
        facts,
        contexts,
        concepts,
        consolidated=consolidated,
        result_forecast=result_forecast,
        require_instant=require_instant,
    )
    if elem is None:
        return None
    return _parse_float_value(elem)


def _pick_dividend(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    *,
    member: str,
) -> Optional[float]:
    """配当予想（単体次元・Forecast・指定期間）を取得します."""
    elem = _find_fact(
        facts,
        contexts,
        ("DividendPerShare",),
        consolidated=False,
        result_forecast=MEMBER_FORECAST,
        dividend_member=member,
    )
    if elem is None:
        return None
    return _parse_float_value(elem)


def extract_summary_from_ixbrl(
    ixbrl_bytes: bytes, *, source_document: Optional[str] = None
) -> ExtractionResult:
    """Inline XBRL バイト列から短信サマリーを抽出します.

    Args:
        ixbrl_bytes: Summary Inline XBRL のバイト列
        source_document: 抽出元文書名（記録用）

    Returns:
        ExtractionResult（欠損項目を missing_fields に保持）
    """
    try:
        root = ET.fromstring(ixbrl_bytes.decode("utf-8-sig"))
    except ET.ParseError as exc:
        return ExtractionResult(error=f"Failed to parse Inline XBRL: {exc}")
    return _extract_from_root(root, source_document=source_document)


def extract_summary_from_zip(zip_bytes: bytes) -> ExtractionResult:
    """決算短信 ZIP バイト列から短信サマリーを抽出します.

    Summary が無い ZIP（数値データ訂正等）は error を返します
    （呼び出し側は欠損として集計します）。

    Args:
        zip_bytes: 取得した XBRL ZIP のバイト列

    Returns:
        ExtractionResult
    """
    if not zip_bytes:
        return ExtractionResult(error="Empty XBRL archive")
    # ZIP ではなく単体 Inline XBRL / XBRL の場合も受け付けます。
    head = zip_bytes[:2]
    if head != b"PK":
        return extract_summary_from_ixbrl(zip_bytes)
    try:
        document_name, root = _load_summary_ixbrl(zip_bytes)
    except ExtractionError as exc:
        return ExtractionResult(error=str(exc))
    return _extract_from_root(root, source_document=document_name)


def _extract_from_root(
    root: ET.Element, *, source_document: Optional[str] = None
) -> ExtractionResult:
    """パース済みルートから抽出します（内部用）."""
    contexts = _collect_contexts(root)
    facts = _collect_facts(root, contexts)

    # 連結/単体: ConsolidatedMember の実績 fact があれば連結を優先します。
    has_consolidated = (
        _find_fact(
            facts,
            contexts,
            SALES_CONCEPTS + OPERATING_INCOME_CONCEPTS,
            consolidated=True,
            result_forecast=MEMBER_RESULT,
        )
        is not None
    )
    has_non_consolidated = (
        _find_fact(
            facts,
            contexts,
            SALES_CONCEPTS + OPERATING_INCOME_CONCEPTS,
            consolidated=False,
            result_forecast=MEMBER_RESULT,
        )
        is not None
    )
    if has_consolidated:
        consolidated = True
    elif has_non_consolidated:
        consolidated = False
    else:
        return ExtractionResult(error="No consolidated or non-consolidated financial facts found")

    is_ifrs = _has_concept(facts, IFRS_CONCEPT_MARKERS)
    accounting_standard = STANDARD_IFRS if is_ifrs else STANDARD_J_GAAP

    quarter = _determine_quarter(facts, contexts, root)
    fiscal_year_end_text = _find_text_fact(root, contexts, "FiscalYearEnd")
    fiscal_year_end = _parse_date(fiscal_year_end_text) if fiscal_year_end_text else None

    # 純利益の概念は連結/単体で異なります。
    if consolidated:
        net_income_concepts = NET_INCOME_CONS_CONCEPTS
    else:
        net_income_concepts = NET_INCOME_NON_CONS_CONCEPTS

    summary = ExtractedSummary(
        fiscal_year_end=fiscal_year_end,
        quarter=quarter,
        consolidated=consolidated,
        accounting_standard=accounting_standard,
        source_document=source_document,
    )

    # 実績（累計期間 Result）
    summary.net_sales = _pick_int(
        facts,
        contexts,
        SALES_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
    )
    summary.operating_income = _pick_int(
        facts,
        contexts,
        OPERATING_INCOME_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
    )
    summary.ordinary_income = _pick_int(
        facts,
        contexts,
        ORDINARY_INCOME_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
    )
    summary.net_income = _pick_int(
        facts,
        contexts,
        net_income_concepts,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
    )
    summary.earnings_per_share = _pick_float(
        facts,
        contexts,
        EPS_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
    )

    # 財政状態（時点 Result）
    summary.total_assets = _pick_int(
        facts,
        contexts,
        TOTAL_ASSETS_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )
    summary.owners_equity = _pick_int(
        facts,
        contexts,
        OWNERS_EQUITY_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )
    summary.capital_adequacy_ratio = _pick_float(
        facts,
        contexts,
        CAPITAL_RATIO_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )
    summary.net_assets_per_share = _pick_float(
        facts,
        contexts,
        BPS_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )
    summary.cash_and_equivalents = _pick_int(
        facts,
        contexts,
        CASH_CONCEPTS,
        consolidated=consolidated,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )

    # 次期通期予想は、短信の種類により期間次元が異なります。
    # FY短信: NextYearDuration_*_ForecastMember / 2Q短信: CurrentYearDuration_*_ForecastMember
    # 両方を試し、値が得られた方を採用します（主に次期通期予想）。
    for concepts, attr, is_float in (
        (SALES_CONCEPTS, "forecast_net_sales", False),
        (OPERATING_INCOME_CONCEPTS, "forecast_operating_income", False),
        (net_income_concepts, "forecast_net_income", False),
        (EPS_CONCEPTS, "forecast_earnings_per_share", True),
    ):
        value = (
            _pick_int(
                facts,
                contexts,
                concepts,
                consolidated=consolidated,
                result_forecast=MEMBER_FORECAST,
            )
            if not is_float
            else _pick_float(
                facts,
                contexts,
                concepts,
                consolidated=consolidated,
                result_forecast=MEMBER_FORECAST,
            )
        )
        if value is not None:
            setattr(summary, attr, value)

    # 2Q累計予想は 2Q短信でのみ存在し、通期予想とは別軸です。
    # 2Q短信では通期予想と2Q累計予想が同一 Forecast 次元に混在するため、
    # 区別は「期の短信種別」で行います: 2Q短信の Forecast は2Q累計ではなく
    # 通期予想として扱い、forecast_2q_* へは入れません。
    # （実測: ワタミ2Qでは Forecast fact 自体が不在。AIストーム2Qでは
    #  CurrentYearDuration_*_ForecastMember の値が通期予想として表示されます）
    # したがって forecast_2q_* は現行タクソノミでは常時欠損とし、
    # 将来2Q累計専用軸が確認できたらここで埋めます。

    # 配当予想（単体次元・Forecast）
    summary.forecast_dividend_interim = _pick_dividend(
        facts, contexts, member="SecondQuarterMember"
    )
    summary.forecast_dividend_year_end = _pick_dividend(facts, contexts, member="YearEndMember")

    # 株式数（時点）。連結短信でも単体次元で提出されるため、
    # 単体スナップショットでも連結スナップショットでも単体次元から読みます。
    summary.issued_shares = _pick_int(
        facts,
        contexts,
        ISSUED_SHARES_CONCEPTS,
        consolidated=False,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )
    summary.treasury_shares = _pick_int(
        facts,
        contexts,
        TREASURY_SHARES_CONCEPTS,
        consolidated=False,
        result_forecast=MEMBER_RESULT,
        require_instant=True,
    )

    missing = collect_missing_fields(summary)
    return ExtractionResult(summary=summary, missing_fields=missing)


def collect_missing_fields(summary: ExtractedSummary) -> list[str]:
    """抽出できなかった項目名の一覧を返します（欠損の数え方の正本です）.

    fiscal_year_end も含めます。forecast_2q_* は現行タクソノミで
    常時欠損のため、欠損として明示的に数えます。
    """
    missing: list[str] = []
    if summary.fiscal_year_end is None:
        missing.append("fiscal_year_end")
    for field_name in VECTOR_FIELDS:
        if getattr(summary, field_name) is None:
            missing.append(field_name)
    return missing


def extracted_to_snapshot_kwargs(
    summary: ExtractedSummary,
    *,
    disclosure_event_id: int,
    sec_code: str,
    disclosed_at,
    source_xbrl_url: Optional[str],
    extract_version: str = EXTRACT_VERSION,
) -> dict:
    """ExtractedSummary を EarningsSummarySnapshot の初期化kwargsに変換します."""
    return {
        "disclosure_event_id": disclosure_event_id,
        "sec_code": sec_code,
        "disclosed_at": disclosed_at,
        "fiscal_year_end": summary.fiscal_year_end,
        "quarter": summary.quarter,
        "consolidated": summary.consolidated,
        "accounting_standard": summary.accounting_standard,
        "net_sales": summary.net_sales,
        "operating_income": summary.operating_income,
        "ordinary_income": summary.ordinary_income,
        "net_income": summary.net_income,
        "earnings_per_share": summary.earnings_per_share,
        "total_assets": summary.total_assets,
        "owners_equity": summary.owners_equity,
        "capital_adequacy_ratio": summary.capital_adequacy_ratio,
        "net_assets_per_share": summary.net_assets_per_share,
        "cash_and_equivalents": summary.cash_and_equivalents,
        "forecast_net_sales": summary.forecast_net_sales,
        "forecast_operating_income": summary.forecast_operating_income,
        "forecast_net_income": summary.forecast_net_income,
        "forecast_earnings_per_share": summary.forecast_earnings_per_share,
        "forecast_2q_net_sales": summary.forecast_2q_net_sales,
        "forecast_2q_operating_income": summary.forecast_2q_operating_income,
        "forecast_2q_net_income": summary.forecast_2q_net_income,
        "forecast_2q_earnings_per_share": summary.forecast_2q_earnings_per_share,
        "forecast_dividend_interim": summary.forecast_dividend_interim,
        "forecast_dividend_year_end": summary.forecast_dividend_year_end,
        "issued_shares": summary.issued_shares,
        "treasury_shares": summary.treasury_shares,
        "source_xbrl_url": source_xbrl_url,
        "source_document": summary.source_document,
        "extract_version": extract_version,
    }
