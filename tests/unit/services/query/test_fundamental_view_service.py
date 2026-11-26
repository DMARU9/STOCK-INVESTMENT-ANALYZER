"""Story 2.4: `FundamentalViewService` の単体テスト.

- None→0 変換を行わないこと（FinancialQueryService を経由しない）。
- 順序・重複除去・上限・ページングを守ること。
- sec_code と JPX コードのマッピングを解決すること。
"""

from asyncio import run
from types import SimpleNamespace

import pytest

from app.services.query.fundamental_view_service import FundamentalViewService


class FakeMappingRepo:
    """JPX→sec_code 解決のフェイク."""

    def __init__(self, mapping):
        """マッピング辞書を受け取る."""
        self.mapping = mapping

    async def get_by_stock_code(self, symbol):
        """対応があれば SimpleNamespace を返す."""
        sec_code = self.mapping.get(symbol)
        return SimpleNamespace(sec_code=sec_code) if sec_code else None


class FakeDocRepo:
    """ドキュメント参照のフェイク."""

    def __init__(self, docs):
        """ドキュメント一覧を受け取る."""
        self.docs = docs

    async def get_latest_by_sec_codes(self, sec_codes):
        """sec_code に一致する最新ドキュメントを返す."""
        return [d for d in self.docs if getattr(d, "sec_code", None) in sec_codes]

    async def get(self, record_id):
        """id からドキュメントを返す."""
        return next((d for d in self.docs if d.id == record_id), None)


class FakeBalanceRepo:
    """貸借対照表のフェイク."""

    def __init__(self, records):
        """レコード一覧を受け取る."""
        self.records = records
        self.seen = None

    async def get_latest_by_sec_codes(self, sec_codes):
        """呼び出しを記録して該当レコードを返す."""
        self.seen = list(sec_codes)
        return [r for r in self.records if r.edinet_document_id in DOC_ID_TO_SEC]


class FakePlRepo:
    """損益計算書のフェイク."""

    def __init__(self, records):
        """レコード一覧を受け取る."""
        self.records = records

    async def get_latest_by_sec_codes(self, sec_codes):
        """該当レコードを返す."""
        return list(self.records)


class FakeMetricsRepo:
    """配当メトリクスのフェイク."""

    def __init__(self, records):
        """sec_code→レコードの辞書を受け取る."""
        self.records = records

    async def find_latest_by_sec_code(self, sec_code):
        """該当 sec_code のレコードを返す."""
        return self.records.get(sec_code)


DOC_ID_TO_SEC = {1: "1000001", 2: "1000002"}


@pytest.fixture
def service():
    """マッピング・ドキュメント・3テーブルのフェイクを組み立てる."""
    docs = [
        SimpleNamespace(id=1, sec_code="1000001"),
        SimpleNamespace(id=2, sec_code="1000002"),
    ]
    balance = [
        SimpleNamespace(
            edinet_document_id=1, bps=None, equity_ratio=0.42, period_end_date="2024-03-31"
        ),
        SimpleNamespace(
            edinet_document_id=2, bps=2500, equity_ratio=0.55, period_end_date="2024-03-31"
        ),
    ]
    profits = [
        SimpleNamespace(edinet_document_id=1, net_sales=1000, operating_income=100, eps=None),
        SimpleNamespace(edinet_document_id=2, net_sales=2000, operating_income=200, eps=50),
    ]
    metrics = {
        "1000001": SimpleNamespace(edinet_document_id=1, eps=12.5, period_end_date="2024-03-31"),
    }
    global DOC_ID_TO_SEC
    DOC_ID_TO_SEC = {1: "1000001", 2: "1000002"}
    return FundamentalViewService(
        balance_repo=FakeBalanceRepo(balance),
        profit_and_loss_repo=FakePlRepo(profits),
        dividend_metrics_repo=FakeMetricsRepo(metrics),
        document_repo=FakeDocRepo(docs),
        stock_code_mapping_repo=FakeMappingRepo({"7203.T": "1000001", "6758.T": "1000002"}),
    )


