"""IRBANK REST API クライアント.

- APIキーは環境変数 IRBANK_API_KEY 優先、無ければ ~/.config/irbank/api_key を読む。
- キー値はログ・例外メッセージに出さない。
- 429 は IrbankRateLimitError を送出し、呼び出し側が当日分を打ち切れるようにする。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://api.irbank.net/v1"
DEFAULT_KEY_PATH = Path.home() / ".config/irbank/api_key"
ENV_API_KEY = "IRBANK_API_KEY"
DEFAULT_TIMEOUT_SECONDS = 30


class IrbankApiError(RuntimeError):
    """IRBANK API 呼び出し失敗."""

    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class IrbankAuthError(IrbankApiError):
    """APIキー未設定/認証失敗."""


class IrbankRateLimitError(IrbankApiError):
    """日次上限超過(429)."""


def load_irbank_api_key(
    *,
    env_var: str = ENV_API_KEY,
    key_path: Path = DEFAULT_KEY_PATH,
) -> str:
    """APIキーを環境変数優先で読み込む.

    Returns:
        str: APIキー

    Raises:
        IrbankAuthError: どちらにもキーが無い場合
    """
    env_value = os.environ.get(env_var)
    if env_value and env_value.strip():
        return env_value.strip()

    if key_path.is_file():
        content = key_path.read_text(encoding="utf-8").strip()
        if content:
            # 1行目のみ使用（余計な改行/空白を無視）
            return content.splitlines()[0].strip()

    raise IrbankAuthError(
        f"IRBANK API key is not configured. Set {env_var} or create {key_path} (permission 600)."
    )


@dataclass(frozen=True)
class IrbankUsage:
    """GET /v1/usage の最小表現."""

    used: Optional[int] = None
    limit: Optional[int] = None
    remaining: Optional[int] = None
    raw: Optional[dict[str, Any]] = None


class IrbankClient:
    """最小の IRBANK API クライアント（urllib ベース）."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = (api_key or load_irbank_api_key()).strip()
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    @property
    def base_url(self) -> str:
        return self._base_url

    def _request_json(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        url = f"{self._base_url}{path}"
        if params:
            # None は送らない
            filtered = {k: v for k, v in params.items() if v is not None}
            if filtered:
                url = f"{url}?{urlencode(filtered)}"
        req = Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
                "User-Agent": "stock-investment-analyzer/irbank-batch",
            },
        )
        try:
            with urlopen(req, timeout=self._timeout_seconds) as resp:  # noqa: S310 - fixed API endpoint
                body = resp.read().decode("utf-8")
                if not body:
                    return None
                return json.loads(body)
        except HTTPError as e:
            status = getattr(e, "code", None)
            # ボディはデバッグに有用だがキーは含まれない想定。念のため長さ制限。
            detail = ""
            try:
                raw = e.read().decode("utf-8", errors="replace")
                detail = raw[:300]
            except Exception:
                detail = ""
            if status == 429:
                raise IrbankRateLimitError(
                    f"IRBANK API rate limit exceeded (HTTP 429). {detail}".strip(),
                    status_code=429,
                ) from e
            if status in (401, 403):
                raise IrbankAuthError(
                    f"IRBANK API authentication failed (HTTP {status}).",
                    status_code=status,
                ) from e
            raise IrbankApiError(
                f"IRBANK API request failed (HTTP {status}) for {path}. {detail}".strip(),
                status_code=status,
            ) from e
        except URLError as e:
            raise IrbankApiError(f"IRBANK API connection failed for {path}: {e.reason}") from e
        except json.JSONDecodeError as e:
            raise IrbankApiError(f"IRBANK API returned invalid JSON for {path}: {e}") from e

    def get_usage(self) -> IrbankUsage:
        """使用量を取得。未対応/失敗時は空を返すのではなく例外にするのは呼び出し側判断。"""
        data = self._request_json("/usage")
        if not isinstance(data, dict):
            return IrbankUsage(raw={"value": data})
        # フィールド名は仕様差異があり得るので複数候補を見る
        used = _to_int(data.get("used") or data.get("count") or data.get("request_count"))
        limit = _to_int(data.get("limit") or data.get("daily_limit") or data.get("max"))
        remaining = _to_int(data.get("remaining") or data.get("remain") or data.get("left"))
        if remaining is None and used is not None and limit is not None:
            remaining = max(limit - used, 0)
        return IrbankUsage(used=used, limit=limit, remaining=remaining, raw=data)

    def get_jsf_margin_daily(self, code: str, *, period: str = "1y") -> Any:
        return self._request_json(f"/securities/{code}/jsf-margin-daily", {"period": period})

    def get_weekly_margin_balance(self, code: str, *, period: str = "52w") -> Any:
        return self._request_json(f"/securities/{code}/weekly-margin-balance", {"period": period})

    def get_dividends(self, edinet_code: str, *, years: Optional[int] = None) -> Any:
        params: dict[str, Any] = {"edinet_code": edinet_code}
        if years is not None:
            params["years"] = years
        return self._request_json("/dividends", params)


def _to_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
