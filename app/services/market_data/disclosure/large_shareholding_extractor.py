"""EDINET 大量保有報告書 XBRL（Inline XBRL）からの抽出器.

EDINET が配布する大量保有報告書・変更報告書の XBRL ZIP 内 Inline XBRL を読み、
提出者ごとの保有割合・保有目的・報告義務発生日などを
``ExtractedShareholder`` の一覧に変換します。連名提出（提出者＋共同保有者）の
場合は提出者ごとに1要素を返します。

確認根拠（推測でコードを入れない。2026-12-15 時点）:

- 書類種別コード: 金融庁 EDINET API 仕様書（Version 2、ESE140206.pdf）
  4-1 参考資料「書類種別コード」表（p.88-89）で
  350=大量保有報告書 / 360=訂正大量保有報告書 を確認。
  変更報告書は大量保有報告書と同一コード 350 で提出されます。
- XBRL 要素名の出典: EDINET タクソノミの大量保有報告書シート
  （タクソノミ要素リストのシート1・29-32）および公開された抽出事例で
  実在が確認されている要素のみを使います:
  ``NameOfIssuer``（発行者の名称）/ ``SecurityCodeOfIssuer``（発行者の
  証券コード）/ ``Name``（氏名又は名称）/ ``IndividualOrCorporation``
  （個人・法人の別）/ ``PurposeOfHolding``（保有目的）/
  ``TotalNumberOfStocksEtcHeld``（保有株券等の数・総数）/
  ``HoldingRatioOfShareCertificatesEtc``（株券等保有割合）/
  ``HoldingRatioOfShareCertificatesEtcPerLastReport``
  （直前の報告書に記載された株券等保有割合）/
  ``DateWhenFilingRequirementAroseCoverPage``（報告義務発生日・表紙）/
  ``DocumentTitleCoverPage``（文書題名・表紙）/
  ``ReasonForFilingChangeReportCoverPage``（変更報告書の理由・表紙）。
  保有割合のインスタンス値は小数で記録されます（0.0967=9.67%）。
  Inline XBRL の表示値（%）に scale が付く場合はインスタンス値 =
  表示値 × 10^scale です（例: 表示 9.67・scale=-2 → 0.0967）。
  公開パーサ（matthelmer/edinet-tools の large_holding / extraction）も
  インスタンス値を小数として保持します（100 で割る換算はしません）。
  J-Quants 大量保有報告書 API の ``TotalShsRatio`` と同じ規約です。

- 提出者ごとの数字の切り分けは、コンテキストのディメンション軸
  ``LargeVolumeHolderAxis``（値を ``LargeVolumeHolderMember`` 等の
  メンバーで識別）で行います。軸名は実書類のタクソノミに含まれるもので、
  軸が無い文書（単独提出で軸無し）については軸無しコンテキストも
  候補として受け付けます（後方互換）。軸が実書類と異なる場合は
  ディメンション無しのフォールバックで抽出できますが、それでも
  取れない項目は欠損として数えます。

- 新規／変更の区分（``report_kind``）は、表紙の文書題名
  （``DocumentTitleCoverPage``）および書類種別コード・訂正情報から判定します:
  - 書類種別コード 360 または題名に「訂正」を含む → ``correction``
  - 題名に「変更報告書」を含む、または変更理由が存在する → ``change``
  - それ以外（大量保有報告書） → ``initial``

抽出できない項目は欠損として数えます（黙って落としません）。
処理系は決算短信サマリー抽出器（earnings_summary_extractor）と揃えます。
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from typing import Optional
from xml.etree import ElementTree as ET

from app.models.market_data.disclosure.large_shareholding_event import (
    LARGE_SHAREHOLDING_EXTRACT_VERSION,
    REPORT_KIND_CHANGE,
    REPORT_KIND_CORRECTION,
    REPORT_KIND_INITIAL,
)
from app.services.market_data.disclosure.earnings_summary_extractor import (
    MAX_MEMBER_UNCOMPRESSED,
    MAX_TOTAL_UNCOMPRESSED,
    ExtractionError,
    _Context,
    _collect_contexts,
    _is_nil,
    _local,
    _parse_date,
    _parse_float_value,
    _parse_int_value,
)

# 提出者ごとのディメンション軸（提出者・共同保有者の判別用）。
# 実物の EDINET タクソノミでは FilersLargeVolumeHoldersAndJointHoldersAxis が
# 使われる。旧フィクスチャ（軸名 LargeVolumeHolderAxis）との後方互換も維持する。
HOLDER_AXES = (
    "FilersLargeVolumeHoldersAndJointHoldersAxis",
    "LargeVolumeHolderAxis",
)
# 後方互換のため単数名も残す（外部参照があれば壊さない）。
HOLDER_AXIS = HOLDER_AXES[0]

logger = logging.getLogger(__name__)


def _sanitize_unterminated_entities(text: str) -> str:
    """未終端の ``&gt`` / ``&lt`` を ``&gt;`` / ``&lt;`` へ補完します.

    実 EDINET XBRL（2023-01-12 の S100PYBK / S100PY3F）では HTML 断片中に
    ``&gt;&lt;td`` のセミコロンが欠落した ``&gt&lt;td`` が混入しており、
    厳密 XML パーサが invalid token で失敗します。観測された実パターンに限定し、
    ``&gt`` / ``&lt`` の直後が ``;`` 以外である場合のみセミコロンを挿入します
    （``&gt;`` / ``&lt;`` など通常の XML は一切変更しません）。
    """
    return re.sub(r"&(gt|lt)(?![a-zA-Z0-9#;])", r"&\1;", text)

# 表紙・発行者要素（軸無しコンテキストで提出されます）。
CONCEPT_ISSUER_NAME = "NameOfIssuer"
CONCEPT_SECURITY_CODE = "SecurityCodeOfIssuer"
CONCEPT_DOCUMENT_TITLE = "DocumentTitleCoverPage"
CONCEPT_OBLIGATION_DATE = "DateWhenFilingRequirementAroseCoverPage"
CONCEPT_CHANGE_REASON = "ReasonForFilingChangeReportCoverPage"

# 提出者ごとの要素（HOLDER_AXIS のメンバー別コンテキストで提出されます）。
CONCEPT_HOLDER_NAME = "Name"
CONCEPT_INDIVIDUAL_OR_CORPORATION = "IndividualOrCorporation"
CONCEPT_PURPOSE = "PurposeOfHolding"
CONCEPT_TOTAL_SHARES_HELD = "TotalNumberOfStocksEtcHeld"
CONCEPT_HOLDING_RATIO = "HoldingRatioOfShareCertificatesEtc"
CONCEPT_PREVIOUS_HOLDING_RATIO = "HoldingRatioOfShareCertificatesEtcPerLastReport"
CONCEPT_EDINET_CODE = "EDINETCodeDEI"

# 欠損として数える項目（提出者1名あたり）。
VECTOR_FIELDS = (
    "filer_edinet_code",
    "is_corporation",
    "holding_ratio",
    "purpose",
)

_COMMON_VECTOR_FIELDS = (
    "sec_code",
    "obligation_date",
    "change_reason_if_change",
)


@dataclass
class ExtractedShareholder:
    """1提出者分の大量保有報告（書類共通項目は ``ExtractedReport`` に保持）."""

    filer_name: str = ""
    filer_edinet_code: Optional[str] = None
    is_corporation: Optional[bool] = None
    holding_ratio: Optional[float] = None
    previous_holding_ratio: Optional[float] = None
    holding_shares: Optional[int] = None
    purpose: Optional[str] = None


@dataclass
class ExtractedReport:
    """大量保有報告書1書類分の抽出結果（提出者ごとに ``shareholders`` を保持）."""

    sec_code: Optional[str] = None
    issuer_name: Optional[str] = None
    obligation_date: Optional[date] = None
    document_title: Optional[str] = None
    change_reason: Optional[str] = None
    report_kind: str = REPORT_KIND_INITIAL
    is_new: bool = True
    shareholders: list[ExtractedShareholder] = field(default_factory=list)
    source_document: Optional[str] = None
    # 氏名が取れずに落とした提出者コンテキストの数・内訳（黙って落とさない）。
    dropped_holder_count: int = 0
    dropped_holder_members: list[str] = field(default_factory=list)


@dataclass
class LargeShareholdingExtractionResult:
    """大量保有報告書の抽出結果。欠損項目を明示的に数えます."""

    report: Optional[ExtractedReport] = None
    missing_fields: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """抽出が成功したかどうか（報告書文書が存在し fatal error が無いこと）."""
        return self.report is not None and self.error is None

    @property
    def missing_count(self) -> int:
        """欠損項目の件数."""
        return len(self.missing_fields)


def _is_shareholding_xbrl_name(name: str) -> bool:
    """大量保有報告書 ZIP 内の通常 XBRL（.xbrl）候補かどうか判定します."""
    return name.lower().endswith(".xbrl")


def _is_shareholding_ixbrl_name(name: str) -> bool:
    """Inline XBRL（表紙/本文）の候補かどうか判定します.

    実物は *_ixbrl.htm（アンダースコア）、旧フィクスチャは *-ixbrl.htm（ハイフン）。
    """
    lower = name.lower()
    return lower.endswith("_ixbrl.htm") or lower.endswith("-ixbrl.htm")


def _select_shareholding_document(names: list[str]) -> tuple[Optional[str], str]:
    """抽出対象文書名を選びます.

    Returns:
        (選択した文書名, 種別 'xbrl'|'ixbrl')。見つからなければ (None, '')。
    """
    xbrl_candidates = [n for n in names if _is_shareholding_xbrl_name(n)]
    if xbrl_candidates:
        public = [n for n in xbrl_candidates if "/publicdoc/" in n.lower()]
        pool = public or xbrl_candidates
        return sorted(pool)[0], "xbrl"
    ixbrl_candidates = [n for n in names if _is_shareholding_ixbrl_name(n)]
    if ixbrl_candidates:
        public = [n for n in ixbrl_candidates if "/publicdoc/" in n.lower()]
        pool = public or ixbrl_candidates
        # 分割実物では本文（honbun）を優先
        honbun = [n for n in pool if "honbun" in n.lower().rsplit("/", 1)[-1]]
        if honbun:
            return sorted(honbun)[0], "ixbrl"
        return sorted(pool)[0], "ixbrl"
    return None, ""


def _load_shareholding_ixbrl(zip_bytes: bytes) -> tuple[str, ET.Element]:
    """大量保有報告書 ZIP から XBRL（通常XBRL優先）を読み込みます.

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

    name, _kind = _select_shareholding_document(archive.namelist())
    if name is None:
        raise ExtractionError(
            "Large shareholding XBRL not found in archive "
            "(expected *.xbrl or *_ixbrl.htm/-ixbrl.htm)"
        )
    info = archive.getinfo(name)
    if info.file_size > MAX_MEMBER_UNCOMPRESSED:
        raise ExtractionError(f"Large shareholding document too large: {info.file_size} bytes")
    data = archive.read(name)
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except ET.ParseError as exc:
        # 破損XML（未終端エンティティ）に対応するフォールバック。厳密パースに
        # 失敗した場合のみ、観測済みパターン（&gt / &lt の直後が ; 以外）を
        # 最小限で補完して再パースを試みます。正常な XBRL は strict 経路で
        # 処理され、この経路は使いません。
        logger.warning(
            "Strict XML parse failed for %s (%s); attempting fallback sanitizer",
            name,
            exc,
        )
        try:
            sanitized = _sanitize_unterminated_entities(data.decode("utf-8-sig"))
            root = ET.fromstring(sanitized)
            logger.warning("Fallback sanitizer succeeded for %s", name)
        except ET.ParseError as exc2:
            raise ExtractionError(f"Failed to parse XBRL document: {exc2}") from exc2
    return name, root


