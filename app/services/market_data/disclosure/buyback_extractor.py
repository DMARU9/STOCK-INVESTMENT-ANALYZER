"""自己株式取得開示（PDF本文）からの抽出器.

自己株式開示には XBRL が存在しません（2026-12-15 実測: やのしん TDnet API
直近500件中、自己株式関連開示の ``url_xbrl`` は常に null）。そのため
抽出元は PDF 本文（``pdftotext -layout`` のテキスト）と表題です。

実データでの確認根拠（2026-12-15、やのしん TDnet API 経由で取得した
実開示 PDF 5件で確認。ラベル・単位はすべて実在を確認したもののみ）:

- 取得枠決定（decision）: 「取得に係る事項の内容」節の (2) 取得し得る株式の
  総数（株・上限）／ (3) 株式の取得価額の総額（円上限、または百万円上限で
  表示される場合あり）／ (4) 取得期間（``YYYY年M月D日〜YYYY年M月D日``）／
  (5) 取得方法。割合は (2) の括弧内（発行済株式総数に対する割合：X%）。
- 取得状況（status）: 当該期間の (2)(3)(4) と、直近決議の枠 (2)(3)(4)、
  および累計節（「上記取締役会決議に基づき取得した自己株式の累計
  (YYYY年M月D日現在)」の (1)(2)）。累計節の見出しは会社ごとに揺れます
  （「累計」「合計」等）。
- 取得終了（completion）: 表題に「取得終了」を含み、本文に終了の明記がある
  開示（status を兼ねます）。``is_completed=True`` として保持します。
- 消却（cancellation）: 「消却する株式の数」「消却後の発行済株式総数」
  「消却予定日」のラベル行。

PDF テキスト変換には標準オペレーティングシステムの ``pdftotext``
（poppler-utils）を使います。Python 側の PDF ライブラリは導入しません
（依存を増やさず、決算短信 XBRL と同じ「生データ→抽出」の分離を保ちます）。
``pdf_to_text`` 関数を注入可能にし、テストでは実 PDF の変換結果テキストを
直接フィクスチャとして使います。

抽出できない項目は欠損として数えます（黙って落としません）。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

from app.models.market_data.disclosure.buyback_disclosure import (
    BUYBACK_EXTRACT_VERSION,
    KIND_CANCELLATION,
    KIND_COMPLETION,
    KIND_DECISION,
    KIND_OTHER,
    KIND_STATUS,
)
from app.models.market_data.disclosure.disclosure_event import (
    CATEGORY_BUYBACK_DECISION,
    CATEGORY_BUYBACK_STATUS,
    CATEGORY_OTHER,
)

# 欠損として数える項目（種類別に必須となる項目のみを数えます）。
DECISION_REQUIRED_FIELDS = (
    "authorized_shares",
    "authorized_amount_yen",
    "authorized_period_start",
    "authorized_period_end",
)
STATUS_REQUIRED_FIELDS = (
    "period_shares",
    "period_amount_yen",
    "period_start",
    "period_end",
    "cumulative_shares",
    "cumulative_amount_yen",
    "cumulative_asof",
)
CANCELLATION_REQUIRED_FIELDS = (
    "cancellation_shares",
    "issued_shares_after",
)


@dataclass
class ExtractedBuyback:
    """自己株式開示から抽出された中身."""

    kind: str = KIND_OTHER
    category: str = CATEGORY_OTHER
    authorized_shares: Optional[int] = None
    authorized_amount_yen: Optional[int] = None
    authorized_period_start: Optional[date] = None
    authorized_period_end: Optional[date] = None
    authorized_ratio_pct: Optional[float] = None
    period_shares: Optional[int] = None
    period_amount_yen: Optional[int] = None
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    cumulative_shares: Optional[int] = None
    cumulative_amount_yen: Optional[int] = None
    cumulative_asof: Optional[date] = None
    progress_ratio: Optional[float] = None
    is_completed: bool = False
    cancellation_shares: Optional[int] = None
    issued_shares_after: Optional[int] = None
    cancellation_date: Optional[date] = None
    acquisition_method: Optional[str] = None
    source_section: Optional[str] = None


@dataclass
class BuybackExtractionResult:
    """自己株式開示の抽出結果。欠損項目を明示的に数えます."""

    buyback: Optional[ExtractedBuyback] = None
    missing_fields: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """抽出が成功したかどうか（本文が読み取れ error が無いこと）."""
        return self.buyback is not None and self.error is None

    @property
    def missing_count(self) -> int:
        """欠損項目の件数."""
        return len(self.missing_fields)


# 取得PDFバイト列 -> テキスト の変換関数（注入可能）。
PdfToTextFunc = Callable[[bytes], str]


def pdf_to_text_default(pdf_bytes: bytes) -> str:
    """pdftotext（poppler-utils）で PDF バイト列をテキスト化します.

    Raises:
        RuntimeError: pdftotext が無い／変換に失敗した場合
    """
    if shutil.which("pdftotext") is None:
        raise RuntimeError("pdftotext not found (install poppler-utils)")
    proc = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=pdf_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"pdftotext failed: {proc.stderr.decode('utf-8', errors='ignore')[:200]}"
        )
    return proc.stdout.decode("utf-8", errors="ignore")


def normalize_text(text: str) -> str:
    """PDF テキストを正規化します（全角英数→半角、括弧統一）."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("（", "(").replace("）", ")")
    return normalized


