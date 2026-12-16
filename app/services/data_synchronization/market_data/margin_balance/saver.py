"""銘柄別信用取引残高の保存処理（PDF 取得→解析→追記）.

1つの日次 PDF について次の順で処理します。

1. 生 PDF を版別のパス（``YYYYMMDD_mtall_rev<N>.pdf``）に保存し、SHA256 を記録
   （訂正・再公表時も旧版の PDF を上書きしない）
2. 同じ内容（SHA256）が解析済みで登録済みなら何もせずスキップ（冪等）
3. bbox XML を解析して銘柄別残高を得る
4. 対象日の最大版 + 1 を新版として、既存の最新版フラグを落としたうえで
   新しい行を追記する（既存行は UPDATE / DELETE しない）
5. 取得書類（margin_balance_document）に版・パス・ハッシュ・解析結果を記録

銘柄数が極端に少ない（パーサーの劣化・空 PDF の疑い）場合は、DB へ何も
書かずに失敗として返します（黙って少ないデータを正常扱いしない）。
銘柄単位の警告は種類ごとに集約して結果・ログ・書類の parse_note に残します。

解析に失敗した書類は parsed=False で記録し、次回同じ内容を取得したときに
同じ版で再解析します。途中で失敗した場合はその書類のトランザクションを
ロールバックし、次の日付へ進みます（バッチ全体は止めません）。
"""

from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.margin_balance import (
    BALANCE_TYPE_MARGIN_NEGOTIABLE,
    BALANCE_TYPE_MARGIN_STANDARDIZED,
    BALANCE_TYPE_MARGIN_TOTAL,
    MARGIN_EXTRACT_VERSION,
    MARGIN_SOURCE_JPX,
)
from app.repositories.market_data.margin_balance import (
    MarginBalanceDocumentRepository,
    MarginBalanceRepository,
)
from app.services.market_data.margin_balance.mtall_parser import (
    MarginIssueRow,
    MtallParseResult,
    parse_mtall_bbox_xml,
    published_datetime,
)
from app.services.market_data.margin_balance.pdf_text_extractor import extract_bbox_xml
from app.utils.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

#: 1日分の PDF で期待する最低銘柄数。これ未満は空 PDF・パーサー劣化とみなす。
#: 実データは 4261〜4271 銘柄/日（2026-12 時点）なので、余裕をみて 100 とする。
MIN_EXPECTED_ISSUES = 100

#: テスト・小規模データ向けに最低銘柄数を上書きする環境変数。
#: 本番経路では設定せず、既定の MIN_EXPECTED_ISSUES で判定する。
MIN_EXPECTED_ISSUES_ENV = "MARGIN_MIN_EXPECTED_ISSUES"


def min_expected_issues() -> int:
    """最低銘柄数を返します（環境変数があればそちらを優先）."""
    raw = os.environ.get(MIN_EXPECTED_ISSUES_ENV)
    if raw:
        try:
            return max(int(raw), 1)
        except ValueError:
            logger.warning(
                "margin_balance: invalid %s=%r; using %d",
                MIN_EXPECTED_ISSUES_ENV,
                raw,
                MIN_EXPECTED_ISSUES,
            )
    return MIN_EXPECTED_ISSUES

#: parse_note に残す警告の最大文字数
_NOTE_MAX_CHARS = 2000


# 銘柄コード付きの警告（例: ``missing_column:shares:sell_total:13010``）から
# 種類だけを取り出すための接頭辞パターン。「種類: ... : 5桁コード」を種類に寄せる。
_ISSUE_CODE_PREFIX_RE = re.compile(r"^(?P<kind>[^:：]+(?:[:：][^:：]+)*?)[:：][0-9A-Z]{4,5}$")


def _warning_kind(warning: str) -> str:
    """警告文字列から集約用の種類キーを取り出します.

    銘柄コードで終わる警告はコードを除いた種類までにまとめ、同じ種類の
    警告が数千銘柄分あっても1行に集約できるようにします。
    """
    head = re.split(r"[:：]", warning, maxsplit=1)[0].strip()
    # 先頭の種類語（``missing_column`` など）に続く修飾（``shares:sell_total``）を
    # 含め、末尾の銘柄コードだけを落とす。
    m = _ISSUE_CODE_PREFIX_RE.match(warning.strip())
    if m:
        return m.group("kind")
    return head or warning


