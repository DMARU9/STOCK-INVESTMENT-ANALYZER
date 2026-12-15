"""やのしん TDnet WEB-API からの開示イベント取得・保存サービス.

やのしん TDnet WEB-API（無料・キー不要）から適時開示一覧を取得し、
disclosure_event テーブルへ追記専用で蓄積します。

- 取得間隔: 最低 0.5 秒（既定）。API への負荷を抑えます。
- 403 / 429 時: バックオフして停止します（リトライし続けない）。
- 日次上限: 1 実行あたりの取得 API コール数の上限を設けます。
- 生 JSON 保存: 取得した一覧 JSON をファイルに保存します
  （保存先は設定可能。やのしん停止リスク対策で、取得不能時も
  保存済み JSON から再投入できます）。
- 遡及取得: fetch_date_range() で日付レンジを日単位に分割して取得します。
  2010年〜にも対応します（やのしん API は 2010年1月分まで保持）。
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Coroutine, Optional

import aiohttp
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.disclosure.disclosure_event import SOURCE_YANOSHIN, DisclosureEvent
from app.repositories.market_data.disclosure.disclosure_event_repository import (
    DisclosureEventRepository,
)
from app.services.market_data.disclosure.classifier import classify_disclosure_title
from app.utils.logger import get_logger

logger = get_logger(__name__)

# やのしん TDnet WEB-API のベース URL。
YANOSHIN_TDNET_BASE_URL = "https://webapi.yanoshin.jp/webapi/tdnet/list"

# 既定の取得間隔（秒）。設計どおり最低 0.5 秒。
DEFAULT_MIN_INTERVAL_SECONDS = 0.5

# 403 / 429 時のバイパス前に待つ最大バックオフ（秒）。
MAX_BACKOFF_SECONDS = 60.0

# HTTP クライアントのタイムアウト（秒）。
HTTP_TIMEOUT_SECONDS = 30

# 1回の API コールで取得する最大件数（やのしん API の limit パラメータ）。
DEFAULT_API_LIMIT = 10000


class TdnetFetchError(RuntimeError):
    """TDnet API の取得に失敗したことを表す例外."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        """TdnetFetchError を初期化します.

        Args:
            message: エラーメッセージ
            status_code: HTTP ステータスコード（取得できた場合）
        """
        super().__init__(message)
        self.status_code = status_code


@dataclass
class TdnetFetchResult:
    """TDnet 取得結果の集計."""

    fetched: int = 0
    inserted: int = 0
    skipped_duplicates: int = 0
    raw_json_paths: list[Path] = field(default_factory=list)


# fetch_json 関数の型: URL を受け取り (status, payload_dict) を返すコルーチン。
# テストで実 API を叩かずに済むよう、注入可能にしています。
FetchJsonFunc = Callable[[str], Coroutine[Any, Any, tuple[int, dict[str, Any]]]]


def _normalize_sec_code(company_code: str) -> str:
    """やのしん API の company_code（5桁）を証券コードに変換します.

    例: "72030" -> "7203", "130A0" -> "130A", "43910" -> "4391"
    """
    code = (company_code or "").strip()
    if len(code) == 5 and code.endswith("0"):
        return code[:4]
    return code


def _parse_pubdate(value: str) -> datetime:
    """やのしん API の pubdate 文字列を datetime に変換します.

    形式は "YYYY-MM-DD HH:MM:SS"（日時分まで有効）。
    """
    text = (value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"Invalid pubdate format: {value!r}")


def build_date_range_url(start: date, end: date, limit: int = DEFAULT_API_LIMIT) -> str:
    """日付レンジ取得 URL を組み立てます.

    Args:
        start: 開始日
        end: 終了日
        limit: 1回で取得する最大件数

    Returns:
        やのしん TDnet WEB-API の URL
    """
    key = f"{start.strftime('%Y%m%d')}-{end.strftime('%Y%m%d')}"
    return f"{YANOSHIN_TDNET_BASE_URL}/{key}.json?limit={limit}"


def build_recent_url(limit: int = DEFAULT_API_LIMIT) -> str:
    """最新順取得 URL を組み立てます.

    Args:
        limit: 1回で取得する最大件数

    Returns:
        やのしん TDnet WEB-API の URL
    """
    return f"{YANOSHIN_TDNET_BASE_URL}/recent.json?limit={limit}"


def parse_tdnet_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """やのしん API レスポンスから items リストを取り出します.

    .json は {"total_count": ..., "items": [{"Tdnet": {...}}, ...]} 形式、
    .json2 は {"total_count": ..., "items": [{...}, ...]} 形式です。
    両形式に対応します。

    Args:
        payload: やのしん API の JSON レスポンス

    Returns:
        各開示レコードの dict 一覧
    """
    items = payload.get("items") or []
    parsed: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        record = item.get("Tdnet") if isinstance(item.get("Tdnet"), dict) else item
        if isinstance(record, dict):
            parsed.append(record)
    return parsed


def payload_to_events(
    payload: dict[str, Any], source: str = SOURCE_YANOSHIN
) -> list[DisclosureEvent]:
    """やのしん API レスポンスを DisclosureEvent 一覧に変換します.

    必須項目（id / pubdate / company_code / title）が欠けるレコードは
    スキップします。表題は生のまま保持し、category は分類ルールで付与します。

    Args:
        payload: やのしん API の JSON レスポンス
        source: 取得元識別子

    Returns:
        DisclosureEvent の一覧
    """
    events: list[DisclosureEvent] = []
    for record in parse_tdnet_items(payload):
        source_id = str(record.get("id") or "").strip()
        pubdate_raw = str(record.get("pubdate") or "").strip()
        company_code = str(record.get("company_code") or "").strip()
        title = str(record.get("title") or "")
        if not source_id or not pubdate_raw or not company_code or not title.strip():
            logger.warning(
                "Skipping TDnet record with missing required fields: id=%r company_code=%r",
                source_id,
                company_code,
            )
            continue
        try:
            disclosed_at = _parse_pubdate(pubdate_raw)
        except ValueError:
            logger.warning("Skipping TDnet record with invalid pubdate: %r", pubdate_raw)
            continue
        events.append(
            DisclosureEvent(
                sec_code=_normalize_sec_code(company_code),
                disclosed_at=disclosed_at,
                title=title,
                category=classify_disclosure_title(title),
                source=source,
                source_id=source_id,
                document_url=record.get("document_url") or None,
                xbrl_url=record.get("url_xbrl") or None,
                market=record.get("markets_string") or None,
                company_name=record.get("company_name") or None,
                raw_json=json.dumps(record, ensure_ascii=False),
            )
        )
    return events


class TdnetDisclosureService:
    """やのしん TDnet WEB-API からの開示イベント取得・保存サービス."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        daily_limit: int = 5000,
        raw_json_dir: Optional[Path] = None,
        fetch_json: Optional[FetchJsonFunc] = None,
        sleep_func: Optional[Callable[[float], Coroutine[Any, Any, None]]] = None,
    ) -> None:
        """TdnetDisclosureService を初期化します.

        Args:
            session: 非同期 DB セッション
            min_interval_seconds: API コール間隔の最小値（秒）。最低 0.5 秒。
            daily_limit: 1実行あたりの API コール数上限（日次上限）。
            raw_json_dir: 生 JSON の保存先ディレクトリ（設定可能）。
            fetch_json: テスト用に注入する HTTP 取得関数。
            sleep_func: テスト用に注入する sleep 関数。
        """
        self.session = session
        self.repository = DisclosureEventRepository(session)
        self.min_interval_seconds = max(min_interval_seconds, 0.5)
        self.daily_limit = daily_limit
        self.raw_json_dir = raw_json_dir
        self._fetch_json = fetch_json
        self._sleep = sleep_func or asyncio.sleep
        self._api_calls = 0
        self._last_call_at: Optional[float] = None

    async def _default_fetch_json(self, url: str) -> tuple[int, dict[str, Any]]:
        """aiohttp で URL を取得し (status, payload) を返します."""
        timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS)
        async with aiohttp.ClientSession(timeout=timeout) as http_session:
            async with http_session.get(url) as response:
                status = response.status
                body = await response.text()
        if status != 200:
            return status, {}
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise TdnetFetchError(f"Invalid JSON response from {url}: {exc}") from exc
        if not isinstance(payload, dict):
            raise TdnetFetchError(f"Unexpected TDnet response shape from {url}")
        return status, payload

    async def _throttle(self) -> None:
        """前回コールから最低間隔を空けるよう待機します."""
        if self._last_call_at is None:
            return
        elapsed = time.monotonic() - self._last_call_at
        wait = self.min_interval_seconds - elapsed
        if wait > 0:
            await self._sleep(wait)

    async def _fetch_with_backoff(self, url: str) -> dict[str, Any]:
        """間隔制御＋バックオフ付きで1回取得します.

        403 / 429 時はバックオフして停止します（TdnetFetchError）。
        日次上限を超えた場合も TdnetFetchError を上げます。

        Args:
            url: 取得先 URL

        Returns:
            やのしん API レスポンス JSON

        Raises:
            TdnetFetchError: 上限到達・403/429・5xx 等の取得失敗時
        """
        if self._api_calls >= self.daily_limit:
            raise TdnetFetchError(
                f"Daily API call limit ({self.daily_limit}) reached; stopping fetch"
            )
        await self._throttle()
        fetch = self._fetch_json or self._default_fetch_json
        status, payload = await fetch(url)
        self._api_calls += 1
        self._last_call_at = time.monotonic()
        if status in (403, 429):
            backoff = min(self.min_interval_seconds * 8, MAX_BACKOFF_SECONDS)
            logger.warning(
                "TDnet API returned %s (url=%s); backing off %.1fs and stopping",
                status,
                url,
                backoff,
            )
            await self._sleep(backoff)
            raise TdnetFetchError(
                f"TDnet API returned HTTP {status} for {url}; stopped after backoff",
                status_code=status,
            )
        if status != 200:
            raise TdnetFetchError(f"TDnet API returned HTTP {status} for {url}", status_code=status)
        return payload

    def _save_raw_json(self, payload: dict[str, Any], key: str) -> Optional[Path]:
        """取得した一覧 JSON をファイル保存します（設定された場合のみ）.

        Args:
            payload: やのしん API レスポンス JSON
            key: ファイル名に使う取得条件キー（例: "20261215"）

        Returns:
            保存先パス（未設定時は None）
        """
        if self.raw_json_dir is None:
            return None
        self.raw_json_dir.mkdir(parents=True, exist_ok=True)
        path = self.raw_json_dir / f"tdnet_{key}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    async def _ingest_payload(self, payload: dict[str, Any], result: TdnetFetchResult) -> None:
        """レスポンスをイベント化して DB へ追記します（追記専用）."""
        events = payload_to_events(payload)
        result.fetched += len(events)
        if not events:
            return
        inserted = await self.repository.insert_ignoring_duplicates(events)
        result.inserted += len(inserted)
        result.skipped_duplicates += len(events) - len(inserted)

    async def fetch_recent(self, limit: int = DEFAULT_API_LIMIT) -> TdnetFetchResult:
        """最新順に開示イベントを取得して保存します（日次取得の入口）.

        Args:
            limit: 1回で取得する最大件数

        Returns:
            取得集計（fetched / inserted / skipped_duplicates）
        """
        result = TdnetFetchResult()
        url = build_recent_url(limit=limit)
        payload = await self._fetch_with_backoff(url)
        saved = self._save_raw_json(payload, "recent")
        if saved is not None:
            result.raw_json_paths.append(saved)
        await self._ingest_payload(payload, result)
        return result

    async def fetch_date(self, target: date) -> TdnetFetchResult:
        """指定日の開示イベントを取得して保存します.

        Args:
            target: 対象日

        Returns:
            取得集計
        """
        result = TdnetFetchResult()
        url = build_date_range_url(target, target)
        payload = await self._fetch_with_backoff(url)
        saved = self._save_raw_json(payload, target.strftime("%Y%m%d"))
        if saved is not None:
            result.raw_json_paths.append(saved)
        await self._ingest_payload(payload, result)
        return result

    async def fetch_date_range(self, start: date, end: date) -> TdnetFetchResult:
        """日付レンジの開示イベントを取得して保存します（遡及取得の入口）.

        レンジを日単位に分割して1日ずつ取得します。各日の生 JSON を
        保存するため、途中で停止しても保存済み分から再投入できます。
        日次上限（daily_limit）に達した場合はそこで停止し、
        TdnetFetchError を伝播させます。

        Args:
            start: 開始日（2010年〜対応）
            end: 終了日

        Returns:
            取得集計（レンジ全体の合計）

        Raises:
            TdnetFetchError: 日次上限到達・403/429 等の取得失敗時
        """
        if start > end:
            raise ValueError("start must be before or equal to end")
        result = TdnetFetchResult()
        current = start
        while current <= end:
            day_result = await self.fetch_date(current)
            result.fetched += day_result.fetched
            result.inserted += day_result.inserted
            result.skipped_duplicates += day_result.skipped_duplicates
            result.raw_json_paths.extend(day_result.raw_json_paths)
            # 日ごとにコミットし、途中停止しても成功分を保持します。
            await self.session.commit()
            current += timedelta(days=1)
        return result

    async def ingest_payload_file(self, payload_path: Path) -> TdnetFetchResult:
        """保存済み生 JSON ファイルを再投入します（再取得なし）.

        やのしん停止時や遡及途中で停止した場合に、保存済み一覧 JSON から
        disclosure_event へ追記専用で再投入するための入口です。
        重複は (source, source_id) 一意制約で排除されます。

        Args:
            payload_path: 生 JSON ファイルのパス

        Returns:
            再投入集計
        """
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise TdnetFetchError(f"Unexpected TDnet payload shape in {payload_path}")
        result = TdnetFetchResult()
        await self._ingest_payload(payload, result)
        return result
