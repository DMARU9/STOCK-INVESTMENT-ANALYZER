"""JPX「銘柄別信用取引残高」PDF の解析モジュール.

JPX が公開する日次 PDF（``YYYYMMDD_mtall.pdf``）は、銘柄ごとに
「株数 Shs.」行と「金額 Val.」行の2行を持ち、各数值はテキストの座標で
並んでいます。行を y 座標でまとめ、各トークンの x 座標を表ヘッダーの
列位置と照合して列を決めます（``*`` や ``-`` が入るとトークンの並び順が
ずれるため、出現順ではなく座標で判定します）。

列（ヘッダー行の x 座標から決まります）:

    売残高 合計 / 前日比 / 一般信用 / 前日比 / 制度信用 / 前日比
    買残高 合計 / 前日比 / 一般信用 / 前日比 / 制度信用 / 前日比

合計は一般信用＋制度信用と一致します（検算に使用し、不一致は警告に残します）。
``▲`` は直後の数値が負（減少）、``-``・``*`` は値なし（0扱い）です。
"""

from __future__ import annotations

import bisect
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional, Sequence, Tuple

# pdftotext -bbox の XML 名前空間
_XHTML_NS = "{http://www.w3.org/1999/xhtml}"

_CODE_RE = re.compile(r"\d{3}[0-9A-Z]\d")  # 13010, 137A0 など5桁
_ISIN_RE = re.compile(r"[A-Z]{2}[A-Z0-9]{9}\d")  # JP3257200000 など
_NUM_RE = re.compile(r"[\d,]+")
_DATE_SLASH_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})")

_NEGATIVE_SIGN = "▲"
_NULL_VALUES = ("-", "*")

#: 列キー（売→買、合計→一般信用→制度信用の順）
COL_SELL_TOTAL = "sell_total"
COL_SELL_NEGOTIABLE = "sell_negotiable"
COL_SELL_STANDARDIZED = "sell_standardized"
COL_BUY_TOTAL = "buy_total"
COL_BUY_NEGOTIABLE = "buy_negotiable"
COL_BUY_STANDARDIZED = "buy_standardized"
#: 前日比の列（残高の蓄積には使わないが、列の対応確認に使う）
COL_SELL_TOTAL_CHANGE = "sell_total_change"
COL_BUY_TOTAL_CHANGE = "buy_total_change"

#: 数値セルの右端 x 座標と列キーの対応。
#: JPX の表は数値を右寄せで描画するため、右端が列の識別子になります
#: （2026-12-15 の PDF 全 109 ページ・全株数行で右端は一定: 291, 332, ...）。
#: レイアウトが変わった場合は検算不一致・列欠損の警告として現れます。
_COLUMN_RIGHT_EDGES: Tuple[Tuple[float, str], ...] = (
    (291, COL_SELL_TOTAL),
    (332, COL_SELL_TOTAL_CHANGE),
    (404, COL_BUY_TOTAL),
    (446, COL_BUY_TOTAL_CHANGE),
    (518, COL_SELL_NEGOTIABLE),
    (559, COL_SELL_NEGOTIABLE + "_change"),
    (601, COL_SELL_STANDARDIZED),
    (642, COL_SELL_STANDARDIZED + "_change"),
    (684, COL_BUY_NEGOTIABLE),
    (725, COL_BUY_NEGOTIABLE + "_change"),
    (766, COL_BUY_STANDARDIZED),
    (808, COL_BUY_STANDARDIZED + "_change"),
)

#: 右端の照合の許容幅（pt）。右端は整数で一定のため小さくてよい。
_COLUMN_TOLERANCE = 3.0

#: 銘柄コード列の x 座標の下限。コードは約 182 から始まり、
#: ヘッダー行の列見出しコード列（x<180）と区別します。
_CODE_COLUMN_MIN_X = 180.0


