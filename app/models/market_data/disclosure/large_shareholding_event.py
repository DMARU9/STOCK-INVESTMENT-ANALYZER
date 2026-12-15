"""EDINET 大量保有報告書モデル（large_shareholding_event）.

EDINET 大量保有報告書・変更報告書（書類種別コード 350）および訂正版（360）を、
提出日時（submitted_at）付きで追記専用に蓄積するテーブルです。
訂正版は旧レコードを上書きせず、新レコードとして追加します
（訂正の親書類は ``parent_doc_id`` で参照します）。

書類種別コードの根拠（公式資料）:
- 金融庁 EDINET API 仕様書（Version 2、ESE140206.pdf）4-1 参考資料「書類種別
  コード」表（p.88-89）: 350=大量保有報告書 / 360=訂正大量保有報告書。
  変更報告書は大量保有報告書と同一コード 350 で提出されます（区分は
  ``report_kind`` で保持します）。

区分（report_kind）の取り得る値:
- ``initial``: 大量保有報告書（5%超の新規取得、5%ルールによる初回報告）
- ``change``: 変更報告書（1%以上の増減等による変更報告）
- ``correction``: 訂正大量保有報告書（書類種別コード 360）

``is_new`` は「新規 5% 超の参入イベント」 の判定用フラグです
（report_kind == "initial" のときに True）。アクティビスト判定などの
後段分類はここでは行いません（設計 4-5）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.core.base import Base, SerialPKMixin, TimestampMixin

# report_kind の取り得る値。
REPORT_KIND_INITIAL = "initial"
REPORT_KIND_CHANGE = "change"
REPORT_KIND_CORRECTION = "correction"

ALL_REPORT_KINDS = (REPORT_KIND_INITIAL, REPORT_KIND_CHANGE, REPORT_KIND_CORRECTION)

# 抽出バージョン。概念マッピングや scale/sign 処理を変更したら上げます。
# v2: 保有割合の解釈を「インスタンス小数」に是正（scale 付き表示の二重除算を解消）。
LARGE_SHAREHOLDING_EXTRACT_VERSION = "2"


class LargeShareholdingEvent(SerialPKMixin, TimestampMixin, Base):
    """EDINET 大量保有報告書（large_shareholding_event）.

    テーブル名: large_shareholding_event
    追記専用です。一意制約は付けません（訂正は新レコードとして追加します）。
    重複排除はリポジトリ側で (doc_id, extract_version) により行います。
    1書類が連名提出（提出者＋共同保有者）の場合は提出者ごとに1行を追記します。
    """

    __tablename__ = "large_shareholding_event"

    # EDINET 書類管理番号（documents.json の docID）。同一書類の連名提出は
    # 同一 doc_id の複数行になります（提出者ごとに1行）。
    doc_id: Mapped[str] = mapped_column(String(50), nullable=False)

    # 書類種別コード（350=大量保有報告書・変更報告書 / 360=訂正大量保有報告書）。
    # 公式仕様書 ESE140206.pdf 4-1 参考資料の書類種別コード表で確認済み。
    doc_type_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 対象銘柄（発行者の証券コード。XBRL の SecurityCodeOfIssuer）。
    # documents.json の secCode より優先し、取れなければ secCode を使います。
    sec_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # 提出日時（必須。時点整合の基準。documents.json の submitDateTime）。
    # 時分までしか得られないため分単位で保持します。
    submitted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 報告義務発生日（XBRL の DateWhenFilingRequirementAroseCoverPage）。
    # 取れなければ欠損として数えます（None 許容）。
    obligation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # 提出者・共同保有者の氏名又は名称（XBRL の Name）。
    # 連名提出の場合は提出者ごとに1行になります。
    filer_name: Mapped[str] = mapped_column(String(500), nullable=False)

    # 提出者の EDINET コード（XBRL の EDINETCodeDEI 等。取れなければ欠損）。
    filer_edinet_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # 個人（True）／法人（False）。XBRL の IndividualOrCorporation。
    # 判別できなければ欠損として数えます（None 許容）。
    is_corporation: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    # 合計の株券等保有割合（小数表現。例: 0.1343 = 13.43%）。
    # XBRL インスタンス値は小数で記録されます（表示 % × 10^scale）。
    # scale 無しの % 表示で提出された場合のみ 100 で割って正規化します
    # （J-Quants の TotalShsRatio と同じ規約）。
    holding_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # 直前の報告書に記載された株券等保有割合（小数表現）。
    # XBRL の HoldingRatioOfShareCertificatesEtcPerLastReport。
    # 初回報告（新規）では通常欠損です。
    previous_holding_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # 保有株券等の数（総数、株）。XBRL の TotalNumberOfStocksEtcHeld。
    holding_shares: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    # 保有目的（XBRL の PurposeOfHolding）。全文を保持します。
    # 区分（積極性等）は本文から断定せず、後段分類に委ねます。
    purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 変更報告書の理由（XBRL の ReasonForFilingChangeReportCoverPage）。
    # 変更報告書（change）の場合のみ通常存在します。
    change_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 取得・変更の区分（initial / change / correction）。
    report_kind: Mapped[str] = mapped_column(String(20), nullable=False)

    # 新規 5% 超参入フラグ（report_kind == "initial" のときに True）。
    is_new: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # 訂正対象の親書類の doc_id（書類種別コード 360 の場合のみ）。
    # documents.json の parentDocID。訂正版はこの値で親を参照し、上書きしません。
    parent_doc_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # 書類概要（documents.json の docDescription の生文字列）。
    doc_description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # 抽出元参照（取得した EDINET 文書 URL と ZIP 内 XBRL 文書名）
    source_document_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    source_document: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # 抽出バージョン（概念マッピングの版）
    extract_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        Index("idx_large_shareholding_doc_id", "doc_id"),
        Index("idx_large_shareholding_sec_code", "sec_code"),
        Index("idx_large_shareholding_submitted_at", "submitted_at"),
        Index("idx_large_shareholding_filer_name", "filer_name"),
        Index("idx_large_shareholding_asof", "sec_code", "submitted_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        """インスタンスの文字列表現を返します."""
        return (
            f"<LargeShareholdingEvent id={self.id!r} doc_id={self.doc_id!r} "
            f"sec_code={self.sec_code!r} submitted_at={self.submitted_at!r} "
            f"filer_name={self.filer_name!r} report_kind={self.report_kind!r}>"
        )
