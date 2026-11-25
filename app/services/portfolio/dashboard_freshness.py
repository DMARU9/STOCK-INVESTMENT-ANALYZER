"""ダッシュボードの鮮度を保持するリクエスト横断サービス.

最後にデータ取得へ成功した時刻だけを保持し、取得失敗中はその時刻を
「最終成功」として描画する。取得失敗時に現在時刻を流用しないため、
鮮度が実データと無関係な値になることを防ぐ。DB へは書き込まない。
"""

from __future__ import annotations

from datetime import datetime, timezone


class DashboardFreshnessStore:
    """最新の取得成功時刻を保持するメモリ上ストア."""

    def __init__(self) -> None:
        """成功時刻なし・失敗なしで初期化する."""
        self.last_success: datetime | None = None
        self.last_failed: bool = False

    def mark_success(self, at: datetime | None = None) -> None:
        """取得成功を記録する.

        Args:
            at: 成功時刻。省略時は現在時刻（UTC）。
        """
        self.last_success = at or datetime.now(timezone.utc)
        self.last_failed = False

    def mark_failure(self) -> None:
        """取得失敗を記録する. 成功時刻は上書きしない."""
        self.last_failed = True

    def snapshot(self) -> tuple[str | None, bool]:
        """ヘッダ表示用の時刻と失敗状態を返す.

        成功時刻が無い場合は現在時刻を流用せず `None` を返す。

        Returns:
            tuple[str | None, bool]: (HH:MM 形式の時刻, 失敗中かどうか)
        """
        if self.last_success is None:
            return None, self.last_failed
        return self.last_success.strftime("%H:%M"), self.last_failed


_dashboard_freshness = DashboardFreshnessStore()


def get_dashboard_freshness() -> DashboardFreshnessStore:
    """プロセス共有の鮮度ストアを提供する."""
    return _dashboard_freshness


__all__ = [
    "DashboardFreshnessStore",
    "get_dashboard_freshness",
]