def _clean_text(text: Optional[str]) -> Optional[str]:
    """テキストを整形します（空白の連続を1つに寄せます）."""
    if text is None:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def _parse_ratio_percent(elem: ET.Element) -> Optional[float]:
    """保有割合を小数（0.1343=13.43%）として返します.

    XBRL インスタンス値は小数で記録されます（例: 0.0967=9.67%）。
    Inline XBRL では表示値（%）に ``scale`` が付き、インスタンス値 =
    表示値 × 10^scale です（例: 表示 9.67・scale=-2 → 0.0967）。
    ``_parse_float_value`` は scale/sign を適用済みのため、その結果を
    そのまま返します（100 で割る二重の単位換算はしません）。
    表示値が % 単位で scale 無しで提出された場合は値が 1 を超えるため、
    その場合のみ 100 で割って小数に正規化します（後方互換）。
    """
    if _is_nil(elem):
        return None
    text = "".join(elem.itertext()).strip()
    if not text:
        return None
    value = _parse_float_value(elem)
    if value is None:
        return None
    # scale 無しの % 表示（例: 9.67）は 1 を超えるため小数に戻します。
    # scale 付きのインスタンス値（0.0967）はそのまま保持します。
    scale_raw = elem.get("scale")
    has_scale = False
    if scale_raw is not None:
        try:
            has_scale = int(scale_raw) != 0
        except ValueError:
            has_scale = False
    if not has_scale and value > 1.0:
        return value / 100.0
    return value