def _parse_int_token(token: str) -> Optional[int]:
    """カンマ区切りの整数トークンを int にします。"""
    token = token.strip().replace(",", "")
    if not token:
        return None
    try:
        return int(float(token)) if "." in token else int(token)
    except ValueError:
        return None


def _parse_date_ymd(year: str, month: str, day: str) -> Optional[date]:
    """年・月・日文字列を date に変換します（失敗時は None）."""
    try:
        return date(int(year), int(month), int(day))
    except (ValueError, TypeError):
        return None


_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def _find_dates(text: str) -> list[date]:
    """テキスト中の和暦形式日付をすべて date に変換します."""
    results: list[date] = []
    for match in _DATE_RE.finditer(text):
        parsed = _parse_date_ymd(match.group(1), match.group(2), match.group(3))
        if parsed is not None:
            results.append(parsed)
    return results


def _find_number_near(lines: list[str], start_idx: int, pattern: str) -> Optional[int]:
    """ラベル行の数値を探します（値が次行、または直前の行に回るレイアウト対応）."""
    regex = re.compile(pattern)
    # 値がラベル行より上（直前3行）に印字されるレイアウト（park24型）に対応します。
    for idx in range(max(0, start_idx - 3), start_idx):
        match = regex.search(lines[idx])
        if match:
            value = _parse_int_token(match.group(1))
            if value is not None:
                return value
    # 当該行から後ろ5行以内を探索します。
    for idx in range(start_idx, min(len(lines), start_idx + 6)):
        line = lines[idx]
        match = regex.search(line)
        if match:
            value = _parse_int_token(match.group(1))
            if value is not None:
                return value
        if idx == start_idx and "取得し得る株式の総数" in line:
            continue
    return None


def _squeeze_spaces(text: str) -> str:
    """全角・半角スペースを除去します（全角スペース区切りのラベル対応）."""
    return text.replace("\u3000", "").replace(" ", "")


def _find_label_line(lines: list[str], label: str, *, start: int = 0) -> Optional[int]:
    """指定ラベルを含む行のインデックスを返します（最初に一致した行）."""
    squeezed_label = _squeeze_spaces(label)
    for idx in range(start, len(lines)):
        if squeezed_label in _squeeze_spaces(lines[idx]):
            return idx
    return None


