"""StockMasterHistoryRepository の単体テスト（実 SQLite DB 使用）.

実DB（インメモリ SQLite）で SCD Type 2 の期間管理と as-of クエリを検証します。
テストデータはフィクスチャとしてコード内に定義し、実 JPX データは使用しません。

検証内容:
- 初回スナップショットで履歴期間が追加されること
- 属性が変わった銘柄で旧期間が閉じられ新期間が追加されること（市場区分・業種の変更）
- JPX 一覧から消えた銘柄が廃止（is_active=0）として残り、消えないこと
- 無変更再取得で履歴が増えないこと（冪等性）
- 過去時点ユニバース（list_universe_asof / list_stock_codes_asof）が
  過去の日付で当時の銘柄一覧を再現できること
- 廃止銘柄の再上場で active 期間が再開されること
- 追記専用であること（update / delete が禁止されること）
"""

from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.core.base import Base
from app.models.market_data.stock_master import (
    MarketCategoryMaster,
    ScaleMaster,
    Sector17Master,
    Sector33Master,
    StockMasterHistory,
)
from app.repositories.market_data.stock_master import StockMasterHistoryRepository

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session():
    """インメモリ SQLite セッション（履歴保存用テーブルを作成）.

    FK 先のマスターテーブルも合わせて作成し、属性変更に使う ID を用意します。
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    MarketCategoryMaster.__table__,
                    Sector33Master.__table__,
                    Sector17Master.__table__,
                    ScaleMaster.__table__,
                    StockMasterHistory.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db_session:
        # 属性変更テスト用のマスター（市場区分2種・業種2種）を投入します
        db_session.add_all(
            [
                MarketCategoryMaster(id=1, code="Prime", name="プライム市場"),
                MarketCategoryMaster(id=2, code="Standard", name="スタンダード市場"),
                Sector33Master(id=1, code="33A", name="業種A"),
                Sector33Master(id=2, code="33B", name="業種B"),
                Sector17Master(id=1, code="17A", name="業種17A"),
                ScaleMaster(id=1, code="L", name="Large"),
            ]
        )
        await db_session.commit()
        yield db_session
    await engine.dispose()


@pytest_asyncio.fixture
async def repo(session: AsyncSession) -> StockMasterHistoryRepository:
    """履歴リポジトリを返します."""
    return StockMasterHistoryRepository(session)


def _row(
    stock_code: str,
    stock_name: str = "テスト銘柄",
    *,
    market_category_id: int = 1,
    sector_33_id: int = 1,
    sector_17_id: int = 1,
    scale_id: int = 1,
    is_active: int = 1,
    valid_from: date = date(2025, 1, 10),
    valid_to: date | None = None,
) -> StockMasterHistory:
    """履歴行（観測レコード）を作成します."""
    return StockMasterHistory(
        stock_code=stock_code,
        stock_name=stock_name,
        market_category_id=market_category_id,
        sector_33_id=sector_33_id,
        sector_17_id=sector_17_id,
        scale_id=scale_id,
        is_active=is_active,
        valid_from=valid_from,
        valid_to=valid_to,
    )


async def test_record_snapshot_first_time_adds_open_periods(repo, session):
    """初回スナップショットで各銘柄の開放期間が追加されることを検証する."""
    inserted = await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()

    assert len(inserted) == 2
    history = await repo.list_history_by_stock_code("7203")
    assert len(history) == 1
    assert history[0].valid_from == date(2025, 1, 10)
    assert history[0].valid_to is None
    assert history[0].is_active == 1


async def test_record_snapshot_unchanged_is_idempotent(repo, session):
    """属性が変わらない再取得では履歴が増えないことを検証する."""
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 1, 10))
    await session.commit()

    inserted = await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 1, 17))
    await session.commit()

    assert inserted == []
    history = await repo.list_history_by_stock_code("7203")
    assert len(history) == 1
    assert history[0].valid_to is None


async def test_record_snapshot_attribute_change_closes_old_period(repo, session):
    """市場区分が変わった銘柄で旧期間が閉じられ新期間が追加されることを検証する."""
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 1, 10))
    await session.commit()

    inserted = await repo.record_snapshot(
        [_row("7203", "トヨタ", market_category_id=2, sector_33_id=2)],
        as_of=date(2025, 2, 10),
    )
    await session.commit()

    assert len(inserted) == 1
    history = await repo.list_history_by_stock_code("7203")
    assert len(history) == 2
    # 新期間（市場区分変更後）が開放期間で、旧期間は変更日に閉じられます
    assert history[0].market_category_id == 2
    assert history[0].sector_33_id == 2
    assert history[0].valid_from == date(2025, 2, 10)
    assert history[0].valid_to is None
    assert history[1].market_category_id == 1
    assert history[1].valid_to == date(2025, 2, 10)


async def test_record_snapshot_missing_stock_becomes_delisted(repo, session):
    """JPX 一覧から消えた銘柄が廃止として残り、消えないことを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()

    # 2025-03-10 の取得ではソニー（6758）が一覧から消えた想定
    inserted = await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 10))
    await session.commit()

    assert len(inserted) == 1
    assert inserted[0].stock_code == "6758"
    # 廃止銘柄の履歴は消えず、廃止期間として残ります（属性は保持されます）
    history = await repo.list_history_by_stock_code("6758")
    assert len(history) == 2
    assert history[0].is_active == 0
    assert history[0].stock_name == "ソニー"
    assert history[0].valid_from == date(2025, 3, 10)
    assert history[0].valid_to is None
    assert history[1].is_active == 1
    assert history[1].valid_to == date(2025, 3, 10)