def _holder_member_of(ctx: _Context) -> Optional[str]:
    """コンテキストから提出者を表すメンバー名を取り出します（軸無しは None）.

    実物 EDINET は FilersLargeVolumeHoldersAndJointHoldersAxis、旧フィクスチャは
    LargeVolumeHolderAxis を使うため、既知の軸名を順に探します。
    """
    for axis in HOLDER_AXES:
        member = ctx.dims.get(axis)
        if member is not None:
            return member
    return None


def _fact_concept_and_ref(elem: ET.Element) -> tuple[Optional[str], Optional[str]]:
    """Return (concept_local_name, contextRef) for a fact element.

    Supports:
    - Inline XBRL: ix:nonFraction/ix:nonNumeric name="pfx:Foo" -> ("Foo", ref)
    - Plain XBRL (.xbrl): <pfx:Foo contextRef="..."> -> ("Foo", ref)
    """
    ref = elem.get("contextRef")
    if not ref:
        return None, None
    tag = _local(elem.tag)
    if tag in ("nonFraction", "nonNumeric"):
        name = elem.get("name") or ""
        concept = _local(name) if name else None
        return concept, ref
    if tag in {
        "context", "unit", "entity", "period", "segment", "scenario",
        "identifier", "instant", "startDate", "endDate",
        "explicitMember", "typedMember", "divide", "numerator", "denominator",
        "measure", "schemaRef", "roleRef", "arcroleRef", "footnoteLink",
    }:
        return None, None
    return tag, ref