def _section_bounds(lines: list[str]) -> dict[str, tuple[int, int]]:
    """本文の主要節（取得状況／累計／ご参考）の行範囲を返します.

    節見出しの表記揺れに対応します（実測: 「1. 自己株式の取得状況」、
    jig.jp型の見出し無し形式、累計見出しが本文中に現れる形式）。
    節境界は見出し行で決め、累計節は見出し行の直後から数値行を含みます。
    """
    bounds: dict[str, tuple[int, int]] = {}
    n = len(lines)
    status_start = None
    cumulative_start = None
    reference_start = None
    decision_start = None
    for idx, line in enumerate(lines):
        squeezed = _squeeze_spaces(line.strip())
        if decision_start is None and "取得に係る事項の内容" in squeezed:
            decision_start = idx
        if status_start is None and re.search(r"^\d+\.自己株式の取得状況", squeezed):
            status_start = idx
        if (
            status_start is None
            and squeezed.startswith("(1)取得対象株式の種類")
            and idx > 0
        ):
            # 見出し行が無い形式（jig.jp型）も取得状況節として扱います。
            # ただし (1)取得対象株式の種類 は枠再掲節にも現れるため、
            # 直前に「取得状況に関するお知らせ」等の状況開示であることを確認します。
            head_window = "".join(lines[max(0, idx - 30) : idx])
            if "取得状況" in head_window:
                status_start = idx
        # 累計見出し（jig.jp型: 「2. ...累計(YYYY年M月D日現在)」）。
        if (
            cumulative_start is None
            and "累計" in squeezed
            and ("現在" in squeezed or "に基づき取得した" in squeezed)
        ):
            cumulative_start = idx
        if reference_start is None and "ご参考" in squeezed:
            reference_start = idx
    # 累計節（りそな型）: 「2. 自己株式の取得終了」見出しの次行から累計数値が始まります。
    # 見出し行自体は節の先頭として保持し、基準日は見出し直前節の期間終了日で補完します（下記）。
    if cumulative_start is None and status_start is not None:
        for idx in range(status_start, n):
            squeezed = _squeeze_spaces(lines[idx].strip())
            if re.search(r"^\d+\.自己株式の取得終了", squeezed):
                cumulative_start = idx
                break
    if decision_start is not None:
        bounds["decision"] = (decision_start, reference_start if reference_start is not None else n)
    if status_start is not None:
        end = cumulative_start if cumulative_start is not None else n
        bounds["status"] = (status_start, end)
    if cumulative_start is not None:
        # ご参考節の内側にある累計見出し（jig.jp型）も累計節として扱います。
        end = n
        # ご参考節より後ろの累計は文書末尾までを累計節とします。
        bounds["cumulative"] = (cumulative_start, end)
    if reference_start is not None:
        bounds["reference"] = (reference_start, n)
        # ご参考節内に枠の再掲（決議内容）がある場合は authorized として抽出します。
        # jig.jp型: 「1. YYYY年M月D日開催の取締役会における決議内容」配下の (2)(3)(4)。
        # りそな型: 「YYYY年M月D日開催の取締役会における自己株式取得に関する決議内容」配下。
        # 累計節がご参考節の内側にある場合は、枠節を累計節開始直前までで切ります。
        auth_start = None
        for idx in range(reference_start, n):
            squeezed = _squeeze_spaces(lines[idx].strip())
            if "決議内容" in squeezed and ("取締役会" in squeezed or "自己株式取得" in squeezed):
                auth_start = idx
                break
        if auth_start is not None:
            auth_end = (
                cumulative_start
                if cumulative_start is not None and cumulative_start > auth_start
                else n
            )
            bounds["reference_authorization"] = (auth_start, auth_end)
    return bounds


def _slice(lines: list[str], bounds: dict[str, tuple[int, int]], key: str) -> list[str]:
    """節の行範囲を切り出します（無ければ空リスト）."""
    if key not in bounds:
        return []
    lo, hi = bounds[key]
    return lines[lo:hi]


def _find_amount_line(lines: list[str]) -> Optional[int]:
    """取得価額の総額のラベル行を探します（「株式の」有無の揺れ対応）."""
    idx = _find_label_line(lines, "株式の取得価額の総額")
    if idx is None:
        idx = _find_label_line(lines, "取得価額の総額")
    return idx


def _parse_amount_at(lines: list[str], amount_idx: int) -> Optional[int]:
    """ラベル行から金額（円／百万円／億円）を円に正規化して返します."""
    amount_yen = _find_number_near(lines, amount_idx, r"([\d,]{1,})\s*円")
    if amount_yen is not None:
        return amount_yen
    amount_m = _find_number_near(lines, amount_idx, r"([\d,]+)\s*百万円")
    if amount_m is not None:
        return amount_m * 1_000_000
    amount_oku = _find_number_near(lines, amount_idx, r"([\d,]+(?:\.\d+)?)\s*億円")
    if amount_oku is not None:
        return int(amount_oku * 100_000_000)
    return None


