"""Unit tests for app.services.market_data.disclosure.classifier."""

from __future__ import annotations

import pytest

from app.services.market_data.disclosure.classifier import classify_disclosure_title


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("2027年7月期第1四半期決算短信〔日本基準〕（連結）", "earnings"),
        ("第52期事業年度 有価証券報告書", "earnings"),
        ("2026年12月期 通期業績予想の修正に関するお知らせ", "forecast_revision"),
        ("連結業績予想の修正のお知らせ", "forecast_revision"),
        ("剰余金の配当に関するお知らせ", "dividend_revision"),
        ("期末配当金および年間配当金の決定に関するお知らせ", "dividend_revision"),
        ("自己株式の取得に関するお知らせ", "buyback_decision"),
        ("自己株式の取得に係る事項の決定に関するお知らせ", "buyback_decision"),
        ("自己株式の取得状況に関するお知らせ", "buyback_status"),
        ("上場廃止の見込みに関するお知らせ", "delisting"),
        ("整理銘柄への指定に関するお知らせ", "delisting"),
        # 自己株式の処分・失権は取得ではないため other（誤分類防止）
        (
            "譲渡制限付株式報酬としての自己株式の処分及び一部失権に関するお知らせ",
            "other",
        ),
        ("2027年2月期 11月度の業績", "other"),
        ("「追加」ストックオプションの発行内容確定に関するお知らせ", "other"),
        ("", "other"),
    ],
)
def test_classify_disclosure_title(title, expected):
    """表題パターンでカテゴリ分類されることを検証する."""
    assert classify_disclosure_title(title) == expected


def test_forecast_revision_takes_priority_over_earnings():
    """業績予想修正＋決算短信を含む表題は forecast_revision として分類する."""
    title = "2026年12月期 決算短信および業績予想の修正に関するお知らせ"
    assert classify_disclosure_title(title) == "forecast_revision"