def _collect_facts(
    root: ET.Element, contexts: dict[str, _Context]
) -> dict[tuple[str, str], ET.Element]:
    """Build (concept_local_name, contextRef) -> fact element map.

    Supports both Inline XBRL (ix:nonFraction/ix:nonNumeric) and plain XBRL (.xbrl).
    Keeps the first occurrence for duplicate keys.
    """
    facts: dict[tuple[str, str], ET.Element] = {}
    for elem in root.iter():
        concept, ref = _fact_concept_and_ref(elem)
        if not concept or not ref:
            continue
        key = (concept, ref)
        if key not in facts:
            facts[key] = elem
    return facts


def _find_text_fact(
    root: ET.Element, contexts: dict[str, _Context], concept: str
) -> Optional[str]:
    """Find a text fact by concept local name (axis-free/any context).

    Supports both Inline XBRL nonNumeric and plain XBRL element-name facts.
    """
    for elem in root.iter():
        elem_concept, _ref = _fact_concept_and_ref(elem)
        if elem_concept != concept:
            continue
        if _is_nil(elem):
            continue
        fact_text = "".join(elem.itertext()).strip()
        if fact_text:
            return fact_text
    return None


def _find_fact_for_member(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
    concepts: tuple[str, ...],
    *,
    member: Optional[str],
) -> Optional[ET.Element]:
    """指定メンバー（軸無しは None）に属する fact を探します.

    軸無しコンテキスト（単独提出）は ``member=None`` で受け付けます。
    nil・空テキストの fact は次候補を探します。
    """
    for concept in concepts:
        for (fact_concept, ref), elem in facts.items():
            if fact_concept != concept:
                continue
            ctx = contexts.get(ref)
            if ctx is None:
                continue
            if _holder_member_of(ctx) != member:
                continue
            if _is_nil(elem):
                continue
            if not "".join(elem.itertext()).strip():
                continue
            return elem
    return None