def _parse_authorized_block(
    lines: list[str], extracted: ExtractedBuyback
) -> None:
    """取得し得る株式の総数／取得価額の総額／取得期間／取得方法を抽出します."""
    shares_idx = _find_label_line(lines, "取得し得る株式の総数")
    if shares_idx is None:
        # りそな型の再掲: 「取得する株式の総数」
        shares_idx = _find_label_line(lines, "取得する株式の総数")
    if shares_idx is not None:
        extracted.authorized_shares = _find_number_near(
            lines, shares_idx, r"([\d,]{1,})\s*株"
        )
        # 割合はラベル行と直後2行の括弧内「割合：X%」から探します。
        window = "".join(lines[shares_idx : shares_idx + 3])
        ratio_match = re.search(r"割合[^0-9]*?([\d]+\.?\d*)\s*%", window)
        if ratio_match:
            try:
                extracted.authorized_ratio_pct = float(ratio_match.group(1))
            except ValueError:
                pass

    amount_idx = _find_amount_line(lines)
    if amount_idx is not None:
        extracted.authorized_amount_yen = _parse_amount_at(lines, amount_idx)

    period_idx = _find_label_line(lines, "取得期間")
    if period_idx is not None:
        window = "".join(lines[period_idx : period_idx + 3])
        dates = _find_dates(window)
        if len(dates) >= 2:
            extracted.authorized_period_start, extracted.authorized_period_end = dates[0], dates[1]

    method_idx = _find_label_line(lines, "取得方法")
    if method_idx is not None:
        parts: list[str] = []
        # ラベル行の残りと直後2行を連結します（改行折返し対応）。
        first = lines[method_idx].split("取得方法", 1)[-1].strip()
        if first:
            parts.append(first)
        for idx in range(method_idx + 1, min(len(lines), method_idx + 3)):
            text = lines[idx].strip()
            if not text:
                continue
            if text.startswith("(") and re.match(r"^\(\d+\)", text):
                break
            parts.append(text)
        method = " ".join(parts).strip()
        extracted.acquisition_method = method[:500] if method else None


def _parse_status_block(lines: list[str], extracted: ExtractedBuyback) -> None:
    """当該期間の取得実績（(2)(3)(4)）を抽出します.

    当該期間の行見出しは「取得した株式の総数」、枠の再掲は
    「取得し得る株式の総数」です（実測）。
    """
    shares_idx = _find_label_line(lines, "取得した株式の総数")
    if shares_idx is not None:
        extracted.period_shares = _find_number_near(lines, shares_idx, r"([\d,]{1,})\s*株")
    amount_idx = _find_amount_line(lines)
    if amount_idx is not None:
        extracted.period_amount_yen = _parse_amount_at(lines, amount_idx)
    period_idx = _find_label_line(lines, "取得期間")
    if period_idx is not None:
        window = "".join(lines[period_idx : period_idx + 3])
        dates = _find_dates(window)
        if len(dates) >= 2:
            extracted.period_start, extracted.period_end = dates[0], dates[1]


def _parse_cumulative_block(lines: list[str], extracted: ExtractedBuyback) -> None:
    """累計取得実績（(1)(2)）と基準日を抽出します.

    累計の行見出しは「取得した株式の総数」です（実測）。
    基準日は節見出し（「累計(YYYY年M月D日現在)」）の直前行も含めて探します。
    """
    for line in lines:
        dates = _find_dates(line)
        if dates and "現在" in line:
            extracted.cumulative_asof = dates[-1]
            break
    shares_idx = _find_label_line(lines, "取得した株式の総数")
    if shares_idx is not None:
        extracted.cumulative_shares = _find_number_near(lines, shares_idx, r"([\d,]{1,})\s*株")
    amount_idx = _find_amount_line(lines)
    if amount_idx is not None:
        extracted.cumulative_amount_yen = _parse_amount_at(lines, amount_idx)


