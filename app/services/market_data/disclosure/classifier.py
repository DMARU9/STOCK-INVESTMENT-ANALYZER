"""TDnet 開示表題の分類ルール.

表題パターンで category を付与します。分類ルールはコード側に置き、
生の表題は disclosure_event.title に必ず保持します。そのためルール変更時は
過去レコードを classify_disclosure_title() で再分類できます。

優先順位: 決定的なもの（上場廃止・自己株式・配当・業績予想修正）を
包括的な earnings より先に判定します。
"""

from __future__ import annotations

from app.models.market_data.disclosure.disclosure_event import (
    CATEGORY_BUYBACK_DECISION,
    CATEGORY_BUYBACK_STATUS,
    CATEGORY_DELISTING,
    CATEGORY_DIVIDEND_REVISION,
    CATEGORY_EARNINGS,
    CATEGORY_FORECAST_REVISION,
    CATEGORY_OTHER,
)

# (category, 表題に含まれれば該当するキーワード群) の優先順位付きリスト。
# 上から順に判定し、最初に一致したものを返します。
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # 上場廃止
    (
        CATEGORY_DELISTING,
        (
            "上場廃止",
            "上場廃止の見込み",
            "上場廃止に該当",
            "整理銘柄",
        ),
    ),
    # 自己株式の取得に関するお知らせ / 決定（decision）
    (
        CATEGORY_BUYBACK_DECISION,
        (
            "自己株式の取得に関するお知らせ",
            "自己株式の取得に係る事項の決定",
            "自己株式の取得の決定",
            "自己株式の取得に関する決議",
            "自己株式取得に係る事項の決定",
        ),
    ),
    # 自己株式の取得状況（status）。処分・消却は decision でも status でもないため
    # ここに含めず other に落ちます（誤分類防止）。
    (
        CATEGORY_BUYBACK_STATUS,
        (
            "自己株式の取得状況",
            "自己株式の取得結果",
            "取得状況に関するお知らせ",
        ),
    ),
    # 配当予想の修正・配当に関するお知らせ（dividend_revision）
    (
        CATEGORY_DIVIDEND_REVISION,
        (
            "配当予想の修正",
            "配当予想に関するお知らせ",
            "剰余金の配当に関するお知らせ",
            "剰余金の配当（",
            "配当の決定",
            "配当金の決定",
            "期末配当金",
            "中間配当金",
            "配当に関するお知らせ",
        ),
    ),
    # 業績予想の修正（forecast_revision）
    (
        CATEGORY_FORECAST_REVISION,
        (
            "業績予想の修正",
            "連結業績予想の修正",
            "業績予想に関するお知らせ",
            "業績予想の変更",
            "通期業績予想の修正",
        ),
    ),
    # 決算短信・財務諸表（earnings）
    (
        CATEGORY_EARNINGS,
        (
            "決算短信",
            "四半期報告書",
            "半期報告書",
            "有価証券報告書",
            "財務諸表",
            "決算発表",
        ),
    ),
)


def classify_disclosure_title(title: str) -> str:
    """開示表題をパターンで分類します.

    Args:
        title: 開示表題（生テキスト）

    Returns:
        分類カテゴリ文字列。いずれのルールにも一致しない場合は other。
    """
    text = title or ""
    for category, keywords in _CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return category
    return CATEGORY_OTHER