def aggregate_warnings(warnings: List[str]) -> List[str]:
    """銘柄単位の警告を種類ごとに集約します.

    「missing_column:shares:sell_total:13010」のような細かい警告が数千件に
    なっても、報告・ログ・書類の note が読める量に収まるようにします。

    Args:
        warnings: 生の警告文字列のリスト

    Returns:
        list[str]: 種類ごとの「種類: 件数件（例: 最初の1件）」形式の集約結果
    """
    groups: Dict[str, List[str]] = {}
    for warning in warnings:
        groups.setdefault(_warning_kind(warning), []).append(warning)
    aggregated: List[str] = []
    for key, items in groups.items():
        if len(items) == 1:
            aggregated.append(items[0])
        else:
            aggregated.append(f"{key}: {len(items)}件（例: {items[0]}）")
    return aggregated


@dataclass
class MarginDocumentResult:
    """1つの PDF の処理結果."""

    target_date: date
    status: str  # "ingested" | "unchanged" | "failed"
    revision: Optional[int] = None
    issue_count: int = 0
    inserted_rows: int = 0
    raw_path: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


def _now_jst_naive() -> datetime:
    """現在時刻（JST・naive）を返します（既存コードの流儀に合わせる）."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Tokyo")).replace(tzinfo=None)
    except Exception:  # pragma: no cover - zoneinfo が無い環境
        return datetime.now()


def balance_records_from_issue(
    issue: MarginIssueRow,
    *,
    target_date: date,
    published_at: datetime,
    fetched_at: datetime,
    revision: int,
    source_url: Optional[str],
    raw_path: Optional[str],
) -> List[Dict[str, Any]]:
    """1銘柄分の解析結果を保存用レコード（3種別）に展開します.

    Args:
        issue: 解析済みの1銘柄分残高
        target_date: 対象日
        published_at: 公表日時
        fetched_at: 取得日時
        revision: 版
        source_url: 取得元 URL
        raw_path: 生 PDF のパス

    Returns:
        list[dict]: MarginBalance のカラムを持つ辞書のリスト
    """
    common: Dict[str, Any] = {
        "target_date": target_date,
        "sec_code": issue.sec_code,
        "isin_code": issue.isin_code,
        "published_at": published_at,
        "fetched_at": fetched_at,
        "source": MARGIN_SOURCE_JPX,
        "source_url": source_url,
        "raw_path": raw_path,
        "revision": revision,
        "is_latest": True,
        "extract_version": MARGIN_EXTRACT_VERSION,
    }
    per_type: Tuple[Tuple[str, int, int, int, int], ...] = (
        (
            BALANCE_TYPE_MARGIN_TOTAL,
            issue.margin_buy_shares,
            issue.margin_buy_value,
            issue.margin_sell_shares,
            issue.margin_sell_value,
        ),
        (
            BALANCE_TYPE_MARGIN_NEGOTIABLE,
            issue.negotiable_buy_shares,
            issue.negotiable_buy_value,
            issue.negotiable_sell_shares,
            issue.negotiable_sell_value,
        ),
        (
            BALANCE_TYPE_MARGIN_STANDARDIZED,
            issue.standardized_buy_shares,
            issue.standardized_buy_value,
            issue.standardized_sell_shares,
            issue.standardized_sell_value,
        ),
    )
    records: List[Dict[str, Any]] = []
    for balance_type, buy_shares, buy_value, sell_shares, sell_value in per_type:
        records.append(
            {
                **common,
                "balance_type": balance_type,
                "margin_buy_shares": buy_shares,
                "margin_buy_value": buy_value,
                "margin_sell_shares": sell_shares,
                "margin_sell_value": sell_value,
            }
        )
    return records


class MarginBalanceSaver:
    """JPX 信用取引残高 PDF の保存クラス."""

    def __init__(self, session: AsyncSession, raw_dir: Optional[str] = None) -> None:
        """初期化.

        Args:
            session: DB セッション
            raw_dir: 生 PDF 保存先（未指定時は設定値）
        """
        settings = get_settings()
        self.session = session
        self.raw_dir = Path(raw_dir or settings.MARGIN_BALANCE_RAW_DIR)
        self.balance_repo = MarginBalanceRepository(session)
        self.document_repo = MarginBalanceDocumentRepository(session)

    def _raw_path_for(self, target_date: date, revision: int) -> Path:
        """対象日・版の生 PDF パスを返します（版ごとに別ファイル）."""
        return (
            self.raw_dir
            / f"{target_date.year}"
            / f"{target_date:%Y%m%d}_mtall_rev{revision}.pdf"
        )

    async def save_pdf(
        self,
        target_date: date,
        pdf_bytes: bytes,
        source_url: str,
        fetched_at: Optional[datetime] = None,
    ) -> MarginDocumentResult:
        """1つの PDF を取得済みバイト列から保存・解析・追記します.

        Args:
            target_date: 公表ページ上の対象日
            pdf_bytes: PDF のバイト列
            source_url: PDF の URL
            fetched_at: 取得日時（未指定時は現在時刻）

        Returns:
            MarginDocumentResult: 処理結果
        """
        fetched = fetched_at or _now_jst_naive()
        sha256 = hashlib.sha256(pdf_bytes).hexdigest()

        existing = await self.document_repo.get_by_sha(sha256)
        if existing is not None and existing.parsed:
            logger.info(
                "margin_balance: %s already stored (sha=%s..., doc_id=%d); skip",
                target_date,
                sha256[:12],
                existing.id,
            )
            return MarginDocumentResult(
                target_date=existing.target_date,
                status="unchanged",
                revision=existing.revision,
                raw_path=existing.raw_path,
            )

        # 版は保存先パスにも使うため、先に決める。
        # 以前に解析失敗した同じ内容の書類は同じ版で再解析する。
        if existing is not None:
            revision = existing.revision
        else:
            revision = await self.document_repo.max_revision(target_date) + 1
        # 解析前は一時ファイルに置き、PDF 内の対象日が分かってから版別パスへ移す
        # （リンク日付と PDF 内日付が違う場合に版が衝突しないように）。
        raw_path = self._raw_path_for(target_date, revision)
        tmp_path = self.raw_dir / f".incoming_{sha256[:16]}.pdf"
        try:
            tmp_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_bytes(pdf_bytes)
        except OSError as exc:
            logger.error("margin_balance: failed to save raw PDF: %s", exc)
            return MarginDocumentResult(
                target_date=target_date,
                status="failed",
                error=f"raw save failed: {exc}",
            )

        try:
            parse_result = self._parse_pdf(tmp_path)
        except Exception as exc:  # noqa: BLE001 - 失敗は記録して次へ進む
            logger.error("margin_balance: parse failed for %s: %s", target_date, exc)
            # 解析に失敗しても生 PDF は版別パスに残す（記録の raw_path が実在する
            # ファイルを指し、次回の再解析・調査に使えるようにする）。
            saved_path = self._persist_raw(tmp_path, raw_path)
            await self._record_failed_document(
                target_date, source_url, saved_path, sha256, len(pdf_bytes), fetched, exc,
                existing_id=existing.id if existing is not None else None,
                revision=revision,
            )
            return MarginDocumentResult(
                target_date=target_date,
                status="failed",
                revision=revision,
                raw_path=str(saved_path) if saved_path is not None else None,
                error=f"parse failed: {exc}",
            )

        # PDF 内の対象日を正とする（リンク日付と違えば警告）
        effective_date = parse_result.target_date or target_date
        if existing is None:
            # 版・保存先は実際の対象日で決める（リンク日付との不一致で衝突しない）
            revision = await self.document_repo.max_revision(effective_date) + 1
        raw_path = self._raw_path_for(effective_date, revision)
        saved_path = self._persist_raw(tmp_path, raw_path)
        if saved_path is None:
            return MarginDocumentResult(
                target_date=effective_date,
                status="failed",
                revision=revision,
                error="raw save failed",
            )
        raw_path = saved_path

        threshold = min_expected_issues()
        if len(parse_result.issues) < threshold:
            # 空 PDF・パーサー劣化を正常終了にしない。DB には何も書かない。
            message = (
                f"too few issues parsed: {len(parse_result.issues)} "
                f"(expected >= {threshold})"
            )
            logger.error("margin_balance: %s for %s", message, effective_date)
            await self._record_failed_document(
                effective_date, source_url, raw_path, sha256, len(pdf_bytes),
                fetched, RuntimeError(message),
                existing_id=existing.id if existing is not None else None,
                revision=revision,
            )
            return MarginDocumentResult(
                target_date=effective_date,
                status="failed",
                revision=revision,
                raw_path=str(raw_path),
                error=message,
            )

        warnings = list(parse_result.warnings)
        if parse_result.target_date is not None and parse_result.target_date != target_date:
            warnings.append(
                f"target_date_mismatch: link={target_date} pdf={parse_result.target_date}"
            )
        aggregated = aggregate_warnings(warnings)
        if aggregated:
            logger.warning(
                "margin_balance: %s warnings: %s",
                effective_date,
                "; ".join(aggregated),
            )
        note = "; ".join(aggregated)[:_NOTE_MAX_CHARS] if aggregated else None

        published_at = published_datetime(parse_result.published_at, fetched)

        try:
            await self.balance_repo.mark_previous_not_latest(effective_date, revision)
            records: List[Dict[str, Any]] = []
            for issue in parse_result.issues:
                records.extend(
                    balance_records_from_issue(
                        issue,
                        target_date=effective_date,
                        published_at=published_at,
                        fetched_at=fetched,
                        revision=revision,
                        source_url=source_url,
                        raw_path=str(raw_path),
                    )
                )
            inserted = await self.balance_repo.insert_ignore(records)
            if existing is not None:
                await self.document_repo.mark_parsed(
                    existing.id, note, published_at=published_at, fetched_at=fetched
                )
                doc_id = existing.id
            else:
                doc = await self.document_repo.add_document(
                    {
                        "target_date": effective_date,
                        "revision": revision,
                        "source_url": source_url,
                        "raw_path": str(raw_path),
                        "content_sha256": sha256,
                        "size_bytes": len(pdf_bytes),
                        "published_at": published_at,
                        "fetched_at": fetched,
                        "parsed": bool(parse_result.issues),
                        "parse_note": note,
                    }
                )
                doc_id = doc.id
            await self.session.commit()
            logger.info(
                "margin_balance: %s revision=%d issues=%d rows=%d (doc_id=%d)",
                effective_date,
                revision,
                len(parse_result.issues),
                inserted,
                doc_id,
            )
            return MarginDocumentResult(
                target_date=effective_date,
                status="ingested",
                revision=revision,
                issue_count=len(parse_result.issues),
                inserted_rows=inserted,
                raw_path=str(raw_path),
                warnings=aggregated,
            )
        except Exception as exc:  # noqa: BLE001 - 失敗は記録して次へ進む
            await self.session.rollback()
            logger.error(
                "margin_balance: DB save failed for %s: %s", effective_date, exc
            )
            return MarginDocumentResult(
                target_date=effective_date,
                status="failed",
                raw_path=str(raw_path),
                error=f"db save failed: {exc}",
            )

    def _parse_pdf(self, raw_path: Path) -> MtallParseResult:
        """生 PDF を bbox XML 経由で解析します."""
        xml_text = extract_bbox_xml(str(raw_path))
        return parse_mtall_bbox_xml(xml_text)

    @staticmethod
    def _persist_raw(tmp_path: Path, raw_path: Path) -> Optional[Path]:
        """一時ファイルの生 PDF を版別パスへ移します（失敗時は None）.

        既に同版のファイルがある場合も上書きしません（旧版を消さない）。
        その場合は既存ファイルを正とし、受け取った一時ファイルを破棄します。
        移動に失敗した場合も一時ファイルを残さず None を返します。
        """
        try:
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            if raw_path.exists():
                # 同じ版のファイルが既にある（再試行）。旧版を壊さないよう上書きせず、
                # 受け取った一時ファイルを破棄して既存ファイルを正とする。
                logger.warning(
                    "margin_balance: raw PDF for %s already exists; keeping it",
                    raw_path,
                )
                tmp_path.unlink(missing_ok=True)
                return raw_path
            os.replace(tmp_path, raw_path)
            return raw_path
        except OSError as exc:
            logger.error("margin_balance: failed to save raw PDF: %s", exc)
            tmp_path.unlink(missing_ok=True)
            return None

    async def _record_failed_document(
        self,
        target_date: date,
        source_url: str,
        raw_path: Optional[Path],
        sha256: str,
        size: int,
        fetched: datetime,
        exc: Exception,
        existing_id: Optional[int] = None,
        revision: Optional[int] = None,
    ) -> None:
        """失敗した書類を記録します（次回の再取得時に再試行できるようにする）."""
        note = f"parse failed: {exc}"[:1000]
        try:
            if existing_id is not None:
                await self.document_repo.mark_parsed(
                    existing_id, note, published_at=fetched, fetched_at=fetched
                )
            else:
                if revision is None:
                    revision = await self.document_repo.max_revision(target_date) + 1
                await self.document_repo.add_document(
                    {
                        "target_date": target_date,
                        "revision": revision,
                        "source_url": source_url,
                        "raw_path": str(raw_path) if raw_path is not None else None,
                        "content_sha256": sha256,
                        "size_bytes": size,
                        "published_at": fetched,
                        "fetched_at": fetched,
                        "parsed": False,
                        "parse_note": note,
                    }
                )
            await self.session.commit()
        except Exception:  # noqa: BLE001 - 記録失敗は握りつぶす
            await self.session.rollback()