def _update_progress(extracted: ExtractedBuyback) -> None:
    """枠株数に対する累計進捗率（累計÷枠）を算出します（枠が取れる場合のみ）."""
    if (
        extracted.cumulative_shares is not None
        and extracted.authorized_shares
    ):
        extracted.progress_ratio = extracted.cumulative_shares / extracted.authorized_shares


def extract_buyback_from_text(
    text: str, *, title: str = "", category: str = CATEGORY_OTHER
) -> BuybackExtractionResult:
    """PDF 本文テキスト（pdftotext -layout 結果）から自己株式開示を抽出します.

    Args:
        text: 抽出元 PDF のテキスト（フィクスチャの .txt でも可）
        title: 開示イベントの表題（種類判定用）
        category: 親イベントの分類（buyback_decision / buyback_status / other）

    Returns:
        BuybackExtractionResult（欠損項目を missing_fields に保持）
    """
    if not text.strip():
        return BuybackExtractionResult(error="Empty buyback document text")

    normalized = normalize_text(text)
    lines = normalized.splitlines()
    joined = "\n".join(lines)

    extracted = ExtractedBuyback(category=category)

    # 種類の判定（表題優先、本文で補完します）。
    if "消却" in title:
        extracted.kind = KIND_CANCELLATION
    elif "取得終了" in title:
        extracted.kind = KIND_COMPLETION
    elif category == CATEGORY_BUYBACK_DECISION:
        extracted.kind = KIND_DECISION
    elif category == CATEGORY_BUYBACK_STATUS:
        extracted.kind = KIND_STATUS
    else:
        extracted.kind = KIND_OTHER

    # 取得終了の明記（本文に「取得を終了」等があれば status でも終了として保持）。
    if extracted.kind == KIND_COMPLETION:
        extracted.is_completed = True
    elif re.search(r"取得を終了|取得を終了いたしました|取得終了", joined):
        if extracted.kind == KIND_STATUS:
            extracted.kind = KIND_COMPLETION
            extracted.is_completed = True

    bounds = _section_bounds(lines)

    # 消却開示（ラベル行形式）。
    if extracted.kind == KIND_CANCELLATION or "消却する株式の数" in joined:
        if extracted.kind != KIND_CANCELLATION:
            extracted.kind = KIND_CANCELLATION
        idx = _find_label_line(lines, "消却する株式の数")
        if idx is not None:
            extracted.cancellation_shares = _find_number_near(lines, idx, r"([\d,]{1,})\s*株")
        idx = _find_label_line(lines, "消却後の発行済株式総数")
        if idx is not None:
            extracted.issued_shares_after = _find_number_near(lines, idx, r"([\d,]{1,})\s*株")
        idx = _find_label_line(lines, "消却予定日")
        if idx is not None:
            dates = _find_dates("".join(lines[idx : idx + 2]))
            if dates:
                extracted.cancellation_date = dates[0]
        extracted.source_section = "消却"
        missing = collect_missing_fields(extracted)
        return BuybackExtractionResult(buyback=extracted, missing_fields=missing)

    # decision 節があれば枠として抽出します。
    decision_lines = _slice(lines, bounds, "decision")
    if decision_lines:
        _parse_authorized_block(decision_lines, extracted)
        extracted.source_section = "取得に係る事項の内容"

    # status 節（取得状況）があれば当該期間実績として抽出します。
    status_lines = _slice(lines, bounds, "status")
    if status_lines:
        _parse_status_block(status_lines, extracted)

    # cumulative 節（累計）があれば累計実績として抽出します。
    cumulative_lines = _slice(lines, bounds, "cumulative")
    if cumulative_lines:
        _parse_cumulative_block(cumulative_lines, extracted)
        # 累計見出しに基準日が無い形式（取得終了型）では、当該期間の終了日を基準とします。
        if extracted.cumulative_asof is None and extracted.period_end is not None:
            extracted.cumulative_asof = extracted.period_end
        if extracted.source_section is None:
            extracted.source_section = "累計"

    # ご参考節の枠再掲（決議内容）があれば authorized として抽出します（status型）。
    # これにより累計に対する進捗率（累計÷枠）が算出できます（実測: jig.jp／りそな型）。
    ref_auth_lines = _slice(lines, bounds, "reference_authorization")
    if ref_auth_lines and extracted.authorized_shares is None:
        _parse_authorized_block(ref_auth_lines, extracted)

    if extracted.kind == KIND_DECISION:
        if extracted.source_section is None:
            extracted.source_section = "取得に係る事項の内容"
    elif extracted.kind in (KIND_STATUS, KIND_COMPLETION):
        if extracted.source_section is None:
            extracted.source_section = "自己株式の取得状況"

    _update_progress(extracted)
    missing = collect_missing_fields(extracted)
    return BuybackExtractionResult(buyback=extracted, missing_fields=missing)


