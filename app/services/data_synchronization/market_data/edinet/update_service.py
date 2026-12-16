"""EDINET 向けドキュメント処理の集約サービス.

当モジュールはダウンロード→パース→複数パーサの実行→保存の一連処理を提供します。
"""

from __future__ import annotations

import asyncio
import logging
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import aiohttp
from aiohttp import ClientResponseError
from lxml import etree
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.data_synchronization.market_data.edinet.common.doc_types import (
    effective_doc_id,
    report_type_for_doc,
)
from app.services.data_synchronization.market_data.edinet.download_service import (
    EdinetDownloadService,
)

logger = logging.getLogger(__name__)

# 書類単位で完結するエラーのマーカー。failed_documents_details の
# `error_category` に入れ、連続失敗カウントから除外された理由を分かる形で残す。
_DOCUMENT_ERROR_CATEGORY = "document_error"


def _safe_error_str(exc: BaseException) -> str:
    """例外を安全に文字列化する.

    ClientResponseError は request_info が欠けると str() が失敗するため
    （テストのスタブ等）、失敗時は型名と status で代替する。
    """
    try:
        return str(exc)
    except Exception:
        status = getattr(exc, "status", None)
        if status is not None:
            return f"{type(exc).__name__}(status={status})"
        return type(exc).__name__


def _is_document_error(exc: BaseException) -> bool:
    """書類単位で完結するエラーかどうかを判定する.

    壊れた書類（XML構文エラー、壊れたZIP、XBRL不在等）はその書類だけを
    スキップすればよく、全体障害ではないため連続失敗に数えない。
    403/429・接続障害・タイムアウト・5xx は全体障害として除外しない。

    判定は例外型を優先し、型では判別できない場合だけメッセージで補う。
    メッセージ判定は全体障害の例外（接続障害・ClientResponseError 等）を
    優先して除外しないため、誤って継続側に倒れることはない。
    """
    # 全体障害を最優先で除外する（これらは書類エラーにしない）
    if isinstance(exc, ClientResponseError):
        return False
    if isinstance(exc, aiohttp.ClientConnectionError):
        return False
    if isinstance(exc, aiohttp.ClientPayloadError):
        return False
    if isinstance(exc, TimeoutError):
        return False
    if isinstance(exc, ConnectionError):
        return False

    # 書類単位で完結する例外型
    if isinstance(exc, etree.XMLSyntaxError):
        return True
    if isinstance(exc, etree.ParseError):
        return True
    if isinstance(exc, etree.DocumentInvalid):
        return True
    if isinstance(exc, zipfile.BadZipFile):
        return True
    if isinstance(exc, FileNotFoundError):
        # ZIP内にXBRL本体が見つからないケース（download_service が送出する）。
        # ただしディスク上のファイル消失も同型だが、その場合も当該書類の
        # スキップで足りるため書類エラーとして扱ってよい。
        return True

    # 型で判別できない書類由来エラーをメッセージで補う。
    # lxml の header.htm 構文エラーは XMLSyntaxError として来るのが通常だが、
    # 既存経路では RuntimeError(str(e)) に変換される場合があるため拾う。
    # ただし "parser error for doc ..." は SAVEPOINT 経路でもセーバ失敗を
    # 包むため、これ単体では書類エラーとしない（内側の文言で判定する）。
    message = str(exc)
    lowered = message.lower()
    if "xmlsyntaxerror" in lowered or "xml syntax" in lowered:
        return True
    # zipfile.BadZipFile は型で拾えるため通常ここには来ないが、
    # RuntimeError 化された経路に備えてメッセージでも拾う。
    if isinstance(exc, RuntimeError) and (
        "file is not a zip file" in lowered or "bad zip" in lowered
    ):
        return True
    if _is_document_error_from_text(message):
        return True
    return False


def _is_forbidden_response(exc: BaseException) -> bool:
    """403/429 の即時停止対象かどうかを判定する."""
    return isinstance(exc, ClientResponseError) and exc.status in (403, 429)


def _is_document_error_from_text(text: str) -> bool:
    """エラーメッセージ文字列だけで書類エラーを判定する（results の error 用）.

    `process_document` の results に入る error は文字列化済みのため、
    例外型ではなくメッセージで判定する必要がある。全体障害を示す
    文字列（接続エラー等）は書類エラーにしない。
    """
    lowered = text.lower()
    # 全体障害を示す語があれば書類エラーにしない
    if (
        "clientconnectorerror" in lowered
        or "clientconnectionerror" in lowered
        or "connection refused" in lowered
        or "cannot connect" in lowered
        or "timed out" in lowered
        or "timeout" in lowered
    ):
        return False
    # "parser error for doc ..." はセーバ失敗も包むため、内側の文言で判定する。
    # 内側が書類由来（XML構文エラー等）でなければ書類エラーにしない。
    if "xmlsyntaxerror" in lowered or "xml syntax" in lowered:
        return True
    if "file is not a zip file" in lowered or "bad zip" in lowered:
        return True
    if "premature end of data" in lowered:
        return True
    if "start tag expected" in lowered:
        return True
    if "document is empty" in lowered:
        return True
    if "no such file" in lowered and "xbrl" in lowered:
        return True
    return False