def _find_text_for_member(
    root: ET.Element,
    contexts: dict[str, _Context],
    concept: str,
    *,
    member: Optional[str],
) -> Optional[str]:
    """指定メンバーに属するテキスト fact を探します.

    Inline XBRL の nonNumeric と通常XBRL（要素名=concept）の両方に対応します。
    """
    for elem in root.iter():
        elem_concept, ref = _fact_concept_and_ref(elem)
        if elem_concept != concept:
            continue
        if _is_nil(elem):
            continue
        if not ref:
            continue
        ctx = contexts.get(ref)
        if ctx is None:
            continue
        if _holder_member_of(ctx) != member:
            continue
        fact_text = "".join(elem.itertext()).strip()
        if fact_text:
            return fact_text
    return None


def _collect_holder_members(
    facts: dict[tuple[str, str], ET.Element],
    contexts: dict[str, _Context],
) -> list[Optional[str]]:
    """提出者メンバーの一覧を返します（軸無しの場合は [None]）."""
    members: list[Optional[str]] = []
    seen: set[Optional[str]] = set()
    for (_concept, ref) in facts:
        ctx = contexts.get(ref)
        member = _holder_member_of(ctx) if ctx is not None else None
        if member not in seen:
            seen.add(member)
            members.append(member)
    # 軸無し（None）のみの場合は [None]、軸ありの場合は None を除外します。
    if members == [None]:
        return [None]
    return [m for m in members if m is not None] or [None]


def _determine_report_kind(
    *,
    doc_type_code: Optional[str],
    document_title: Optional[str],
    change_reason: Optional[str],
) -> tuple[str, bool]:
    """取得・変更・訂正の区分と新規フラグを判定します.

    判定順序:
    1. 訂正（コード 360 または題名に「訂正」）→ correction
    2. 変更（題名に「変更報告書」または変更理由が存在）→ change
    3. それ以外（大量保有報告書）→ initial（新規 5% 超参入）
    """
    title = document_title or ""
    if (doc_type_code or "").strip() == "360" or "訂正" in title:
        return REPORT_KIND_CORRECTION, False
    if "変更報告書" in title or change_reason:
        return REPORT_KIND_CHANGE, False
    return REPORT_KIND_INITIAL, True


def extract_shareholding_from_ixbrl(
    ixbrl_bytes: bytes,
    *,
    source_document: Optional[str] = None,
    doc_type_code: Optional[str] = None,
) -> LargeShareholdingExtractionResult:
    """Inline XBRL バイト列から大量保有報告を抽出します.

    Args:
        ixbrl_bytes: 大量保有報告書 Inline XBRL のバイト列
        source_document: 抽出元文書名（記録用）
        doc_type_code: 書類種別コード（350/360。documents.json 由来）

    Returns:
        LargeShareholdingExtractionResult（欠損項目を missing_fields に保持）
    """
    try:
        root = ET.fromstring(ixbrl_bytes.decode("utf-8-sig"))
    except ET.ParseError as exc:
        logger.warning(
            "Strict Inline XBRL parse failed (%s); attempting fallback sanitizer", exc
        )
        try:
            sanitized = _sanitize_unterminated_entities(ixbrl_bytes.decode("utf-8-sig"))
            root = ET.fromstring(sanitized)
            logger.warning("Fallback sanitizer succeeded for inline XBRL")
        except ET.ParseError as exc2:
            return LargeShareholdingExtractionResult(
                error=f"Failed to parse Inline XBRL: {exc2}"
            )
    return _extract_from_root(root, source_document=source_document, doc_type_code=doc_type_code)