def collect_missing_fields(extracted: ExtractedBuyback) -> list[str]:
    """抽出できなかった項目名の一覧を返します（種類別の必須項目）.

    decision は枠4項目、status/completion は当該期間4項目＋累計3項目、
    cancellation は消却2項目を必須として数えます。other は数えません。
    """
    missing: list[str] = []
    if extracted.kind == KIND_DECISION:
        for field_name in DECISION_REQUIRED_FIELDS:
            if getattr(extracted, field_name) is None:
                missing.append(field_name)
    elif extracted.kind in (KIND_STATUS, KIND_COMPLETION):
        for field_name in STATUS_REQUIRED_FIELDS:
            if getattr(extracted, field_name) is None:
                missing.append(field_name)
    elif extracted.kind == KIND_CANCELLATION:
        for field_name in CANCELLATION_REQUIRED_FIELDS:
            if getattr(extracted, field_name) is None:
                missing.append(field_name)
    return missing


def extract_buyback_from_pdf(
    pdf_bytes: bytes,
    *,
    title: str = "",
    category: str = CATEGORY_OTHER,
    pdf_to_text: Optional[PdfToTextFunc] = None,
) -> BuybackExtractionResult:
    """自己株式開示 PDF から中身を抽出します.

    Args:
        pdf_bytes: 取得した PDF のバイト列
        title: 開示イベントの表題
        category: 親イベントの分類
        pdf_to_text: テキスト変換関数（既定は pdftotext）

    Returns:
        BuybackExtractionResult
    """
    if not pdf_bytes:
        return BuybackExtractionResult(error="Empty buyback PDF")
    converter = pdf_to_text or pdf_to_text_default
    try:
        text = converter(pdf_bytes)
    except Exception as exc:  # noqa: BLE001 - 変換失敗は欠損として集計します
        return BuybackExtractionResult(error=f"PDF text conversion failed: {exc}")
    return extract_buyback_from_text(text, title=title, category=category)


def extracted_to_buyback_kwargs(
    extracted: ExtractedBuyback,
    *,
    disclosure_event_id: int,
    sec_code: str,
    disclosed_at,
    source_document_url: Optional[str],
    extract_version: str = BUYBACK_EXTRACT_VERSION,
) -> dict:
    """ExtractedBuyback を BuybackDisclosure の初期化 kwargs に変換します."""
    return {
        "disclosure_event_id": disclosure_event_id,
        "sec_code": sec_code,
        "disclosed_at": disclosed_at,
        "category": extracted.category,
        "kind": extracted.kind,
        "authorized_shares": extracted.authorized_shares,
        "authorized_amount_yen": extracted.authorized_amount_yen,
        "authorized_period_start": extracted.authorized_period_start,
        "authorized_period_end": extracted.authorized_period_end,
        "authorized_ratio_pct": extracted.authorized_ratio_pct,
        "period_shares": extracted.period_shares,
        "period_amount_yen": extracted.period_amount_yen,
        "period_start": extracted.period_start,
        "period_end": extracted.period_end,
        "cumulative_shares": extracted.cumulative_shares,
        "cumulative_amount_yen": extracted.cumulative_amount_yen,
        "cumulative_asof": extracted.cumulative_asof,
        "progress_ratio": extracted.progress_ratio,
        "is_completed": extracted.is_completed,
        "cancellation_shares": extracted.cancellation_shares,
        "issued_shares_after": extracted.issued_shares_after,
        "cancellation_date": extracted.cancellation_date,
        "acquisition_method": extracted.acquisition_method,
        "source_document_url": source_document_url,
        "source_section": extracted.source_section,
        "extract_version": extract_version,
    }
