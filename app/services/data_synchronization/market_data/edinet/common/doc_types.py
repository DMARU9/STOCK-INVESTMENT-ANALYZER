"""EDINET 書類種別（docTypeCode）と報告書種別（report_type）の対応.

EDINET API の `documents.json` レスポンスが持つ `docTypeCode`（3桁文字列）をもとに、
対象書類の判定と `report_type`（annual / quarterly / semiannual）の決定を行う。

コード体系の出典（2026-12-12 確認）:
- 120=有価証券報告書 / 130=訂正有価証券報告書:
  本リポジトリの既存コード・テスト・EDINET 有価証券報告書の公知の定義。
  EDINET タクソノミ（2026-12-01）の jpdei_cor に
  `AmendmentAnnualSecuritiesReport` 等の要素があり、有価証券報告書（120）と
  訂正有価証券報告書（130）の対が存在する。
- 四半期・半期の書類種別そのもの（四半期報告書・半期報告書および各訂正報告書）が
  EDINET の開示対象であること: EDINET 閲覧サイト「書類詳細検索」
  (https://disclosure2.edinet-fsa.go.jp/weee0050.aspx) の書類種別チェックボックス
  （有価証券報告書／訂正有価証券報告書／四半期報告書／訂正四半期報告書／
  半期報告書／訂正半期報告書 ...）で確認済み。

四半期・半期の数値コードは、2026-12-13 のパイロット実測で実書類により
確定した（140=四半期、150=訂正四半期、160=半期、170=訂正半期）。
PR8 の「半期=150」は誤りだった。是正後は docDescription 優先を維持しつつ、
数値コードだけでも annual / quarterly / semiannual を判定できる。

訂正報告書の扱い:
- `parentDocID` が親書類の docID を示す。訂正報告書は親書類の
  `edinet_document` 行（doc_id=親）の値で上書きする（財務テーブルは
  doc_id 経由で親行に紐付くため自然に上書きされる）。
- 親が未取得の場合でも訂正報告書は取り込み、親 doc_id の行を新規作成する
  （後から親が取得されても upsert で同一行に収束する）。

取下げ:
- `withdrawalStatus` が「取下げ」を含む書類は取り下げ済みであり対象から除外する。
  企業コードリスト（EDINET コードリスト）でも
  `withdrawn` フラグが取下げ済みを示す。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# 数値コード（docTypeCode）。実書類で確認済みの実値（2026-12-13 パイロット実測）。
# PR8 の「半期=150」は誤りであり、150 は訂正四半期、160 が半期である。
DOC_TYPE_ANNUAL = "120"
DOC_TYPE_ANNUAL_CORRECTION = "130"
DOC_TYPE_QUARTERLY = "140"
DOC_TYPE_QUARTERLY_CORRECTION = "150"
DOC_TYPE_SEMIANNUAL = "160"
DOC_TYPE_SEMIANNUAL_CORRECTION = "170"

CORRECTION_DOC_TYPES = frozenset(
    {DOC_TYPE_ANNUAL_CORRECTION, DOC_TYPE_QUARTERLY_CORRECTION, DOC_TYPE_SEMIANNUAL_CORRECTION}
)

REPORT_TYPE_ANNUAL = "annual"
REPORT_TYPE_QUARTERLY = "quarterly"
REPORT_TYPE_SEMIANNUAL = "semiannual"

# docDescription による判定（訂正を含む）。「訂正」を先に除いてから種別を決める。
_QUARTERLY_KEYWORD = "四半期報告書"
_SEMIANNUAL_KEYWORD = "半期報告書"
_ANNUAL_KEYWORD = "有価証券報告書"
_CORRECTION_KEYWORD = "訂正"
_BENEFICIARY_KEYWORD = "受益証券"  # 従来どおり除外（投資信託の受益証券報告書等）


def is_withdrawn(doc: Dict[str, Any]) -> bool:
    """書類が取下げ済みかどうか（withdrawalStatus に「取下げ」を含む）."""
    status = doc.get("withdrawalStatus")
    return status is not None and "取下げ" in str(status)


def report_type_for_doc(doc: Dict[str, Any]) -> Optional[str]:
    """docTypeCode / docDescription から報告書種別を決める（対象外は None）.

    判定順序:
    1. 取下げ済み → None（除外）
    2. 受益証券報告書 → None（従来どおり除外）
    3. docDescription が四半期報告書 → quarterly / 半期報告書 → semiannual
       （訂正の有無を問わず同じ種別）
    4. docTypeCode が実値コード（120/130/140/150/160/170）→ 対応する種別
    5. docDescription が有価証券報告書 → annual
    6. それ以外 → None
    """
    if is_withdrawn(doc):
        return None

    description = str(doc.get("docDescription") or "")
    if _BENEFICIARY_KEYWORD in description:
        return None

    code = str(doc.get("docTypeCode") or "")

    if _QUARTERLY_KEYWORD in description:
        return REPORT_TYPE_QUARTERLY
    if _SEMIANNUAL_KEYWORD in description:
        return REPORT_TYPE_SEMIANNUAL
    if code in (DOC_TYPE_ANNUAL, DOC_TYPE_ANNUAL_CORRECTION):
        return REPORT_TYPE_ANNUAL
    if code in (DOC_TYPE_QUARTERLY, DOC_TYPE_QUARTERLY_CORRECTION):
        return REPORT_TYPE_QUARTERLY
    if code in (DOC_TYPE_SEMIANNUAL, DOC_TYPE_SEMIANNUAL_CORRECTION):
        return REPORT_TYPE_SEMIANNUAL
    if _ANNUAL_KEYWORD in description:
        return REPORT_TYPE_ANNUAL
    return None


def effective_doc_id(doc: Dict[str, Any]) -> str:
    """保存先の doc_id を返す.

    訂正報告書（docTypeCode=130/150/170 相当）は `parentDocID` があれば親の doc_id を返し、
    親書類の値を上書きする。親が無い場合は自身の docID を返す（取り込む）。
    """
    doc_id = str(doc.get("docID") or "")
    description = str(doc.get("docDescription") or "")
    code = str(doc.get("docTypeCode") or "")
    is_correction = code in CORRECTION_DOC_TYPES or _CORRECTION_KEYWORD in description
    if is_correction:
        parent = doc.get("parentDocID")
        if parent:
            return str(parent)
    return doc_id


__all__ = [
    "CORRECTION_DOC_TYPES",
    "DOC_TYPE_ANNUAL",
    "DOC_TYPE_ANNUAL_CORRECTION",
    "DOC_TYPE_QUARTERLY",
    "DOC_TYPE_QUARTERLY_CORRECTION",
    "DOC_TYPE_SEMIANNUAL",
    "DOC_TYPE_SEMIANNUAL_CORRECTION",
    "REPORT_TYPE_ANNUAL",
    "REPORT_TYPE_QUARTERLY",
    "REPORT_TYPE_SEMIANNUAL",
    "effective_doc_id",
    "is_withdrawn",
    "report_type_for_doc",
]