@dataclass(frozen=True)
class MarginIssueRow:
    """1銘柄分の信用取引残高（1株・1円単位）."""

    sec_code: str
    isin_code: Optional[str]
    # 信用買い残（合計）・信用売り残（合計）
    margin_buy_shares: int
    margin_buy_value: int
    margin_sell_shares: int
    margin_sell_value: int
    # 内訳（一般信用・制度信用）
    negotiable_buy_shares: int = 0
    negotiable_sell_shares: int = 0
    standardized_buy_shares: int = 0
    standardized_sell_shares: int = 0
    negotiable_buy_value: int = 0
    negotiable_sell_value: int = 0
    standardized_buy_value: int = 0
    standardized_sell_value: int = 0
    # 解析時の注意（欠損・非数値・検算不一致など）
    warnings: Tuple[str, ...] = field(default_factory=tuple)


@dataclass
class MtallParseResult:
    """1つの PDF（XML）全体の解析結果."""

    target_date: Optional[date]
    published_at: Optional[date]
    issues: List[MarginIssueRow]
    page_count: int
    warnings: List[str]


@dataclass
class _Token:
    """1つのテキスト片（x 座標付き）."""

    x: float
    x_max: float
    text: str


@dataclass
class _RowTokens:
    """y 座標でまとめた1行分のトークン."""

    y: float
    tokens: List[_Token]

    @property
    def texts(self) -> List[str]:
        """テキスト列を返します."""
        return [t.text for t in self.tokens]

    def first_index(self, token: str) -> int:
        try:
            return self.texts.index(token)
        except ValueError:
            return -1


def _rows_from_page(page: ET.Element) -> List[_RowTokens]:
    """ページ要素から y 座標ごとのトークン行を作ります."""
    rows: Dict[float, List[_Token]] = {}
    for word in page.iter(f"{_XHTML_NS}word"):
        text = (word.text or "").strip()
        if not text:
            continue
        rows.setdefault(round(float(word.get("yMin", "0"))), []).append(
            _Token(
                x=float(word.get("xMin", "0")),
                x_max=float(word.get("xMax", "0")),
                text=text,
            )
        )
    return [
        _RowTokens(y=y, tokens=sorted(tokens, key=lambda t: t.x))
        for y, tokens in sorted(rows.items())
    ]


def _is_isin(text: str) -> bool:
    """ISIN 形式かつチェックディジット（Luhn）が正しいかを判定します.

    形式だけの照合では ``BELLSYSTEM24`` のような12文字の社名も一致してしまう
    ため、ISIN の末尾チェックディジットで本物の ISIN と区別します。
    """
    if not _ISIN_RE.fullmatch(text):
        return False
    digits = "".join(
        c if c.isdigit() else str(ord(c) - 55) for c in text
    )
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _find_date(texts: Sequence[str], pattern: re.Pattern[str]) -> Optional[date]:
    for text in texts:
        m = pattern.search(text)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _find_all_dates(texts: Sequence[str], pattern: re.Pattern[str]) -> List[date]:
    """行内の全テキストから日付を出現順に取り出します（重複は除く）."""
    found: List[date] = []
    for text in texts:
        for m in pattern.finditer(text):
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if d not in found:
                found.append(d)
    return found


def _assign_columns(row: _RowTokens, start_index: int) -> Dict[str, Optional[int]]:
    """行の数値トークンを、右端 x 座標で列へ割り当てます.

    Args:
        row: 対象行
        start_index: 数値列が始まるテキスト位置

    Returns:
        dict[str, Optional[int]]: 列キー→値（``-``・``*`` は None、未割当は存在しない）
    """
    values: Dict[str, Optional[int]] = {}
    negative = False
    edges = [e for e, _ in _COLUMN_RIGHT_EDGES]
    for token in row.tokens[start_index:]:
        text = token.text
        if text == _NEGATIVE_SIGN:
            negative = True
            continue
        if text in _NULL_VALUES:
            key = _column_for_right_edge(token.x_max, edges)
            if key is not None:
                values.setdefault(key, None)
            negative = False
            continue
        if not _NUM_RE.fullmatch(text):
            continue
        value = int(text.replace(",", ""))
        if negative:
            value = -value
            negative = False
        key = _column_for_right_edge(token.x_max, edges)
        if key is None:
            continue
        values.setdefault(key, value)
    return values