def extract_shareholding_from_zip(
    zip_bytes: bytes, *, doc_type_code: Optional[str] = None
) -> LargeShareholdingExtractionResult:
    """大量保有報告書 ZIP バイト列から報告を抽出します.

    Args:
        zip_bytes: 取得した XBRL ZIP のバイト列
        doc_type_code: 書類種別コード（350/360）

    Returns:
        LargeShareholdingExtractionResult
    """
    if not zip_bytes:
        return LargeShareholdingExtractionResult(error="Empty XBRL archive")
    head = zip_bytes[:2]
    if head != b"PK":
        return extract_shareholding_from_ixbrl(zip_bytes, doc_type_code=doc_type_code)
    try:
        document_name, root = _load_shareholding_ixbrl(zip_bytes)
    except ExtractionError as exc:
        return LargeShareholdingExtractionResult(error=str(exc))
    return _extract_from_root(root, source_document=document_name, doc_type_code=doc_type_code)


def _extract_from_root(
    root: ET.Element,
    *,
    source_document: Optional[str] = None,
    doc_type_code: Optional[str] = None,
) -> LargeShareholdingExtractionResult:
    """パース済みルートから抽出します（内部用）."""
    contexts = _collect_contexts(root)
    facts = _collect_facts(root, contexts)

    issuer_name = _clean_text(_find_text_fact(root, contexts, CONCEPT_ISSUER_NAME))
    sec_code_text = _clean_text(_find_text_fact(root, contexts, CONCEPT_SECURITY_CODE))
    sec_code = sec_code_text.strip() if sec_code_text else None
    # 証券コードは5桁（数字4桁＋チェックデジット等）で提出される場合があるため、
    # 先頭4桁を証券コードとして保持します（6桁の場合は先頭4桁）。
    if sec_code and len(sec_code) > 4 and sec_code[:4].isdigit():
        sec_code = sec_code[:4]

    obligation_text = _find_text_fact(root, contexts, CONCEPT_OBLIGATION_DATE)
    obligation_date = _parse_date(obligation_text) if obligation_text else None

    document_title = _clean_text(_find_text_fact(root, contexts, CONCEPT_DOCUMENT_TITLE))
    change_reason = _clean_text(_find_text_fact(root, contexts, CONCEPT_CHANGE_REASON))

    report_kind, is_new = _determine_report_kind(
        doc_type_code=doc_type_code,
        document_title=document_title,
        change_reason=change_reason,
    )

    members = _collect_holder_members(facts, contexts)
    shareholders: list[ExtractedShareholder] = []
    dropped_members: list[str] = []
    for member in members:
        name_text = _find_text_for_member(root, contexts, CONCEPT_HOLDER_NAME, member=member)
        filer_name = _clean_text(name_text) or ""
        if not filer_name:
            # 氏名が取れない提出者は無言で落とさず、欠損として数えます。
            dropped_members.append(member if member is not None else "<no-holder-axis>")
            continue

        edinet_code_text = _find_text_for_member(
            root, contexts, CONCEPT_EDINET_CODE, member=member
        )
        if edinet_code_text is None and member is not None:
            # EDINETCodeDEI は書類共通の FilingDateInstant コンテキストで
            # 提出される場合がある（提出者は書類の提出者1名に限る）ため、
            # 軸無しコンテキストからも拾います。
            edinet_code_text = _find_text_for_member(
                root, contexts, CONCEPT_EDINET_CODE, member=None
            )
        edinet_code = _clean_text(edinet_code_text)

        corp_text = _find_text_for_member(
            root, contexts, CONCEPT_INDIVIDUAL_OR_CORPORATION, member=member
        )
        is_corporation: Optional[bool] = None
        if corp_text:
            corp_clean = corp_text.strip()
            if "法人" in corp_clean:
                is_corporation = True
            elif "個人" in corp_clean:
                is_corporation = False

        purpose = _clean_text(
            _find_text_for_member(root, contexts, CONCEPT_PURPOSE, member=member)
        )

        shares_elem = _find_fact_for_member(
            facts, contexts, (CONCEPT_TOTAL_SHARES_HELD,), member=member
        )
        holding_shares = _parse_int_value(shares_elem) if shares_elem is not None else None

        ratio_elem = _find_fact_for_member(
            facts, contexts, (CONCEPT_HOLDING_RATIO,), member=member
        )
        holding_ratio = _parse_ratio_percent(ratio_elem) if ratio_elem is not None else None

        prev_elem = _find_fact_for_member(
            facts, contexts, (CONCEPT_PREVIOUS_HOLDING_RATIO,), member=member
        )
        previous_ratio = _parse_ratio_percent(prev_elem) if prev_elem is not None else None

        shareholders.append(
            ExtractedShareholder(
                filer_name=filer_name,
                filer_edinet_code=edinet_code,
                is_corporation=is_corporation,
                holding_ratio=holding_ratio,
                previous_holding_ratio=previous_ratio,
                holding_shares=holding_shares,
                purpose=purpose,
            )
        )

    report = ExtractedReport(
        sec_code=sec_code,
        issuer_name=issuer_name,
        obligation_date=obligation_date,
        document_title=document_title,
        change_reason=change_reason,
        report_kind=report_kind,
        is_new=is_new,
        shareholders=shareholders,
        source_document=source_document,
        dropped_holder_count=len(dropped_members),
        dropped_holder_members=list(dropped_members),
    )
    missing = collect_missing_fields(report)
    return LargeShareholdingExtractionResult(report=report, missing_fields=missing)


