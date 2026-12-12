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

四半期（140）・半期（150）の数値コード自体は、サブスクリプションキー無しでは
`documents.json`（api/v2）を引けず、数値コード一覧表（EDINET コードリスト）も
閲覧サイトのダウンロード機能（GeneXus ポストバック）経由でのみ提供されるため、
本環境からは確定できなかった。そのため四半期・半期は
**docDescription（書類種別の和名）で判定**を主とし、docTypeCode は補助に留める:

- docDescription が「四半期報告書」「半期報告書」（訂正を含む）を名指しする場合は
  数値コードに依存せず quarterly / semiannual として扱う。
- 数値コード 140 / 150 は、他から確認できるまでは参考値として併記するのみで、
  判定は docDescription を優先する（自己完結なコメントで明記）。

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

# 数値コード（docTypeCode）。120/130 は確定、140/150 は参考値（判定は docDescription 優先）。
DOC_TYPE_ANNUAL = "120"
DOC_TYPE_ANNUAL_CORRECTION = "130"
DOC_TYPE_QUARTERLY = "140"  # 参考値（コードリスト未確認のため判定には使わない）
DOC_TYPE_SEMIANNUAL = "150"  # 参考値（同上）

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
    4. docTypeCode == "120"/"130"、または docDescription が有価証券報告書 → annual
    5. それ以外（数値コードのみ等）→ None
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
    if _ANNUAL_KEYWORD in description:
        return REPORT_TYPE_ANNUAL
    return None


def effective_doc_id(doc: Dict[str, Any]) -> str:
    """保存先の doc_id を返す.

    訂正報告書（docTypeCode=130 相当）は `parentDocID` があれば親の doc_id を返し、
    親書類の値を上書きする。親が無い場合は自身の docID を返す（取り込む）。
    """
    doc_id = str(doc.get("docID") or "")
    description = str(doc.get("docDescription") or "")
    code = str(doc.get("docTypeCode") or "")
    is_correction = code == DOC_TYPE_ANNUAL_CORRECTION or _CORRECTION_KEYWORD in description
    if is_correction:
        parent = doc.get("parentDocID")
        if parent:
            return str(parent)
    return doc_id


__all__ = [
    "DOC_TYPE_ANNUAL",
    "DOC_TYPE_ANNUAL_CORRECTION",
    "DOC_TYPE_QUARTERLY",
    "DOC_TYPE_SEMIANNUAL",
    "REPORT_TYPE_ANNUAL",
    "REPORT_TYPE_QUARTERLY",
    "REPORT_TYPE_SEMIANNUAL",
    "effective_doc_id",
    "is_withdrawn",
    "report_type_for_doc",
]
