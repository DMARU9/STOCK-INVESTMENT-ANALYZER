"""EDINET API へのリクエストを簡易に行うクライアントモジュール.

JSON/バイナリ取得の共通的なリトライ処理を提供します.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, cast

import aiohttp

from app.utils.config import get_settings

# EDINET API の現行ホスト。旧ホスト disclosure.edinet-fsa.go.jp は現在
# HTML エラーページへリダイレクトされ JSON として読めないため使わない。
DEFAULT_BASE_URL = "https://api.edinet-fsa.go.jp/api/v2"


def _resolve_base_url(explicit: Optional[str]) -> str:
    """ベース URL を解決する（明示指定 > 環境変数 > 設定 > 現行ホスト）.

    Settings は `.env` を読むため、テストで環境変数を差し替えた場合は
    環境変数を優先して拾う（生成ごとに再評価する）。

    Args:
        explicit: クライアント生成時に明示指定された URL（None 可）。

    Returns:
        解決後のベース URL（末尾スラッシュなし）。
    """
    if explicit:
        return explicit.rstrip("/")
    env_url = os.environ.get("EDINET_API_BASE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    try:
        settings_url = getattr(get_settings(), "EDINET_API_BASE_URL", None)
    except Exception:
        settings_url = None
    if settings_url:
        return str(settings_url).rstrip("/")
    return DEFAULT_BASE_URL


@dataclass
class EdinetAPIClient:
    """EDINET API との通信を担うクライアント.

    Attributes:
        base_url: API のベース URL
        timeout: リクエストタイムアウト秒数
        max_retries: リトライ回数
    """

    # EDINET の実運用は v2 を利用する。接続先は現行ホストが既定で、
    # 環境変数 EDINET_API_BASE_URL / Settings で上書きできる。
    base_url: Optional[str] = field(default=None)
    timeout: int = 10
    max_retries: int = 3

    def __post_init__(self) -> None:
        """ベース URL を解決して確定する."""
        self.base_url = _resolve_base_url(self.base_url)

    def _new_session(self) -> aiohttp.ClientSession:
        """新しいクライアントセッションを作る."""
        return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout))

    async def _request_json(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> Any:
        attempt = 0
        last_exc: Optional[Exception] = None
        while attempt < self.max_retries:
            attempt += 1
            # 自前生成のセッションは試行ごとに作り直して閉じる。
            # 外部から渡されたセッションは呼び出し側の所有として閉じず再利用する。
            owned_session: Optional[aiohttp.ClientSession] = None
            if session is None:
                owned_session = self._new_session()
                active_session: aiohttp.ClientSession = owned_session
            else:
                active_session = session
            try:
                async with active_session.get(
                    f"{(self.base_url or '').rstrip('/')}/{path.lstrip('/')}",
                    params=params,
                    headers=headers,
                ) as resp:
                    resp.raise_for_status()
                    try:
                        return await resp.json()
                    except (ValueError, aiohttp.ContentTypeError) as exc:
                        # JSON でない応答（HTML リダイレクト等）は原因が分かるエラーにする
                        content_type = ""
                        try:
                            content_type = str(resp.headers.get("Content-Type", ""))
                        except Exception:
                            content_type = ""
                        raise RuntimeError(
                            "EDINET API returned a non-JSON response "
                            f"(path={path}, status={getattr(resp, 'status', '?')}"
                            + (f", content_type={content_type}" if content_type else "")
                            + f"): {exc}"
                        ) from exc
            except Exception as exc:  # noqa: BLE001 - 最後は元の例外をそのまま表面化する
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * attempt)
                continue
            finally:
                if owned_session is not None:
                    await owned_session.close()
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("EDINET API request failed without an exception")

    async def _request_bytes(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> bytes:
        attempt = 0
        last_exc: Optional[Exception] = None
        while attempt < self.max_retries:
            attempt += 1
            owned_session: Optional[aiohttp.ClientSession] = None
            if session is None:
                owned_session = self._new_session()
                active_session: aiohttp.ClientSession = owned_session
            else:
                active_session = session
            try:
                async with active_session.get(
                    f"{(self.base_url or '').rstrip('/')}/{path.lstrip('/')}",
                    params=params,
                    headers=headers,
                ) as resp:
                    resp.raise_for_status()
                    return await resp.read()
            except Exception as exc:  # noqa: BLE001 - 最後は元の例外をそのまま表面化する
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * attempt)
                continue
            finally:
                if owned_session is not None:
                    await owned_session.close()
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("EDINET API request failed without an exception")

    async def search_documents(
        self,
        target_date: date,
        doc_type: int = 2,
        headers: Optional[Dict[str, str]] = None,
        session: Optional[aiohttp.ClientSession] = None,
        subscription_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """指定日付に公開された文書を検索します.

        戻り値はパース済みのJSONリストです。リトライとタイムアウトを使用します。

        Args:
            target_date: 検索対象日付
            doc_type: 文書タイプ（2: 有価証券報告書等）
            headers: 追加HTTPヘッダー
            session: 再利用するaiohttpセッション
            subscription_key: EDINET APIキー（未指定時は設定から取得）

        Returns:
            文書情報の辞書のリスト
        """
        # subscription_key が渡されなかった場合は Settings から取得を試みる
        if not subscription_key:
            settings = get_settings()
            subscription_key = cast(
                Optional[str],
                getattr(settings, "EDINET_SUBSCRIPTION_KEY", None),
            )

        # APIキーが必要な場合はparamsに追加
        params: Dict[str, Any] = {
            "date": target_date.isoformat(),
            "type": doc_type,
        }
        # キー無しでは EDINET が一覧を返さないため、無言で空を返す代わりに失敗として明示する
        if not subscription_key:
            raise RuntimeError("EDINET_SUBSCRIPTION_KEY is not set in settings")

        params["Subscription-Key"] = subscription_key

        data = await self._request_json(
            "documents.json", params=params, headers=headers, session=session
        )
        # APIが'results'キーを返す場合や、直接リストを返す場合があるため、リストに正規化する
        if isinstance(data, dict) and "results" in data:
            return data["results"]
        if isinstance(data, list):
            return data
        return []

    async def download_document(
        self,
        doc_id: str,
        doc_type: int = 1,
        subscription_key: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> bytes:
        """文書IDでZIPをダウンロードし、生のバイト列を返します.

        実運用スクリプトに合わせ、`/documents/{doc_id}` エンドポイントを使用し、
        `type` パラメータや `Subscription-Key` を渡せるようにします。
        """
        path = f"documents/{doc_id}"
        params: Dict[str, Any] = {"type": doc_type}
        headers: Dict[str, str] = {}

        # subscription_key が渡されなかった場合は Settings から取得を試みる。
        # Settings の取得に失敗した場合は例外をそのまま伝播させる（明示的にエラーにする）。
        if not subscription_key:
            settings = get_settings()  # 失敗した場合は SettingsValidationError 等が発生して伝播する
            subscription_key = cast(
                Optional[str],
                getattr(settings, "EDINET_SUBSCRIPTION_KEY", None),
            )

        # Settings にキーが無ければ明示的にエラーとする（環境変数へのフォールバックは行わない）
        if not subscription_key:
            raise RuntimeError("EDINET_SUBSCRIPTION_KEY is not set in settings")

        if subscription_key:
            # EDINETのサンプルではクエリパラメータに含めている場合があるが、
            # ヘッダとして渡すこともあるため両方に対応できるようにする
            params["Subscription-Key"] = subscription_key
            headers["Subscription-Key"] = subscription_key

        return await self._request_bytes(path, params=params, headers=headers, session=session)