def test_missing_fields_are_none(service):
    """欠損した指標は None のまま返り、0 に変換されないこと."""
    result = run(service.get_comparison(["7203.T", "6758.T"]))
    first = result.items[0]
    assert first.symbol == "7203.T"
    assert first.eps == 12.5  # 配当メトリクスから採用
    assert first.bps is None
    assert first.net_income is None
    assert first.roe is None
    assert result.items[1].eps == 50
    assert result.items[1].bps == 2500


def test_order_and_dedup_and_paging(service):
    """重複除去・順序保持・ページングが機能すること."""
    all_items = run(service.get_comparison(["6758.T", "7203.T", "6758.T"]))
    assert [item.symbol for item in all_items.items] == ["6758.T", "7203.T"]
    assert all_items.total == 2

    page = run(service.get_comparison(["6758.T", "7203.T"], limit=1, offset=1))
    assert [item.symbol for item in page.items] == ["7203.T"]
    assert page.total == 2
    assert page.limit == 1
    assert page.offset == 1


def test_limit_hundred(service):
    """100件上限を超えないこと."""
    symbols = [f"{i:04d}.T" for i in range(101)]
    result = run(service.get_comparison(symbols))
    assert len(result.items) == 100
    assert result.total == 101


def test_unmapped_symbol_uses_raw_sec_code(service):
    """マッピングが無い場合は入力を sec_code として扱うこと."""
    result = run(service.get_one("1000001"))
    assert result.items[0].symbol == "1000001"
    assert result.items[0].eps == 12.5


def test_older_metrics_eps_does_not_overwrite_latest():
    """新しい決算期の EPS を古い配当メトリクスで上書きしないこと."""
    docs = [SimpleNamespace(id=7, sec_code="1000007")]
    doc_repo = FakeDocRepo(docs)
    svc = FundamentalViewService(
        balance_repo=FakeBalanceRepo([]),
        profit_and_loss_repo=FakePlRepo(
            [
                SimpleNamespace(
                    edinet_document_id=7,
                    net_sales=100,
                    operating_income=10,
                    eps=42,
                    period_end_date="2025-03-31",
                )
            ]
        ),
        dividend_metrics_repo=FakeMetricsRepo(
            {
                "1000007": SimpleNamespace(
                    edinet_document_id=7, eps=12.0, period_end_date="2020-03-31"
                )
            }
        ),
        document_repo=doc_repo,
        stock_code_mapping_repo=FakeMappingRepo({"7203.T": "1000007"}),
    )
    result = run(svc.get_one("7203.T"))
    assert result.items[0].eps == 42
    assert result.items[0].period_end_date == "2025-03-31"


def test_document_owner_fallback_for_older_record():
    """最新ドキュメント一覧に無いレコードも get() で所有者を解決すること."""
    doc = SimpleNamespace(id=9, sec_code="1000009")
    global DOC_ID_TO_SEC
    DOC_ID_TO_SEC = {9: "1000009"}

    class EmptyBatchDocRepo(FakeDocRepo):
        async def get_latest_by_sec_codes(self, sec_codes):
            return []

    doc_repo = EmptyBatchDocRepo([doc])
    svc = FundamentalViewService(
        balance_repo=FakeBalanceRepo(
            [
                SimpleNamespace(
                    edinet_document_id=9, bps=3000, equity_ratio=0.6, period_end_date="2024-03-31"
                )
            ]
        ),
        profit_and_loss_repo=FakePlRepo([]),
        dividend_metrics_repo=FakeMetricsRepo({}),
        document_repo=doc_repo,
        stock_code_mapping_repo=FakeMappingRepo({"7203.T": "1000009"}),
    )
    result = run(svc.get_one("7203.T"))
    assert result.items[0].bps == 3000
    assert result.items[0].equity_ratio == 0.6