async def test_record_snapshot_repeated_delisted_is_not_duplicated(repo, session):
    """既に廃止期間が開いている銘柄を再検知しないことを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 10))
    await session.commit()

    inserted = await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 17))
    await session.commit()

    assert inserted == []
    history = await repo.list_history_by_stock_code("6758")
    assert len(history) == 2


async def test_record_snapshot_relisted_stock_becomes_active_again(repo, session):
    """廃止後に再上場した銘柄で active 期間が再開されることを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 10))
    await session.commit()

    # 2025-06-10 の取得でソニーが再上場した想定
    inserted = await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 6, 10),
    )
    await session.commit()

    assert len(inserted) == 1
    history = await repo.list_history_by_stock_code("6758")
    assert len(history) == 3
    assert history[0].is_active == 1
    assert history[0].valid_from == date(2025, 6, 10)
    assert history[0].valid_to is None
    assert history[1].is_active == 0
    assert history[1].valid_to == date(2025, 6, 10)


async def test_list_universe_asof_reconstructs_past_universe(repo, session):
    """過去の日付指定で当時のユニバースが再現できることを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー"), _row("9984", "ソフトバンク")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()
    # 2025-03-10: ソニーが廃止され、キリン（2503）が上場した想定
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("9984", "ソフトバンク"), _row("2503", "キリン")],
        as_of=date(2025, 3, 10),
    )
    await session.commit()

    # 廃止前（2025-02-01）: ソニーを含む3銘柄
    assert await repo.list_stock_codes_asof(as_of=date(2025, 2, 1)) == ["6758", "7203", "9984"]
    # 廃止後（2025-03-15）: ソニーが外れ、キリンが入った2...3銘柄
    assert await repo.list_stock_codes_asof(as_of=date(2025, 3, 15)) == ["2503", "7203", "9984"]
    # 期間境界の日（取得日）では廃止後の状態になります
    assert await repo.list_stock_codes_asof(as_of=date(2025, 3, 10)) == ["2503", "7203", "9984"]


async def test_list_universe_asof_includes_delisted_when_not_active_only(repo, session):
    """active_only=False で廃止期間中の銘柄も含まれることを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 10))
    await session.commit()

    all_rows = await repo.list_universe_asof(as_of=date(2025, 3, 15), active_only=False)
    assert [row.stock_code for row in all_rows] == ["6758", "7203"]
    delisted = [row for row in all_rows if row.stock_code == "6758"][0]
    assert delisted.is_active == 0


async def test_get_asof_returns_attributes_at_point_in_time(repo, session):
    """get_asof が時点ごとに異なる属性を返すことを検証する."""
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 1, 10))
    await session.commit()
    await repo.record_snapshot(
        [_row("7203", "トヨタ", market_category_id=2, sector_33_id=2)],
        as_of=date(2025, 2, 10),
    )
    await session.commit()

    before = await repo.get_asof("7203", as_of=date(2025, 1, 20))
    after = await repo.get_asof("7203", as_of=date(2025, 2, 20))
    assert before is not None and before.market_category_id == 1
    assert after is not None and after.market_category_id == 2
    # 存在しない銘柄・上場前の日付では None です
    assert await repo.get_asof("9999", as_of=date(2025, 1, 20)) is None
    assert await repo.get_asof("7203", as_of=date(2025, 1, 1)) is None
    assert await repo.exists_asof("7203", as_of=date(2025, 1, 20)) is True


async def test_exists_asof_false_for_delisted_stock(repo, session):
    """廃止期間中は exists_asof が False になることを検証する."""
    await repo.record_snapshot(
        [_row("7203", "トヨタ"), _row("6758", "ソニー")],
        as_of=date(2025, 1, 10),
    )
    await session.commit()
    await repo.record_snapshot([_row("7203", "トヨタ")], as_of=date(2025, 3, 10))
    await session.commit()

    assert await repo.exists_asof("6758", as_of=date(2025, 2, 1)) is True
    assert await repo.exists_asof("6758", as_of=date(2025, 3, 15)) is False


async def test_update_and_delete_are_forbidden(repo):
    """追記専用のため update / delete が禁止されることを検証する."""
    with pytest.raises(RuntimeError):
        await repo.update(1, {"stock_name": "改名"})
    with pytest.raises(RuntimeError):
        await repo.delete(1)