def _column_for_right_edge(
    right_edge: float, edges: List[float]
) -> Optional[str]:
    """右端 x 座標に最も近い列キーを返します（許容幅を超える場合は None）."""
    idx = bisect.bisect_left(edges, right_edge)
    best: Optional[Tuple[float, str]] = None
    for candidate in (idx - 1, idx):
        if 0 <= candidate < len(_COLUMN_RIGHT_EDGES):
            edge, key = _COLUMN_RIGHT_EDGES[candidate]
            diff = abs(edge - right_edge)
            if diff <= _COLUMN_TOLERANCE and (best is None or diff < best[0]):
                best = (diff, key)
    return best[1] if best is not None else None


def _value(values: Dict[str, Optional[int]], key: str) -> int:
    value = values.get(key)
    return 0 if value is None else value


def _issue_row_from_pair(
    shs: Optional[_RowTokens], val: Optional[_RowTokens], code: str
) -> MarginIssueRow:
    """株数行と金額行のペアから1銘柄分の残高を組み立てます."""
    warnings: List[str] = []
    if shs is None:
        warnings.append(f"missing_shares_row:{code}")
    if val is None:
        warnings.append(f"missing_value_row:{code}")

    def nums(row: Optional[_RowTokens]) -> Dict[str, Optional[int]]:
        if row is None:
            return {}
        isin_i = next(
            (i for i, t in enumerate(row.texts) if _is_isin(t)), -1
        )
        kind_i = row.first_index("株数")
        if kind_i < 0:
            kind_i = row.first_index("金額")
        start = max(isin_i, kind_i) + 1
        return _assign_columns(row, start)

    shs_nums = nums(shs)
    val_nums = nums(val)

    # 必須列の欠損を警告（* や - は 0 扱いにするが、列自体が無ければ欠損）
    if shs is not None:
        for key in (
            COL_SELL_TOTAL,
            COL_BUY_TOTAL,
            COL_SELL_NEGOTIABLE,
            COL_SELL_STANDARDIZED,
            COL_BUY_NEGOTIABLE,
            COL_BUY_STANDARDIZED,
        ):
            if key not in shs_nums:
                warnings.append(f"missing_column:shares:{key}:{code}")
    if val is not None:
        for key in (COL_SELL_TOTAL, COL_BUY_TOTAL):
            if key not in val_nums:
                warnings.append(f"missing_column:value:{key}:{code}")

    # 検算: 合計 = 一般信用 + 制度信用
    if shs is not None and all(
        k in shs_nums
        for k in (
            COL_SELL_TOTAL,
            COL_SELL_NEGOTIABLE,
            COL_SELL_STANDARDIZED,
            COL_BUY_TOTAL,
            COL_BUY_NEGOTIABLE,
            COL_BUY_STANDARDIZED,
        )
    ):
        sell_ok = abs(_value(shs_nums, COL_SELL_TOTAL)) == abs(
            _value(shs_nums, COL_SELL_NEGOTIABLE)
        ) + abs(_value(shs_nums, COL_SELL_STANDARDIZED))
        buy_ok = abs(_value(shs_nums, COL_BUY_TOTAL)) == abs(
            _value(shs_nums, COL_BUY_NEGOTIABLE)
        ) + abs(_value(shs_nums, COL_BUY_STANDARDIZED))
        if not (sell_ok and buy_ok):
            warnings.append(f"shares_total_mismatch:{code}")

    isin: Optional[str] = None
    for row in (shs, val):
        if row is None:
            continue
        isin = next((t for t in row.texts if _is_isin(t)), None)
        if isin:
            break

    return MarginIssueRow(
        sec_code=code,
        isin_code=isin,
        margin_buy_shares=_value(shs_nums, COL_BUY_TOTAL),
        margin_buy_value=_value(val_nums, COL_BUY_TOTAL),
        margin_sell_shares=_value(shs_nums, COL_SELL_TOTAL),
        margin_sell_value=_value(val_nums, COL_SELL_TOTAL),
        negotiable_buy_shares=_value(shs_nums, COL_BUY_NEGOTIABLE),
        negotiable_sell_shares=_value(shs_nums, COL_SELL_NEGOTIABLE),
        standardized_buy_shares=_value(shs_nums, COL_BUY_STANDARDIZED),
        standardized_sell_shares=_value(shs_nums, COL_SELL_STANDARDIZED),
        negotiable_buy_value=_value(val_nums, COL_BUY_NEGOTIABLE),
        negotiable_sell_value=_value(val_nums, COL_SELL_NEGOTIABLE),
        standardized_buy_value=_value(val_nums, COL_BUY_STANDARDIZED),
        standardized_sell_value=_value(val_nums, COL_SELL_STANDARDIZED),
        warnings=tuple(warnings),
    )