def collect_missing_fields(report: ExtractedReport) -> list[str]:
    """抽出できなかった項目名の一覧を返します（欠損の数え方の正本です）.

    書類共通項目（sec_code / obligation_date）は書類単位で数えます。
    提出者ごとの項目（filer_edinet_code / is_corporation / holding_ratio /
    purpose）は提出者ごとに数え、項目名に提出者名を付けます
    （例: ``holding_ratio[株式会社ABC]``）。
    ``change_reason`` は変更報告書（report_kind == "change"）の場合のみ数えます。
    氏名が取れずに落とした提出者は ``filer_name[<member>]`` として数え、
    提出者が1名も取れなかった場合は ``shareholders`` を数えます。
    """
    missing: list[str] = []
    if not report.sec_code:
        missing.append("sec_code")
    if report.obligation_date is None:
        missing.append("obligation_date")
    if report.report_kind == REPORT_KIND_CHANGE and not report.change_reason:
        missing.append("change_reason")
    for member in report.dropped_holder_members:
        missing.append(f"filer_name[{member}]")
    if not report.shareholders:
        missing.append("shareholders")
    for holder in report.shareholders:
        for field_name in VECTOR_FIELDS:
            if getattr(holder, field_name) is None:
                missing.append(f"{field_name}[{holder.filer_name}]")
    return missing


def extracted_to_event_kwargs(
    report: ExtractedReport,
    holder: ExtractedShareholder,
    *,
    doc_id: str,
    doc_type_code: str,
    sec_code: str,
    submitted_at,
    parent_doc_id: Optional[str] = None,
    doc_description: Optional[str] = None,
    source_document_url: Optional[str] = None,
    extract_version: str = LARGE_SHAREHOLDING_EXTRACT_VERSION,
) -> dict:
    """ExtractedReport + 提出者1名分を LargeShareholdingEvent の kwargs に変換します."""
    return {
        "doc_id": doc_id,
        "doc_type_code": doc_type_code,
        "sec_code": sec_code,
        "submitted_at": submitted_at,
        "obligation_date": report.obligation_date,
        "filer_name": holder.filer_name,
        "filer_edinet_code": holder.filer_edinet_code,
        "is_corporation": holder.is_corporation,
        "holding_ratio": holder.holding_ratio,
        "previous_holding_ratio": holder.previous_holding_ratio,
        "holding_shares": holder.holding_shares,
        "purpose": holder.purpose,
        "change_reason": report.change_reason,
        "report_kind": report.report_kind,
        "is_new": report.is_new,
        "parent_doc_id": parent_doc_id,
        "doc_description": doc_description,
        "source_document_url": source_document_url,
        "source_document": report.source_document,
        "extract_version": extract_version,
    }
