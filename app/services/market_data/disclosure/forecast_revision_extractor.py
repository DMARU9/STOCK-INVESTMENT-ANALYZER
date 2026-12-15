"""業績予想修正 XBRL（Inline XBRL）からの抽出器.

TDnet 業績予想修正開示 ``tse-rvfc-*.zip`` 内の Inline XBRL を読み、
修正前（Previous）／修正後（Current）の予想値と配当予想の修正、修正理由を
``ExtractedRevision`` に変換します。配当のみの修正開示 ``tse-rvdf-*.zip``
（配当予想 facts のみ）も同一の抽出で受け付けます。

実データでの確認根拠（2026-12-15、やのしん TDnet API 経由で取得した
実開示で確認。要素名はすべて実在を確認したもののみで、推測は入れない）:

- ZIP 内文書: ``tse-rvfc-{code5}-{yyyyMMdd}{serial}-ixbrl.htm``（配当のみは
  ``tse-rvdf-...``）。JPX 恒久アーカイブには存在せず（404 実測）、
  取得元は TDnet の ``url_xbrl`` そのものです。
- 軸: ConsolidatedNonconsolidatedAxis / PreviousCurrentAxis /
  ResultForecastAxis / AnnualDividendPaymentScheduleAxis。
  ``PreviousMember`` = 前回発表予想、``CurrentMember`` = 今回修正予想
  （ResultMember は参考の前期実績）。配当は単体次元で提出されます。
- 概念: NetSales / OperatingIncome / OrdinaryIncome /
  ProfitAttributableToOwnersOfParent（連結）・NetIncome（単体）/
  NetIncomePerShare / DividendPerShare。金額は ``scale="6"``（百万円→円）、
  負数は ``sign="-"``。レンジ予想（下限/上限）は LowerMember / UpperMember の
  nil fact として現れ、上限・下限の実数値が入る場合があります（範囲値自体は
  保持せず ``has_forecast_range`` のみ記録します）。
- 修正理由: ``ReasonForForecastCorrection`` / ``ReasonForDividendForecastCorrection``
  の nonNumeric テキスト fact（CurrentYearDuration コンテキスト）。
  決定的な「理由区分」軸は存在しないため、理由はテキスト全文で保持します
  （上方/下方の区分は修正前後の数値比較から判定できます）。

抽出できない項目は欠損として数えます（黙って落としません）。
処理系は決算短信サマリー抽出器（earnings_summary_extractor）と揃えます。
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
    STANDARD_IFRS,
    STANDARD_J_GAAP,
)
from app.models.market_data.disclosure.forecast_revision import (
    FORECAST_REVISION_EXTRACT_VERSION,
)
from app.services.market_data.disclosure.earnings_summary_extractor import (
    CONSOLIDATED_AXIS,
    DIVIDEND_SCHEDULE_AXIS,
    IFRS_CONCEPT_MARKERS,
    MAX_MEMBER_UNCOMPRESSED,
    MAX_TOTAL_UNCOMPRESSED,
    MEMBER_CONSOLIDATED,
    MEMBER_FORECAST,
    MEMBER_NON_CONSOLIDATED,
    MEMBER_RESULT,
    OPERATING_INCOME_CONCEPTS,
    ORDINARY_INCOME_CONCEPTS,
    RESULT_FORECAST_AXIS,
    SALES_CONCEPTS,
    ExtractionError,
    _collect_contexts,
    _find_text_fact,
    _has_concept,
    _is_nil,
    _parse_date,
    _parse_float_value,
    _parse_int_value,
)

# PreviousCurrentAxis のメンバー名（修正前／修正後）。
PREVIOUS_CURRENT_AXIS = "PreviousCurrentAxis"
MEMBER_PREVIOUS = "PreviousMember"
MEMBER_CURRENT = "CurrentMember"
MEMBER_LOWER = "LowerMember"
MEMBER_UPPER = "UpperMember"

# 純利益の概念は連結/単体で異なります（決算短信サマリー抽出器と同じ）。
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

# 欠損として数える項目（数値項目）。配当は修正開示に無い場合があるため、
# 配当欄は「修正前の値が取れた場合のみ」欠損を数えます（下記 collect 参照）。
VECTOR_FIELDS = (
    "previous_net_sales",
    "previous_operating_income",
    "previous_ordinary_income",
    "previous_net_income",
    "previous_earnings_per_share",
    "revised_net_sales",
    "revised_operating_income",
    "revised_ordinary_income",
    "revised_net_income",
    "revised_earnings_per_share",
    "prior_result_net_sales",
    "prior_result_net_income",
    "revision_reason",
)


@dataclass
class ExtractedRevision:
    """業績予想修正から抽出された修正前後の値."""

    fiscal_year_end: Optional[date] = None
    consolidated: bool = True
    accounting_standard: str = STANDARD_J_GAAP
    previous_net_sales: Optional[int] = None
    previous_operating_income: Optional[int] = None
    previous_ordinary_income: Optional[int] = None
    previous_net_income: Optional[int] = None
    previous_earnings_per_share: Optional[float] = None
    previous_dividend_annual: Optional[float] = None
    previous_dividend_year_end: Optional[float] = None
    revised_net_sales: Optional[int] = None
    revised_operating_income: Optional[int] = None
    revised_ordinary_income: Optional[int] = None
    revised_net_income: Optional[int] = None
    revised_earnings_per_share: Optional[float] = None
    revised_dividend_annual: Optional[float] = None
    revised_dividend_year_end: Optional[float] = None
    prior_result_net_sales: Optional[int] = None
    prior_result_operating_income: Optional[int] = None
    prior_result_ordinary_income: Optional[int] = None
    prior_result_net_income: Optional[int] = None
    prior_result_earnings_per_share: Optional[float] = None
    has_forecast_range: bool = False
    revision_reason: Optional[str] = None
    dividend_revision_reason: Optional[str] = None
    source_document: Optional[str] = None


@dataclass
class RevisionExtractionResult:
    """業績修正の抽出結果。欠損項目を明示的に数えます."""

    revision: Optional[ExtractedRevision] = None
    missing_fields: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """抽出が成功したかどうか（修正開示文書が存在し fatal error が無いこと）."""
        return self.revision is not None and self.error is None

    @property
    def missing_count(self) -> int:
        """欠損項目の件数."""
        return len(self.missing_fields)


def _load_revision_ixbrl(zip_bytes: bytes) -> tuple[str, ET.Element]:
    """修正開示 ZIP から Inline XBRL を読み込みます.

    Returns:
        (ZIP 内文書名, ルート要素)

    Raises:
        ExtractionError: ZIP が壊れている／対象文書が存在しない場合
    """
    try:
        archive = zipfile.ZipFile(BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ExtractionError(f"Invalid ZIP archive: {exc}") from exc
    total = sum(info.file_size for info in archive.infolist())
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise ExtractionError(f"XBRL ZIP too large after expansion: {total} bytes")
    # tse-rvfc-*（業績修正）/ tse-rvdf-*（配当修正）を優先し、なければ -ixbrl.htm 全般。
    candidates = [
        name
        for name in archive.namelist()
        if name.lower().endswith("-ixbrl.htm")
        and ("rvfc" in name.lower() or "rvdf" in name.lower())
    ]
    if not candidates:
        candidates = [
            name
            for name in archive.namelist()
            if name.lower().endswith("-ixbrl.htm")
        ]
    if not candidates:
        raise ExtractionError("Revision Inline XBRL not found in archive")
    name = sorted(candidates)[0]
    info = archive.getinfo(name)
    if info.file_size > MAX_MEMBER_UNCOMPRESSED:
        raise ExtractionError(f"Revision document too large: {info.file_size} bytes")
    data = archive.read(name)
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except ET.ParseError as exc:
        raise ExtractionError(f"Failed to parse Inline XBRL: {exc}") from exc
    return name, root


def _find_prev_current_fact(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, ET.Element] | dict,
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    previous_current: str,
    dividend_member: Optional[str] = None,
) -> Optional[ET.Element]:
    """PreviousCurrentAxis を含む次元条件で fact を探します.

    決算短信抽出器の _find_fact は PreviousCurrent 軸を無視するため、
    修正前後を区別するために本関数で軸条件を追加します。
    contexts は _Context（dims を持つ）辞書を想定します。
    """
    want_member = MEMBER_CONSOLIDATED if consolidated else MEMBER_NON_CONSOLIDATED
    for concept in concepts:
        for (fact_concept, ref), elem in facts.items():
            if fact_concept != concept:
                continue
            ctx = contexts.get(ref)  # type: ignore[attr-defined]
            if ctx is None:
                continue
            dims = ctx.dims  # type: ignore[attr-defined]
            if dims.get(CONSOLIDATED_AXIS) != want_member:
                continue
            if dims.get(RESULT_FORECAST_AXIS) != MEMBER_FORECAST:
                continue
            if dims.get(PREVIOUS_CURRENT_AXIS) != previous_current:
                continue
            if dividend_member is not None:
                if dims.get(DIVIDEND_SCHEDULE_AXIS) != dividend_member:
                    continue
            if _is_nil(elem):
                continue
            if not "".join(elem.itertext()).strip():
                continue
            return elem
    return None


def _pick_int_pc(
    facts,
    contexts,
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    previous_current: str,
) -> Optional[int]:
    """修正前（PreviousMember）／修正後（CurrentMember）の金額を取得します."""
    elem = _find_prev_current_fact(
        facts, contexts, concepts, consolidated=consolidated, previous_current=previous_current
    )
    if elem is None:
        return None
    return _parse_int_value(elem)


def _pick_float_pc(
    facts,
    contexts,
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
    previous_current: str,
) -> Optional[float]:
    """修正前（PreviousMember）／修正後（CurrentMember）の1株当たり数値を取得します."""
    elem = _find_prev_current_fact(
        facts, contexts, concepts, consolidated=consolidated, previous_current=previous_current
    )
    if elem is None:
        return None
    return _parse_float_value(elem)


def _pick_dividend_pc(
    facts,
    contexts,
    *,
    previous_current: str,
    member: str,
) -> Optional[float]:
    """配当予想（単体次元・Forecast・指定期間・修正前後）を取得します."""
    elem = _find_prev_current_fact(
        facts,
        contexts,
        ("DividendPerShare",),
        consolidated=False,
        previous_current=previous_current,
        dividend_member=member,
    )
    if elem is None:
        return None
    return _parse_float_value(elem)


def _pick_prior_result_int(
    facts,
    contexts,
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
) -> Optional[int]:
    """前期実績（CurrentMember × ResultMember）の金額を取得します."""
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
            if dims.get(RESULT_FORECAST_AXIS) != MEMBER_RESULT:
                continue
            if _is_nil(elem):
                continue
            if not "".join(elem.itertext()).strip():
                continue
            return _parse_int_value(elem)
    return None


def _pick_prior_result_float(
    facts,
    contexts,
    concepts: tuple[str, ...],
    *,
    consolidated: bool,
) -> Optional[float]:
    """前期実績（CurrentMember × ResultMember）の1株当たり数値を取得します."""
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
            if dims.get(RESULT_FORECAST_AXIS) != MEMBER_RESULT:
                continue
            if _is_nil(elem):
                continue
            if not "".join(elem.itertext()).strip():
                continue
            return _parse_float_value(elem)
    return None


def _has_forecast_range(facts: dict[tuple[str, str], ET.Element], contexts: dict) -> bool:
    """LowerMember / UpperMember の非 nil fact があるか（レンジ予想の有無）."""
    for (_concept, ref), elem in facts.items():
        ctx = contexts.get(ref)
        if ctx is None:
            continue
        member = ctx.dims.get(RESULT_FORECAST_AXIS, "")
        if member in (MEMBER_LOWER, MEMBER_UPPER):
            if _is_nil(elem):
                continue
            if "".join(elem.itertext()).strip():
                return True
    return False


def _clean_reason(text: Optional[str]) -> Optional[str]:
    """修正理由テキストの空白を正規化します（全文保持）."""
    if text is None:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def extract_revision_from_ixbrl(
    ixbrl_bytes: bytes, *, source_document: Optional[str] = None
) -> RevisionExtractionResult:
    """Inline XBRL バイト列から業績修正を抽出します.

    Args:
        ixbrl_bytes: 修正開示 Inline XBRL のバイト列
        source_document: 抽出元文書名（記録用）

    Returns:
        RevisionExtractionResult（欠損項目を missing_fields に保持）
    """
    try:
        root = ET.fromstring(ixbrl_bytes.decode("utf-8-sig"))
    except ET.ParseError as exc:
        return RevisionExtractionResult(error=f"Failed to parse Inline XBRL: {exc}")
    return _extract_from_root(root, source_document=source_document)


def extract_revision_from_zip(zip_bytes: bytes) -> RevisionExtractionResult:
    """修正開示 ZIP バイト列から業績修正を抽出します.

    Args:
        zip_bytes: 取得した XBRL ZIP のバイト列

    Returns:
        RevisionExtractionResult
    """
    if not zip_bytes:
        return RevisionExtractionResult(error="Empty XBRL archive")
    head = zip_bytes[:2]
    if head != b"PK":
        return extract_revision_from_ixbrl(zip_bytes)
    try:
        document_name, root = _load_revision_ixbrl(zip_bytes)
    except ExtractionError as exc:
        return RevisionExtractionResult(error=str(exc))
    return _extract_from_root(root, source_document=document_name)


def _extract_from_root(
    root: ET.Element, *, source_document: Optional[str] = None
) -> RevisionExtractionResult:
    """パース済みルートから抽出します（内部用）."""
    contexts = _collect_contexts(root)
    # _collect_facts は earnings_summary_extractor の実装を再利用します。
    from app.services.market_data.disclosure.earnings_summary_extractor import _collect_facts

    facts = _collect_facts(root, contexts)

    fiscal_year_end_text = _find_text_fact(root, contexts, "FiscalYearEnd")
    fiscal_year_end = _parse_date(fiscal_year_end_text) if fiscal_year_end_text else None

    is_ifrs = _has_concept(facts, IFRS_CONCEPT_MARKERS)
    accounting_standard = STANDARD_IFRS if is_ifrs else STANDARD_J_GAAP

    # 修正前後の Forecast fact の有無で連結/単体を判定します。
    # 配当のみの開示（tse-rvdf）は業績 fact が無いため単体を既定とします。
    probe_concepts = SALES_CONCEPTS + OPERATING_INCOME_CONCEPTS
    has_consolidated = (
        _find_prev_current_fact(
            facts, contexts, probe_concepts, consolidated=True, previous_current=MEMBER_CURRENT
        )
        is not None
        or _find_prev_current_fact(
            facts, contexts, probe_concepts, consolidated=True, previous_current=MEMBER_PREVIOUS
        )
        is not None
    )
    has_non_consolidated = (
        _find_prev_current_fact(
            facts, contexts, probe_concepts, consolidated=False, previous_current=MEMBER_CURRENT
        )
        is not None
        or _find_prev_current_fact(
            facts, contexts, probe_concepts, consolidated=False, previous_current=MEMBER_PREVIOUS
        )
        is not None
    )
    if has_consolidated:
        consolidated = True
    elif has_non_consolidated:
        consolidated = False
    else:
        # 業績 fact が無い開示（配当のみ等）は単体として扱います。
        consolidated = False

    if consolidated:
        net_income_concepts = NET_INCOME_CONS_CONCEPTS
    else:
        net_income_concepts = NET_INCOME_NON_CONS_CONCEPTS

    revision = ExtractedRevision(
        fiscal_year_end=fiscal_year_end,
        consolidated=consolidated,
        accounting_standard=accounting_standard,
        source_document=source_document,
    )

    # --- 修正前予想（PreviousMember × ForecastMember） ---
    revision.previous_net_sales = _pick_int_pc(
        facts, contexts, SALES_CONCEPTS, consolidated=consolidated, previous_current=MEMBER_PREVIOUS
    )
    revision.previous_operating_income = _pick_int_pc(
        facts,
        contexts,
        OPERATING_INCOME_CONCEPTS,
        consolidated=consolidated,
        previous_current=MEMBER_PREVIOUS,
    )
    revision.previous_ordinary_income = _pick_int_pc(
        facts,
        contexts,
        ORDINARY_INCOME_CONCEPTS,
        consolidated=consolidated,
        previous_current=MEMBER_PREVIOUS,
    )
    revision.previous_net_income = _pick_int_pc(
        facts,
        contexts,
        net_income_concepts,
        consolidated=consolidated,
        previous_current=MEMBER_PREVIOUS,
    )
    revision.previous_earnings_per_share = _pick_float_pc(
        facts, contexts, EPS_CONCEPTS, consolidated=consolidated, previous_current=MEMBER_PREVIOUS
    )

    # --- 修正後予想（CurrentMember × ForecastMember） ---
    revision.revised_net_sales = _pick_int_pc(
        facts, contexts, SALES_CONCEPTS, consolidated=consolidated, previous_current=MEMBER_CURRENT
    )
    revision.revised_operating_income = _pick_int_pc(
        facts,
        contexts,
        OPERATING_INCOME_CONCEPTS,
        consolidated=consolidated,
        previous_current=MEMBER_CURRENT,
    )
    revision.revised_ordinary_income = _pick_int_pc(
        facts,
        contexts,
        ORDINARY_INCOME_CONCEPTS,
        consolidated=consolidated,
        previous_current=MEMBER_CURRENT,
    )
    revision.revised_net_income = _pick_int_pc(
        facts,
        contexts,
        net_income_concepts,
        consolidated=consolidated,
        previous_current=MEMBER_CURRENT,
    )
    revision.revised_earnings_per_share = _pick_float_pc(
        facts, contexts, EPS_CONCEPTS, consolidated=consolidated, previous_current=MEMBER_CURRENT
    )

    # --- 配当予想の修正（単体次元。通期=AnnualMember、期末=YearEndMember） ---
    revision.previous_dividend_annual = _pick_dividend_pc(
        facts, contexts, previous_current=MEMBER_PREVIOUS, member="AnnualMember"
    )
    revision.previous_dividend_year_end = _pick_dividend_pc(
        facts, contexts, previous_current=MEMBER_PREVIOUS, member="YearEndMember"
    )
    revision.revised_dividend_annual = _pick_dividend_pc(
        facts, contexts, previous_current=MEMBER_CURRENT, member="AnnualMember"
    )
    revision.revised_dividend_year_end = _pick_dividend_pc(
        facts, contexts, previous_current=MEMBER_CURRENT, member="YearEndMember"
    )

    # --- 前期実績（参考。CurrentMember × ResultMember。欠損として数えます） ---
    revision.prior_result_net_sales = _pick_prior_result_int(
        facts, contexts, SALES_CONCEPTS, consolidated=consolidated
    )
    revision.prior_result_operating_income = _pick_prior_result_int(
        facts, contexts, OPERATING_INCOME_CONCEPTS, consolidated=consolidated
    )
    revision.prior_result_ordinary_income = _pick_prior_result_int(
        facts, contexts, ORDINARY_INCOME_CONCEPTS, consolidated=consolidated
    )
    revision.prior_result_net_income = _pick_prior_result_int(
        facts, contexts, net_income_concepts, consolidated=consolidated
    )
    revision.prior_result_earnings_per_share = _pick_prior_result_float(
        facts, contexts, EPS_CONCEPTS, consolidated=consolidated
    )

    revision.has_forecast_range = _has_forecast_range(facts, contexts)

    revision.revision_reason = _clean_reason(
        _find_text_fact(root, contexts, "ReasonForForecastCorrection")
    )
    revision.dividend_revision_reason = _clean_reason(
        _find_text_fact(root, contexts, "ReasonForDividendForecastCorrection")
    )

    missing = collect_missing_fields(revision)
    return RevisionExtractionResult(revision=revision, missing_fields=missing)


def collect_missing_fields(revision: ExtractedRevision) -> list[str]:
    """抽出できなかった項目名の一覧を返します（欠損の数え方の正本です）.

    fiscal_year_end と数値項目、修正理由を含みます。配当欄は「修正前の
    値が取れた場合のみ」欠損を数えます（配当修正の無い業績修正開示では
    配当欄は欠損とは数えません）。配当修正理由は配当欄が存在する場合のみ
    数えます。
    """
    missing: list[str] = []
    if revision.fiscal_year_end is None:
        missing.append("fiscal_year_end")
    for field_name in VECTOR_FIELDS:
        if getattr(revision, field_name) is None:
            missing.append(field_name)
    # 前期実績の残り項目（参考値。欠損として数えます）
    for field_name in (
        "prior_result_operating_income",
        "prior_result_ordinary_income",
        "prior_result_earnings_per_share",
    ):
        if getattr(revision, field_name) is None:
            missing.append(field_name)
    # 配当欄は、修正前に値のある側（通期または期末）が存在する場合のみ数えます。
    has_dividend = (
        revision.previous_dividend_annual is not None
        or revision.previous_dividend_year_end is not None
        or revision.revised_dividend_annual is not None
        or revision.revised_dividend_year_end is not None
    )
    if has_dividend:
        for field_name in (
            "previous_dividend_annual",
            "previous_dividend_year_end",
            "revised_dividend_annual",
            "revised_dividend_year_end",
        ):
            if getattr(revision, field_name) is None:
                missing.append(field_name)
        if revision.dividend_revision_reason is None:
            missing.append("dividend_revision_reason")
    return missing


def extracted_to_revision_kwargs(
    revision: ExtractedRevision,
    *,
    disclosure_event_id: int,
    sec_code: str,
    disclosed_at,
    source_xbrl_url: Optional[str],
    extract_version: str = FORECAST_REVISION_EXTRACT_VERSION,
) -> dict:
    """ExtractedRevision を ForecastRevision の初期化 kwargs に変換します."""
    return {
        "disclosure_event_id": disclosure_event_id,
        "sec_code": sec_code,
        "disclosed_at": disclosed_at,
        "fiscal_year_end": revision.fiscal_year_end,
        "consolidated": revision.consolidated,
        "accounting_standard": revision.accounting_standard,
        "previous_net_sales": revision.previous_net_sales,
        "previous_operating_income": revision.previous_operating_income,
        "previous_ordinary_income": revision.previous_ordinary_income,
        "previous_net_income": revision.previous_net_income,
        "previous_earnings_per_share": revision.previous_earnings_per_share,
        "previous_dividend_annual": revision.previous_dividend_annual,
        "previous_dividend_year_end": revision.previous_dividend_year_end,
        "revised_net_sales": revision.revised_net_sales,
        "revised_operating_income": revision.revised_operating_income,
        "revised_ordinary_income": revision.revised_ordinary_income,
        "revised_net_income": revision.revised_net_income,
        "revised_earnings_per_share": revision.revised_earnings_per_share,
        "revised_dividend_annual": revision.revised_dividend_annual,
        "revised_dividend_year_end": revision.revised_dividend_year_end,
        "prior_result_net_sales": revision.prior_result_net_sales,
        "prior_result_operating_income": revision.prior_result_operating_income,
        "prior_result_ordinary_income": revision.prior_result_ordinary_income,
        "prior_result_net_income": revision.prior_result_net_income,
        "prior_result_earnings_per_share": revision.prior_result_earnings_per_share,
        "has_forecast_range": revision.has_forecast_range,
        "revision_reason": revision.revision_reason,
        "dividend_revision_reason": revision.dividend_revision_reason,
        "source_xbrl_url": source_xbrl_url,
        "source_document": revision.source_document,
        "extract_version": extract_version,
    }