def parse_mtall_bbox_xml(xml_text: str) -> MtallParseResult:
    """``pdftotext -bbox`` の XML を解析して銘柄別残高を取り出します.

    Args:
        xml_text: ``pdftotext -bbox`` 出力（XHTML）

    Returns:
        MtallParseResult: 対象日・公表日・銘柄行の一覧

    Raises:
        ValueError: XML として解釈できない場合
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:  # pragma: no cover - 壊れた XML は通常来ない
        raise ValueError(f"invalid bbox XML: {exc}") from exc

    pages = list(root.iter(f"{_XHTML_NS}page"))
    target_date: Optional[date] = None
    published_at: Optional[date] = None
    # 株数行と金額行はページ境界をまたぐことがあるため、ページ横断で対にする
    shs_by_code: Dict[str, _RowTokens] = {}
    val_by_code: Dict[str, _RowTokens] = {}
    warnings: List[str] = []

    for page_no, page in enumerate(pages, start=1):
        rows = _rows_from_page(page)
        if page_no == 1:
            # 表紙: 同一行に「対象日 申込み現在 … 公表日」が並ぶ。
            # 申込み現在を含む行の最初の日付を対象日、次の日付を公表日とする。
            for row in rows:
                joined = " ".join(row.texts)
                if "申込み現在" not in joined and "application" not in joined.lower():
                    continue
                dates = _find_all_dates(row.texts, _DATE_SLASH_RE)
                if dates:
                    target_date = dates[0]
                    if len(dates) > 1:
                        published_at = dates[1]
                break
            if target_date is None:
                warnings.append("target_date_not_found")

        for row in rows:
            isin_i = next(
                (i for i, t in enumerate(row.texts) if _is_isin(t)), -1
            )
            if isin_i < 0:
                continue
            # コードは ISIN の近傍（同じセル列。受益証券などの種別語が
            # 間に入ることがある）にある。列見出しのコード列（x<180）は
            # ヘッダー行のものなので候補から除く。
            code = None
            for token in reversed(row.tokens[:isin_i]):
                if _CODE_RE.fullmatch(token.text) and token.x >= _CODE_COLUMN_MIN_X:
                    code = token.text
                    break
            if code is None:
                warnings.append(f"page{page_no}:isin_without_code")
                continue
            if "株数" in row.texts:
                if code in shs_by_code:
                    warnings.append(f"page{page_no}:duplicate_shares_row:{code}")
                shs_by_code[code] = row
            elif "金額" in row.texts:
                if code in val_by_code:
                    warnings.append(f"page{page_no}:duplicate_value_row:{code}")
                val_by_code[code] = row

    issues: Dict[str, MarginIssueRow] = {}
    for code in list(shs_by_code) + [c for c in val_by_code if c not in shs_by_code]:
        issues[code] = _issue_row_from_pair(
            shs_by_code.get(code), val_by_code.get(code), code
        )

    # 銘柄単位の警告（欠損列・行欠落・検算不一致など）を全体の警告へ合流させる。
    # 残すのは行ごとに留めると保存側（parse_note 等）で見えなくなるため。
    for code in sorted(issues):
        warnings.extend(issues[code].warnings)

    if not issues:
        warnings.append("no_issue_rows")

    return MtallParseResult(
        target_date=target_date,
        published_at=published_at,
        issues=list(issues.values()),
        page_count=len(pages),
        warnings=warnings,
    )


def published_datetime(published_date: Optional[date], fallback: datetime) -> datetime:
    """公表日から公表日時を決めます（時刻不明のため 16:00 とします）.

    JPX の公表は申込日の翌営業日の夕方のため、日付のみ判明した場合は
    16:00 を公表時刻として扱います。日付不明の場合は取得日時を使います。

    Args:
        published_date: PDF 表紙から読み取った公表日
        fallback: 公表日が不明なときに使う日時（取得日時）

    Returns:
        datetime: 公表日時
    """
    if published_date is None:
        return fallback
    return datetime(published_date.year, published_date.month, published_date.day, 16, 0)