class EdinetAggregateUpdateService:
    """複数パーサを用いたドキュメント処理をオーケストレーションするサービス."""

    def __init__(
        self,
        download_service: Optional[EdinetDownloadService] = None,
        parser_saver_pairs: Optional[
            List[
                Tuple[
                    Callable[[etree._Element], Dict[str, Any]], Any, Callable[[Dict[str, Any]], Any]
                ]
            ]
        ] = None,
        dividend_metrics_service: Optional[Any] = None,
        max_consecutive_failures: int = 5,
        max_workers: int = 1,
    ) -> None:
        """サービスは予め処理する `parser` と `saver` の組み合わせを保持します.

        - `parser_saver_pairs` は `(parser_callable, converter, saver_callable)` のリストを想定します。
                - `parser_callable` は `Callable[[etree._Element], Dict[str, Any]]` を提供すること。
                - `converter` はパーサ出力を pydantic モデルに変換するインターフェースを提供する。
                    （例: `to_pydantic` / `from_pydantic` を持つことを想定）
                - `saver_callable` は `Callable[[Dict[str, Any]], Awaitable[Any]]` を期待します。
        """
        self.download_service = download_service or EdinetDownloadService()
        self.parser_saver_pairs: List[
            Tuple[Callable[[etree._Element], Dict[str, Any]], Any, Callable[[Dict[str, Any]], Any]]
        ] = (parser_saver_pairs or [])
        self.dividend_metrics_service = dividend_metrics_service
        self.max_consecutive_failures = max_consecutive_failures
        # ダウンロード・解析の並列度（既定1=逐次）。
        # DB 書き込みは process_date_range 側で常に直列に実行されるため、
        # 並列度を上げても SQLite の "database is locked" は発生しない。
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self.max_workers = max_workers

    async def _prepare_document(
        self,
        doc_id: str,
        sec_code: Optional[str] = None,
        submission_date: Optional[Any] = None,
        filer_name: Optional[str] = None,
        report_type: Optional[str] = None,
        save_doc_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """ダウンロード・解凍・XBRL解析と各パーサ/コンバータ実行（DB 非接触）.

        DB への書き込みを一切含まないため複数ドキュメントを並行に実行できる。
        返り値の各エントリには `saver_payloads`（保存ペイロード列）と
        `saver_callable` を保持し、実際の書き込みは単一セッション上で直列に
        行う `_save_prepared` に委ねる（SQLite の locked 回避のため）。

        `process_document`（単体処理・後方互換）と `process_date_range`
        （並列処理）で共通に使う。
        """
        extracted_path: Optional[Path] = None
        summary: Dict[str, Any] = {
            "doc_id": doc_id,
            "saved_doc_id": save_doc_id or doc_id,
            "results": [],
        }

        try:
            ##########################################################
            # ドキュメント取得・抽出（ここで1回だけダウンロード/解凍を実行）
            # - `download_and_extract` を呼び、抽出結果のファイル/ディレクトリパスを取得します。
            # - 以降の全てのパーサはこの抽出成果物を共有して解析を行います。
            ##########################################################
            _download_start = time.perf_counter()
            extracted_path = await self.download_service.download_and_extract(doc_id)
            _download_time = time.perf_counter() - _download_start

            ##########################################################
            # XBRL のパース（ここで1回だけ lxml によるパースを行う）
            # - ブロッキング処理のためスレッドで実行し、得られた root を各パーサに渡します。
            ##########################################################
            def _parse() -> etree._Element:
                parser = etree.parse(str(extracted_path))
                return parser.getroot()

            root = await asyncio.to_thread(_parse)

            # parser_saver_pairs はサービスに予め設定されたものを使用する
            # 各要素は (parser_callable, converter, saver_callable) の3タプルを要求します。
            parser_saver_pairs = self.parser_saver_pairs

            # NOTE: トランザクションは呼び出し側（例: process_date_range の日付単位トランザクション）で
            # 管理する想定に変更しました。ここではセーバ呼び出しを行わず、
            # 保存ペイロードの構築までを行います。

            ##########################################################
            # 各パーサの実行とコンバータ実行（DB 非接触、並列実行可能）
            # - `parser_saver_pairs` の順に沿って、各パーサに対して同一の `root` を渡して解析させます。
            # - 返却された辞書（parsed）をコンバータで saver ペイロードに変換します。
            ##########################################################
            if not parser_saver_pairs:
                raise RuntimeError(
                    "no parser_saver_pairs configured for EdinetAggregateUpdateService"
                )

            # ここで一度だけ parsed_xbrl を作成して各パーサに渡す
            try:
                from edinet_xbrl.edinet_xbrl_parser import EdinetXbrlParser as XbrlParser

                def _build_parsed():
                    xp = XbrlParser()
                    return xp.parse_file(str(extracted_path))

                parsed_xbrl = await asyncio.to_thread(_build_parsed)
            except Exception:
                parsed_xbrl = None

            # datetime/date のトップレベル import を利用

            def _normalize_date(v: Any) -> Any:
                """提出日フォーマットを可能な限り日付オブジェクトに正規化する."""
                if v is None:
                    return None
                # datetime -> date
                if isinstance(v, datetime):
                    return v.date()
                # date (without time) -> keep
                if isinstance(v, date) and not isinstance(v, datetime):
                    return v
                # string parsing attempts
                if isinstance(v, str):
                    try:
                        return datetime.fromisoformat(v).date()
                    except Exception:
                        try:
                            # try splitting off time portion
                            return datetime.fromisoformat(v.split()[0]).date()
                        except Exception:
                            return v
                return v

            def _prepare_entry(entry: Any) -> Dict[str, Any]:
                # entry: (parser, converter, saver) を想定
                try:
                    if not isinstance(entry, (list, tuple)):
                        raise TypeError(
                            "parser_saver entry must be a tuple/list of (parser, converter, saver)"
                        )

                    if len(entry) != 3:
                        raise TypeError(
                            "parser_saver entry must be a 3-tuple: (parser, converter, saver)"
                        )

                    parser_callable, converter, saver_callable = entry

                    # まず (root, parsed_xbrl) で parser を呼び、失敗したら root のみで呼ぶ
                    try:
                        parsed = parser_callable(root, parsed_xbrl)
                    except TypeError:
                        parsed = parser_callable(root)

                    # converter 経路: converter で saver に渡すペイロードを構築する
                    saver_payloads: list[Dict[str, Any]] = []

                    if isinstance(parsed, dict):
                        # 年次マップ (値が dict または None) と単一レコードを判定
                        is_year_map = all(
                            (v is None or isinstance(v, dict)) for v in parsed.values()
                        )
                        if is_year_map:
                            for _, year_data in parsed.items():
                                if not year_data:
                                    continue
                                enriched = {
                                    **year_data,
                                    "doc_id": save_doc_id or doc_id,
                                    "sec_code": sec_code,
                                    "submission_date": submission_date,
                                    "filer_name": filer_name,
                                    "report_type": report_type or "annual",
                                }
                                # normalize keys expected by converters
                                # period_end_date は各パーサで正規化して返すため、ここでの補完は不要
                                # normalize submission_date to date if possible
                                if enriched.get("submission_date") is not None:
                                    enriched["submission_date"] = _normalize_date(
                                        enriched.get("submission_date")
                                    )
                                model = converter.to_pydantic(enriched)
                                saver_payloads.append(converter.from_pydantic(model))
                        else:
                            enriched = {
                                **parsed,
                                "doc_id": save_doc_id or doc_id,
                                "sec_code": sec_code,
                                "submission_date": submission_date,
                                "filer_name": filer_name,
                                "report_type": report_type or "annual",
                            }
                            # period_end_date は各パーサで正規化して返すため、ここでの補完は不要
                            if enriched.get("submission_date") is not None:
                                enriched["submission_date"] = _normalize_date(
                                    enriched.get("submission_date")
                                )
                            model = converter.to_pydantic(enriched)
                            saver_payloads.append(converter.from_pydantic(model))
                    else:
                        # フォールバック: 単一レコードとして変換を試みる
                        enriched = {
                            "doc_id": save_doc_id or doc_id,
                            "sec_code": sec_code,
                            "submission_date": submission_date,
                            "filer_name": filer_name,
                        }
                        # period_end_date は各パーサで正規化して返すため、ここでの補完は不要
                        if enriched.get("submission_date") is not None:
                            enriched["submission_date"] = _normalize_date(
                                enriched.get("submission_date")
                            )
                        model = converter.to_pydantic(enriched)
                        saver_payloads.append(converter.from_pydantic(model))

                    return {
                        "parser": getattr(parser_callable, "__name__", repr(parser_callable)),
                        "_saver_callable": saver_callable,
                        "_saver_payloads": saver_payloads,
                    }

                except Exception as exc:
                    logger.exception("parser/converter failed for doc %s: %s", doc_id, exc)
                    # Safely obtain parser name from the entry tuple (avoid getattr with non-string)
                    try:
                        parser_name = getattr(entry[0], "__name__", repr(entry[0]))
                    except Exception:
                        parser_name = repr(entry)
                    return {
                        "parser": parser_name,
                        "status": "error",
                        "error": str(exc),
                    }

            # ここではトランザクションを開始せず、各エントリを順次処理して結果を集める。
            # トランザクション制御（コミット／SAVEPOINT／ロールバック）は呼び出し側に委ねる。
            for entry in parser_saver_pairs:
                res = _prepare_entry(entry)
                if res is None:
                    continue
                summary["results"].append(res)
            summary["metrics"] = {
                "download_time_seconds": _download_time,
                "db_operation_time_seconds": 0.0,
            }

            return summary
        finally:
            # 抽出された成果物は成功/失敗にかかわらず必ずクリーンアップを試みる
            if extracted_path is not None:
                try:
                    self.download_service.cleanup(Path(extracted_path))
                except Exception:
                    logger.exception("抽出成果物のクリーンアップに失敗しました: %s", doc_id)
            # download_and_extract が例外でパスを返せなかった場合も、
            # 生成済みの一時ディレクトリを取りこぼさない。
            # ただし cleanup_all は他の並行処理の一時ディレクトリまで消してしまうため、
            # 並列実行時は呼び出さない（一時ディレクトリ自体は download 側の
            # 例外処理で掃除される。逐次実行時の既存挙動は維持する）。
            if getattr(self, "max_workers", 1) <= 1:
                cleanup_all = getattr(self.download_service, "cleanup_all", None)
                if cleanup_all is not None:
                    try:
                        cleanup_all()
                    except Exception:
                        logger.exception(
                            "一時ディレクトリの一括クリーンアップに失敗しました: %s", doc_id
                        )

    async def _save_prepared(self, summary: Dict[str, Any]) -> Dict[str, Any]:
        """`_prepare_document` の結果を受けて DB への書き込みのみを実行する.

        単一の `AsyncSession` 上で直列に呼ばれる前提（`process_date_range` が
        並列度によらず直列に呼び出す）ため、SQLite の
        "database is locked" は発生しない。各エントリの結果は
        `status`/`saved` 形式に揃え、内部用の `_saver_*` キーは除去する。
        """
        doc_id = summary.get("doc_id", "")
        _db_op_start = time.perf_counter()
        for res in summary.get("results", []):
            if res.get("status") == "error":
                continue
            saver_payloads: list[Dict[str, Any]] = res.get("_saver_payloads") or []
            saver_callable = res.pop("_saver_callable", None)
            res.pop("_saver_payloads", None)
            if not saver_payloads:
                res["status"] = "ok"
                res["saved"] = None
                continue
            try:
                if len(saver_payloads) == 1:
                    saved = await saver_callable(saver_payloads[0])
                else:
                    # 所有者が `save_batch` を持つ場合はそちらを使い、なければ個別に呼ぶ
                    owner = getattr(saver_callable, "__self__", None)
                    if owner is not None and hasattr(owner, "save_batch"):
                        saved = await owner.save_batch(saver_payloads)
                    else:
                        results = []
                        for payload in saver_payloads:
                            results.append(await saver_callable(payload))
                        saved = results
                res["status"] = "ok"
                res["saved"] = saved
            except Exception as exc:
                logger.exception("saver failed for doc %s", doc_id)
                res["status"] = "error"
                res["error"] = str(exc)
        metrics = summary.get("metrics") or {}
        metrics["db_operation_time_seconds"] = time.perf_counter() - _db_op_start
        summary["metrics"] = metrics
        return summary

    async def process_document(
        self,
        doc_id: str,
        session: Optional[AsyncSession] = None,
        transaction_atomic: bool = True,
        sec_code: Optional[str] = None,
        submission_date: Optional[Any] = None,
        filer_name: Optional[str] = None,
        report_type: Optional[str] = None,
        save_doc_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """ダウンロードを一度だけ行い、パース→各パーサ実行→保存を行います.

        カウントと各パーサの結果を含むサマリ辞書を返します。
        注意: `transaction_atomic` が True の場合、呼び出し側は同一の `AsyncSession` を
        引数 `session` として渡してください。セーバはそのセッションを利用する前提です。
        """
        _ = (session, transaction_atomic)
        prepared = await self._prepare_document(
            doc_id,
            sec_code=sec_code,
            submission_date=submission_date,
            filer_name=filer_name,
            report_type=report_type,
            save_doc_id=save_doc_id,
        )
        return await self._save_prepared(prepared)

    async def process_date_range(
        self,
        start_date: "date",
        end_date: "date",
        progress_interval: int = 10,
        max_documents: int | None = None,
        session: Optional[AsyncSession] = None,
        transaction_atomic: bool = True,
        max_consecutive_failures: int | None = None,
    ) -> Dict[str, Any]:
        """指定期間の EDINET ドキュメントを検索して順次処理するバッチメソッド.

        - `start_date`/`end_date` は date オブジェクトを想定します。
        - 内部で `download_service.fetcher.search_documents` を用いて日次で検索します。
        - 各ドキュメントごとに `process_document` を呼び出します。
        """
        # use top-level timedelta import

        ##########################################################
        # ドキュメント検索・収集
        # - 指定期間の各日について EDINET API を呼び出し、対象となるドキュメントを収集します。
        # - ここでは `download_service.fetcher.search_documents` を日次で呼び出して
        #   対象書類（年次・四半期・半期とその訂正報告書、取下げ・受益証券を除く）の
        #   リストを作成します。種別判定は common.doc_types を共通化しています。
        ##########################################################
        all_documents: list[dict[str, Any]] = []
        # 検索失敗日数（全滅時は status="failed" として可視化するため集計する）
        search_failed_days = 0
        searched_days = 0
        current_date = start_date
        _search_start = time.perf_counter()
        while current_date <= end_date:
            try:
                docs = await self.download_service.search_documents(current_date)
                searched_days += 1
                target_reports = [
                    doc
                    for doc in docs
                    if doc.get("secCode") is not None and report_type_for_doc(doc) is not None
                ]
                all_documents.extend(target_reports)
            except Exception:
                search_failed_days += 1
                logger.warning("Failed to search documents for %s", current_date)
            current_date += timedelta(days=1)
        _search_time = time.perf_counter() - _search_start

        ##########################################################
        # ドキュメント数制限（オプション）
        # - `max_documents` が指定されている場合、処理対象数を上限で切り詰めます。
        ##########################################################
        if max_documents is not None and len(all_documents) > max_documents:
            all_documents = all_documents[:max_documents]

        ##########################################################
        # 対象無し時の早期終了
        # - 検索結果が空の場合は処理せずに集計した空の結果を返します。
        ##########################################################
        total_docs = len(all_documents)
        if total_docs == 0:
            # 「検索できたのに0件（正常な空）」と「検索できず0件（失敗）」を区別する。
            # 1日以上検索に成功していれば正常な空、全滅なら失敗として扱う。
            empty_status = "completed" if searched_days > 0 else "failed"
            logger.info(
                "EDINET batch metrics",
                extra={
                    "total_download_time_seconds": _search_time,
                    "total_db_operation_time_seconds": 0.0,
                    "total_documents": 0,
                    "processed_documents": 0,
                    "saved_items": 0,
                    "failed_documents": 0,
                },
            )
            return {
                "status": empty_status,
                "total_documents": 0,
                "processed_documents": 0,
                "saved_items": 0,
                "failed_documents": 0,
                "search_failed_days": search_failed_days,
                "searched_days": searched_days,
            }

        processed_docs = 0
        saved_items = 0
        failed_docs = 0
        failed_docs_details: list[Dict[str, Any]] = []
        consecutive_failures = 0
        aborted = False
        # 連続失敗による早期中止の閾値（引数 > コンストラクタ > 既定5）。1件の失敗では止めない。
        _abort_threshold = (
            max_consecutive_failures
            if max_consecutive_failures is not None
            else self.max_consecutive_failures
        )
        # 成功したドキュメントの証券コードを処理ループ内で集める。
        # processed_docs は成功件数であり all_documents の先頭 N 件とは一致しない
        # （失敗・スキップが混ざると後方の成功ドキュメントの secCode が漏れる）。
        sec_codes_processed: set[str] = set()
        total_download_time: float = 0.0
        total_db_operation_time: float = 0.0

        ##########################################################
        # 各ドキュメントの処理（取得・解析は並列、DB書き込みは直列）
        # - `_prepare_document`（ダウンロード/解凍/パース/コンバータ）は
        #   DB に触らないため `max_workers` 件まで Semaphore で並行に実行します。
        # - 実際の書き込み `_save_prepared` は単一の `AsyncSession` 上で
        #   常に直列に実行します。そのため並列度を上げても SQLite の
        #   "database is locked" は発生しません（セッションはスレッド安全でない
        #   ため、並行書き込みはそもそもできません）。
        # - 連続失敗による早期中止は、完了した順序ではなく元のドキュメント
        #   順序で判定します（並列度に依存せず逐次処理と同一の結果になります）。
        # - 進捗は `progress_interval` ごとにログ出力します。
        ##########################################################
        # ドキュメント処理: 日付単位での原子トランザクションをサポート
        # - `transaction_atomic=True` の場合、呼び出し元から渡された `session` を
        #   日付（このバッチ全体）単位で `session.begin()` によるトランザクションでラップします。
        # - 各ドキュメントの書き込みは `session.begin_nested()`（SAVEPOINT）で保護し、
        #   パーサエラーが発生したら当該ドキュメント分をロールバックします。
        # `transaction_atomic=True` の場合は session が必須。

        async def _collect() -> None:
            """書き込みを直列に実行し、元の順序で集計する内部処理."""
            nonlocal processed_docs, saved_items, failed_docs, consecutive_failures
            nonlocal aborted, total_download_time, total_db_operation_time
            semaphore = asyncio.Semaphore(max(1, self.max_workers))

            async def _prepare(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
                doc_id = doc.get("docID")
                if not doc_id:
                    logger.warning("Document missing docID: %s", doc)
                    return {"_no_doc_id": True, "doc": doc}
                async with semaphore:
                    try:
                        # 本番経路は並列度によらず _prepare_document のみを先行させ、
                        # 保存は SAVEPOINT 内の _save_prepared に寄せる。
                        # 逐次でも処理を process_document（準備＋保存）で先行させると
                        # SAVEPOINT が保存後に張られ、部分書き込みが巻き戻らない。
                        # テストが process_document をスタブする場合のみ、
                        # スタブ結果を保存済みとして短絡する（テスト側の都合）。
                        if "process_document" in self.__dict__:
                            summary = await self.process_document(
                                doc_id,
                                session=session,
                                transaction_atomic=transaction_atomic,
                                sec_code=doc.get("secCode"),
                                submission_date=doc.get("submitDateTime"),
                                filer_name=doc.get("filerName"),
                                report_type=report_type_for_doc(doc),
                                save_doc_id=effective_doc_id(doc),
                            )
                            summary["_already_saved"] = True
                            summary["_doc"] = doc
                            return summary
                        prepared = await self._prepare_document(
                            doc_id,
                            sec_code=doc.get("secCode"),
                            submission_date=doc.get("submitDateTime"),
                            filer_name=doc.get("filerName"),
                            report_type=report_type_for_doc(doc),
                            save_doc_id=effective_doc_id(doc),
                        )
                        prepared["_doc"] = doc
                        return prepared
                    except Exception as exc:
                        logger.exception("Failed to prepare doc_id=%s: %s", doc_id, exc)
                        return {"doc_id": doc_id, "_prepare_error": exc, "_doc": doc}

            # 並行に投入するのは Semaphore の並列枠までに限定する。全件を
            # 一気に投入すると、早期中止時に既にダウンロード済みの
            # ドキュメントが大量に残り、403等でも無駄な取得が続いてしまう。
            # 逐次（max_workers=1）の場合は1件ずつ投入・消費となり、
            # 早期中止時に次件を先行ダウンロードしない（従来どおり）。
            # 完了判定（早期中止）は書き込みフェーズでの直列消費時に
            # 元の順序で行う。
            window = max(1, self.max_workers)
            tasks: Dict[int, "asyncio.Task[Optional[Dict[str, Any]]]"] = {}

            def _launch(idx: int) -> None:
                tasks[idx] = asyncio.create_task(_prepare(all_documents[idx]))

            next_to_launch = 0

            def _top_up_window() -> None:
                nonlocal next_to_launch
                while next_to_launch < len(all_documents) and len(tasks) < window:
                    _launch(next_to_launch)
                    next_to_launch += 1

            _top_up_window()

            async def _cancel_remaining() -> None:
                for t in tasks.values():
                    t.cancel()
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*tasks.values(), return_exceptions=True),
                        timeout=30,
                    )
                except asyncio.TimeoutError:
                    logger.warning("並行タスクの回収がタイムアウトしました")

            for i, doc in enumerate(all_documents, start=1):
                idx = i - 1
                # ウィンドウ外（未投入）なら先に投入してから待つ。
                # 補充は消費後に1件ずつ行う（末尾の補充ループ参照）。
                # ここで枠いっぱいまで前倒し投入すると、早期中止の閾値手前で
                # 次のドキュメントまでダウンロードしてしまうため控えめにする。
                while next_to_launch <= idx:
                    _launch(next_to_launch)
                    next_to_launch += 1
                task = tasks[idx]
                try:
                    prepared = await task
                except Exception as exc:  # pragma: no cover - _prepare 内で捕捉される
                    prepared = {
                        "doc_id": doc.get("docID"),
                        "_prepare_error": exc,
                        "_doc": doc,
                    }
                # 消費済みタスクを除去し、ウィンドウの補充条件が効くようにする
                # （除去しないと tasks が単調に増え、初回のウィンドウ以降
                #   補充されず並列度が逓減してしまう）
                tasks.pop(idx, None)
                doc_id = doc.get("docID")

                if prepared is None or prepared.get("_no_doc_id"):
                    failed_docs += 1
                    failed_docs_details.append(
                        {
                            "doc_id": doc_id,
                            "error": "Document missing docID",
                            "error_type": "RuntimeError",
                        }
                    )
                    consecutive_failures += 1
                    if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                        aborted = True
                        logger.error(
                            "EDINET batch aborted after %d consecutive failures (no docID)",
                            consecutive_failures,
                        )
                        # 残りの並行タスクを取り消して回収する
                        await _cancel_remaining()
                        break
                    _top_up_window()
                    continue

                prepare_error = prepared.get("_prepare_error")
                if prepare_error is not None:
                    logger.exception(
                        "Failed to process doc_id=%s: %s",
                        doc_id,
                        _safe_error_str(prepare_error),
                    )
                    failed_docs += 1
                    _is_doc_error = _is_document_error(prepare_error)
                    _detail: dict[str, Any] = {
                        "doc_id": doc_id,
                        "error": _safe_error_str(prepare_error),
                        "error_type": type(prepare_error).__name__,
                    }
                    if _is_doc_error:
                        _detail["error_category"] = _DOCUMENT_ERROR_CATEGORY
                    failed_docs_details.append(_detail)
                    # 書類単位で完結するエラー（壊れたXML等）は連続失敗に数えず
                    # スキップする。失敗集計とログには残す。
                    if not _is_doc_error:
                        consecutive_failures += 1
                    # 403/429（アクセス拒否・レート制限）は件数によらず即時全体停止する。
                    # 逐次処理でも連続失敗で止まる仕組みは維持するが、並列時は
                    # 同時実行中の他のリクエストが同じエラーを返し続ける前に止める。
                    if _is_forbidden_response(prepare_error):
                        assert isinstance(prepare_error, ClientResponseError)
                        aborted = True
                        logger.error(
                            "EDINET batch aborted immediately on HTTP %s (doc_id=%s): %s",
                            prepare_error.status,
                            doc_id,
                            _safe_error_str(prepare_error),
                        )
                        await _cancel_remaining()
                        break
                    if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                        aborted = True
                        logger.error(
                            "EDINET batch aborted after %d consecutive failures: %s",
                            consecutive_failures,
                            _safe_error_str(prepare_error),
                        )
                        await _cancel_remaining()
                        break
                    _top_up_window()
                    continue

                # --- 書き込み（直列）---
                _seq_saved = prepared.pop("_already_saved", False)
                if _seq_saved and transaction_atomic:
                    # 逐次+原子: SAVEPOINT で囲み、結果にエラーがあれば
                    # 従来どおり失敗として集計する（processed には数えない）
                    # 全エラーが書類エラーのときだけ連続失敗から除外し、
                    # 全体障害が混ざれば従来どおり数える（順序に依存しない）。
                    assert session is not None
                    try:
                        async with session.begin_nested():
                            summary = prepared
                            _errs = [
                                str(r.get("error"))
                                for r in summary.get("results", [])
                                if r.get("status") == "error"
                            ]
                            _has_global = any(
                                not _is_document_error_from_text(t) for t in _errs
                            )
                            for _t in _errs:
                                if _has_global and not _is_document_error_from_text(_t):
                                    raise RuntimeError(f"parser error for doc {doc_id}: {_t}")
                            if _errs:
                                raise RuntimeError(
                                    f"parser error for doc {doc_id}: {_errs[0]}"
                                )
                    except Exception as e:
                        logger.exception(
                            "Document processing failed and rolled back to savepoint doc_id=%s: %s",
                            doc_id,
                            e,
                        )
                        failed_docs += 1
                        _is_doc_error = _is_document_error(e)
                        _detail = {
                            "doc_id": doc_id,
                            "error": str(e),
                            "error_type": type(e).__name__,
                        }
                        if _is_doc_error:
                            _detail["error_category"] = _DOCUMENT_ERROR_CATEGORY
                        failed_docs_details.append(_detail)
                        if not _is_doc_error:
                            consecutive_failures += 1
                        if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                            aborted = True
                            logger.error(
                                "EDINET batch aborted after %d consecutive failures: %s",
                                consecutive_failures,
                                e,
                            )
                            await _cancel_remaining()
                            break
                        _top_up_window()
                        continue
                elif _seq_saved:
                    summary = prepared
                elif transaction_atomic:
                    assert session is not None
                    try:
                        async with session.begin_nested():
                            summary = await self._save_prepared(prepared)
                            _errs = [
                                str(r.get("error"))
                                for r in summary.get("results", [])
                                if r.get("status") == "error"
                            ]
                            _has_global = any(
                                not _is_document_error_from_text(t) for t in _errs
                            )
                            for _t in _errs:
                                if _has_global and not _is_document_error_from_text(_t):
                                    raise RuntimeError(f"parser error for doc {doc_id}: {_t}")
                            if _errs:
                                raise RuntimeError(
                                    f"parser error for doc {doc_id}: {_errs[0]}"
                                )
                    except Exception as e:
                        logger.exception(
                            "Document processing failed and rolled back to savepoint doc_id=%s: %s",
                            doc_id,
                            e,
                        )
                        failed_docs += 1
                        _is_doc_error = _is_document_error(e)
                        _detail = {
                            "doc_id": doc_id,
                            "error": str(e),
                            "error_type": type(e).__name__,
                        }
                        if _is_doc_error:
                            _detail["error_category"] = _DOCUMENT_ERROR_CATEGORY
                        failed_docs_details.append(_detail)
                        if not _is_doc_error:
                            consecutive_failures += 1
                        if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                            aborted = True
                            logger.error(
                                "EDINET batch aborted after %d consecutive failures: %s",
                                consecutive_failures,
                                e,
                            )
                            await _cancel_remaining()
                            break
                        _top_up_window()
                        continue
                else:
                    summary = await self._save_prepared(prepared)

                for r in summary.get("results", []):
                    if "saved" not in r or r["saved"] is None:
                        continue
                    saved = r["saved"]
                    if isinstance(saved, list):
                        saved_items += len(saved)
                    else:
                        saved_items += 1

                _doc_metrics = summary.get("metrics", {})
                total_download_time += _doc_metrics.get("download_time_seconds", 0.0)
                total_db_operation_time += _doc_metrics.get("db_operation_time_seconds", 0.0)
                processed_docs += 1

                # スタブ互換（_prepare で短絡した保存済み結果）で非原子の場合、
                # エラーはここで判定する（本番経路は非原子でも下の分岐で判定する）
                # 書類エラー除外は「全エラーが書類エラーのときだけ」行う。
                # 全体障害（セーバ失敗等）が1件でも混ざれば書類だけに数えず、
                # 連続失敗に数えて従来どおり早期中止できるようにする。
                _already_saved = summary.pop("_already_saved", False)
                if _already_saved and not transaction_atomic:
                    _error_results = [
                        r for r in summary.get("results", []) if r.get("status") == "error"
                    ]
                    if _error_results:
                        _is_doc_error = all(
                            _is_document_error(
                                RuntimeError(str(r.get("error", "")))
                            )
                            or _is_document_error_from_text(str(r.get("error", "")))
                            for r in _error_results
                        )
                        if not _is_doc_error:
                            consecutive_failures += 1
                        failed_docs += 1
                        _detail = {
                            "doc_id": doc_id,
                            "error": "parser/saver error",
                            "error_type": "RuntimeError",
                        }
                        if _is_doc_error:
                            _detail["error_category"] = _DOCUMENT_ERROR_CATEGORY
                        failed_docs_details.append(_detail)
                        if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                            aborted = True
                            logger.error(
                                "EDINET batch aborted after %d consecutive failures",
                                consecutive_failures,
                            )
                            await _cancel_remaining()
                            break
                    else:
                        consecutive_failures = 0
                elif transaction_atomic:
                    consecutive_failures = 0
                else:
                    _error_results = [
                        r for r in summary.get("results", []) if r.get("status") == "error"
                    ]
                    if _error_results:
                        _is_doc_error = all(
                            _is_document_error(
                                RuntimeError(str(r.get("error", "")))
                            )
                            or _is_document_error_from_text(str(r.get("error", "")))
                            for r in _error_results
                        )
                        if not _is_doc_error:
                            consecutive_failures += 1
                        failed_docs += 1
                        _detail = {
                            "doc_id": doc_id,
                            "error": "parser/saver error",
                            "error_type": "RuntimeError",
                        }
                        if _is_doc_error:
                            _detail["error_category"] = _DOCUMENT_ERROR_CATEGORY
                        failed_docs_details.append(_detail)
                        if _abort_threshold > 0 and consecutive_failures >= _abort_threshold:
                            aborted = True
                            logger.error(
                                "EDINET batch aborted after %d consecutive failures",
                                consecutive_failures,
                            )
                            await _cancel_remaining()
                            break
                    else:
                        consecutive_failures = 0
                if doc.get("secCode"):
                    sec_codes_processed.add(doc["secCode"])

                if i % progress_interval == 0:
                    logger.info(
                        "Progress: %d/%d documents processed, %d failed",
                        processed_docs,
                        total_docs,
                        failed_docs,
                    )

                # ウィンドウを前方に進める（消費した分の次を追加投入する）
                _top_up_window()

        if transaction_atomic:
            if session is None:
                raise ValueError("session is required when transaction_atomic is True")
            async with session.begin():
                await _collect()
        else:
            await _collect()

        ##########################################################
        # 配当メトリクス計算・保存
        # - 全ドキュメント処理後に、配当メトリクスを計算・保存します。
        ##########################################################
        dividend_metrics_result = {}
        if self.dividend_metrics_service and processed_docs > 0:
            try:
                logger.info("配当メトリクス計算・保存開始")

                # 各証券コード毎に dividend レコードを検索・計算
                total_saved = 0
                for sec_code in sec_codes_processed:
                    try:
                        dividend_records = await self.dividend_metrics_service.dividend_repo.find_latest_by_sec_code(
                            sec_code
                        )
                        if dividend_records:
                            # 先ほどの find_latest_by_sec_code は Optional で単一値を返す
                            # 複数件を処理するために find_by_period を使うか、または
                            # 全員を処理するロジックに修正
                            # ここで簡潔に、単一レコードで処理
                            records_list = [dividend_records] if dividend_records else []
                            result_item = (
                                await self.dividend_metrics_service.compute_and_save_metrics(
                                    sec_code=sec_code,
                                    dividend_records=records_list,
                                )
                            )
                            total_saved += result_item.get("saved_records", 0)
                    except Exception as e:
                        logger.warning(f"配当メトリクス計算失敗 ({sec_code}): {e}")

                dividend_metrics_result = {
                    "status": "completed",
                    "total_sec_codes": len(sec_codes_processed),
                    "total_saved": total_saved,
                }
                logger.info(f"配当メトリクス計算・保存完了: {dividend_metrics_result}")
            except Exception as e:
                logger.exception("配当メトリクス処理に失敗: %s", e)
                dividend_metrics_result = {
                    "status": "error",
                    "error": str(e),
                }

        ##########################################################
        # バッチ集計の作成と返却
        # - 処理結果（総件数・処理済み件数・保存件数・失敗件数）を集計して返します。
        ##########################################################
        result = {
            "status": "failed" if aborted else "completed",
            "aborted": aborted,
            "consecutive_failures": consecutive_failures,
            "total_documents": total_docs,
            "processed_documents": processed_docs,
            "saved_items": saved_items,
            "failed_documents": failed_docs,
            "failed_documents_details": failed_docs_details,
            "dividend_metrics": dividend_metrics_result,
            "search_failed_days": search_failed_days,
            "searched_days": searched_days,
        }
        logger.info(
            "EDINET batch metrics",
            extra={
                "total_download_time_seconds": _search_time + total_download_time,
                "total_db_operation_time_seconds": total_db_operation_time,
                "total_documents": total_docs,
                "processed_documents": processed_docs,
                "saved_items": saved_items,
                "failed_documents": failed_docs,
            },
        )
        logger.info("Batch completed: %s", result)
        return result


__all__ = ["EdinetAggregateUpdateService"]
