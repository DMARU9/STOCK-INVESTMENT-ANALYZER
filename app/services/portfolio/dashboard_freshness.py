"""ダッシュボードの鮮度を保持するリクエスト横断サービス.

最後にデータ取得へ成功した時刻だけを保持し、取得失敗中はその時刻を
「最終成功」として描画する。現在時刻は流用しない。
アカウント別に状態を分離し、v1 未接続の指数／ニュースは
「失敗」ではなく「データなし」として扱い鮮度を汚染しない（retro action 4）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


class DashboardFreshnessStore:
    """アカウント別の鮮度を保持するメモリ上ストア."""

    def __init__(self) -> None:
        """空のストアで初期化する."""
        self._states: dict[int, dict[str, object]] = {}

    def _state(self, account_id: int | None = None) -> dict[str, object]:
        """アカウントの状態スロットを返す（省略/共有はキー 0）."""
        key = account_id if account_id is not None else 0
        if key not in self._states:
            self._states[key] = {
                "last_success": None,
                "last_failed": False,
                "unavailable": False,
            }
        return self._states[key]

    # 既存契約（shared slot）への互換プロパティ。
    @property
    def last_success(self) -> datetime | None:
        """共有スロットの最終成功時刻。"""
        return self._state()["last_success"]  # type: ignore[return-value]

    @property
    def last_failed(self) -> bool:
        """共有スロットの失敗状態。"""
        return bool(self._state()["last_failed"])

    def mark_success(self, at: datetime | None = None, account_id: int | None = None) -> None:
        """取得成功を記録する.

        Args:
            at: 成功時刻（tz 付き）。省略時は現在時刻（UTC）。
            account_id: 対象アカウント ID（省略時は共有）。
        """
        state = self._state(account_id)
        state["last_success"] = at or datetime.now(timezone.utc)
        state["last_failed"] = False
        state["unavailable"] = False

    def mark_failure(self, account_id: int | None = None) -> None:
        """取得失敗を記録する. 成功時刻は上書きしない."""
        state = self._state(account_id)
        state["last_failed"] = True

    def mark_unavailable(self, account_id: int | None = None) -> None:
        """v1 未接続シグナルを記録する（失敗扱いにしない）."""
        self._state(account_id)["unavailable"] = True

    def snapshot(self, account_id: int | None = None) -> tuple[str | None, bool]:
        """ヘッダ表示用の (JST の HH:MM, 失敗中) を返す.

        成功時刻が無い場合は現在時刻を流用せず `None` を返す。
        """
        state = self._state(account_id)
        last_success = state["last_success"]
        if last_success is None:
            return None, bool(state["last_failed"])
        stamp: datetime = last_success  # type: ignore[assignment]
        jst = stamp.astimezone(JST) if stamp.tzinfo else stamp.replace(tzinfo=JST)
        return jst.strftime("%H:%M"), bool(state["last_failed"])


_dashboard_freshness = DashboardFreshnessStore()


def get_dashboard_freshness() -> DashboardFreshnessStore:
    """プロセス共有の鮮度ストアを提供する（内部はアカウント別）."""
    return _dashboard_freshness


__all__ = [
    "DashboardFreshnessStore",
    "get_dashboard_freshness",
]
