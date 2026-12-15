"""Stock master saver utilities.

このモジュールは `StockMasterSaver` を提供し、マスターテーブル生成と
銘柄データの FK化を含むバッチ永続化処理を実装します。

取得スナップショットの保存では、現行マスタ（`stock_master`）を削除せず
差分で更新します。

- JPX 一覧に存在する銘柄は upsert して `is_active=1` とします。
- 前回存在したが今回一覧から消えた銘柄は、行を削除せず `is_active=0`
  （廃止）として残します（属性と判明日は保持します）。
- 同時に `stock_master_history` へ SCD Type 2 の期間として追記します
  （属性変更・廃止・再上場を時点付きで保持し、過去時点ユニバースを再現可能にします）。

`limit` 付きの部分取得（サンプル取得）は未観測銘柄を廃止と誤認しないため、
履歴・廃止反映の対象外とし、履歴リポジトリも呼びません。
"""

import logging
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.stock_master import (
    IS_ACTIVE,
    IS_INACTIVE,
    StockMaster,
    StockMasterHistory,
)
from app.repositories.market_data.stock_master import (
    MarketCategoryMasterRepository,
    ScaleMasterRepository,
    Sector17MasterRepository,
    Sector33MasterRepository,
    StockMasterHistoryRepository,
    StockMasterRepository,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_snapshot_date(value: Any) -> date:
    """JPX の `data_date`（YYYYMMDD 形式の文字列等）を取得日（date）へ変換します.

    変換できない場合は当プログラム実行日（UTC）を返します。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        text = value.strip()
        for fmt in ("%Y%m%d", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return datetime.now().date()


class StockMasterSaver:
    """銘柄マスタ + マスターテーブルレコードの永続化処理をカプセル化します.

    このクラスは以下のフローを実装：
    1. JPX raw データから unique なマスター値を抽出
    2. マスターテーブル（4個）を生成（upsert）
    3. raw stock data を FK参照に変換
    4. StockMaster を差分更新（削除しない）+ 履歴へ追記
    """

    def __init__(
        self,
        stock_master_repo: StockMasterRepository,
        batch_size: int = 500,
        stock_master_history_repo: Optional[StockMasterHistoryRepository] = None,
    ):
        """初期化.

        Args:
            stock_master_repo: StockMaster 永続化用リポジトリ
            batch_size: batch 処理のサイズ
            stock_master_history_repo: 履歴リポジトリ（未指定時は同一セッションで生成。
                モック等のテストでは None のままにでき、その場合は履歴追記を行いません）
        """
        self.stock_master_repo = stock_master_repo
        self.session = stock_master_repo.session
        self.stock_master_history_repo = stock_master_history_repo

        # マスター Repository を session から初期化
        self.market_repo = MarketCategoryMasterRepository(self.session)
        self.sector_33_repo = Sector33MasterRepository(self.session)
        self.sector_17_repo = Sector17MasterRepository(self.session)
        self.scale_repo = ScaleMasterRepository(self.session)
        self.batch_size = batch_size

    def _get_history_repo(self) -> Optional[StockMasterHistoryRepository]:
        """履歴リポジトリを取得します（未指定時は同一セッションで生成）.

        セッションがモック等で実セッションでない場合は生成せず None を返します
        （単体テストのモック利用時に履歴処理をスキップするため）。
        """
        if self.stock_master_history_repo is not None:
            return self.stock_master_history_repo
        if isinstance(self.session, AsyncSession):
            self.stock_master_history_repo = StockMasterHistoryRepository(self.session)
            return self.stock_master_history_repo
        return None

    async def _create_masters(self, data_dict: dict[str, Any]) -> dict[str, Any]:
        """マスターテーブル作成（upsert）.

        Args:
            data_dict (dict): fetcher.fetch_and_extract_masters() の戻り値

        Returns:
            dict[str, Any]: マスターオブジェクトのマッピング
        """
        logger.info("Creating master tables...")

        # Step 1: 市場区分マスター
        market_masters = {}
        for code, name in data_dict.get("market_categories", {}).items():
            market_master, _ = await self.market_repo.get_or_create(code, name)
            market_masters[code] = market_master

        # Step 2: 業種33マスター
        sector_33_masters = {}
        for code, name in data_dict.get("sector_33", {}).items():
            sector_33_master, _ = await self.sector_33_repo.get_or_create(code, name)
            sector_33_masters[code] = sector_33_master

        # Step 3: 業種17マスター
        sector_17_masters = {}
        for code, name in data_dict.get("sector_17", {}).items():
            sector_17_master, _ = await self.sector_17_repo.get_or_create(code, name)
            sector_17_masters[code] = sector_17_master

        # Step 4: 規模マスター
        scale_masters = {}
        for code, name in data_dict.get("scale", {}).items():
            scale_master, _ = await self.scale_repo.get_or_create(code, name)
            scale_masters[code] = scale_master

        logger.info(
            "✅ Masters created",
            extra={
                "market_count": len(market_masters),
                "sector_33_count": len(sector_33_masters),
                "sector_17_count": len(sector_17_masters),
                "scale_count": len(scale_masters),
            },
        )

        return {
            "market_masters": market_masters,
            "sector_33_masters": sector_33_masters,
            "sector_17_masters": sector_17_masters,
            "scale_masters": scale_masters,
        }

    async def _prepare_stock_data(
        self,
        stocks: list[dict[str, Any]],
        master_map: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """raw stock data を FK参照に変換.

        Args:
            stocks (list[dict]): JPX からの正規化済みデータ（dict形式）
            master_map (dict): _create_masters() の戻り値

        Returns:
            list[dict]: FK参照に変換されたレコード辞書リスト
        """
        logger.info(f"Preparing {len(stocks)} stock records...")

        prepared = []
        for stock in stocks:
            # stock が dict の場合と StockMasterNormalized オブジェクトの場合に対応
            market_category = (
                stock.get("market_category") if isinstance(stock, dict) else stock.market_category
            )
            sector_code_33 = (
                stock.get("sector_code_33") if isinstance(stock, dict) else stock.sector_code_33
            )
            sector_code_17 = (
                stock.get("sector_code_17") if isinstance(stock, dict) else stock.sector_code_17
            )
            scale_code = stock.get("scale_code") if isinstance(stock, dict) else stock.scale_code

            # マスターテーブルから ID 取得
            market_obj = master_map["market_masters"].get(market_category)
            sector_33_obj = master_map["sector_33_masters"].get(sector_code_33)
            sector_17_obj = master_map["sector_17_masters"].get(sector_code_17)
            scale_obj = master_map["scale_masters"].get(scale_code)

            # stock_code, stock_name, data_date, is_active をdict/objの両方に対応
            stock_code = stock.get("stock_code") if isinstance(stock, dict) else stock.stock_code
            stock_name = stock.get("stock_name") if isinstance(stock, dict) else stock.stock_name
            data_date = stock.get("data_date") if isinstance(stock, dict) else stock.data_date
            is_active = stock.get("is_active") if isinstance(stock, dict) else stock.is_active

            # FK 参照に変換
            prepared_record = {
                "stock_code": stock_code,
                "stock_name": stock_name,
                "market_category_id": market_obj.id if market_obj else None,
                "sector_33_id": sector_33_obj.id if sector_33_obj else None,
                "sector_17_id": sector_17_obj.id if sector_17_obj else None,
                "scale_id": scale_obj.id if scale_obj else None,
                "data_date": data_date,
                "is_active": is_active,
            }
            prepared.append(prepared_record)

        return prepared

    async def save_with_masters(
        self, data_dict: dict[str, Any], *, is_partial_snapshot: bool = False
    ) -> int:
        """End-to-end: マスター生成 + StockMaster FK化セーブ（履歴保持付き）.

        Args:
            data_dict (dict): fetcher.fetch_and_extract_masters() の戻り値
            is_partial_snapshot (bool): True の場合は limit 付き部分取得として扱い、
                未観測銘柄の廃止反映と履歴追記を行いません。

        Returns:
            int: 処理した StockMaster レコード数（upsert された銘柄数）

        Raises:
            Exception: 予期しないエラー発生時（トランザクション rollback 後に re-raise）
        """
        try:
            # Step 1: マスターテーブル作成
            masters = await self._create_masters(data_dict)

            # Step 2: stock data 変換
            prepared_stocks = await self._prepare_stock_data(data_dict["stocks"], masters)

            # Step 3: StockMaster の差分更新（削除しない）+ 履歴追記
            total_records = await self._upsert_stock_master_batch(
                prepared_stocks, is_partial_snapshot=is_partial_snapshot
            )

            logger.info("✅ All data saved successfully", extra={"total_stocks": total_records})
            return total_records

        except Exception as e:
            await self.session.rollback()
            logger.error(f"❌ Error during save: {e}")
            raise

    async def _upsert_stock_master_batch(
        self, records: list[dict[str, Any]], *, is_partial_snapshot: bool = False
    ) -> int:
        """StockMaster を差分更新し、履歴へ追記します（削除は行いません）.

        - 今回観測された銘柄: `bulk_upsert` で現行マスタへ反映します（is_active=1）。
        - 前回存在したが今回観測されなかった銘柄: 行を削除せず `is_active=0`
          （廃止）として更新し、`data_date` を取得日に更新します。
          部分取得（`is_partial_snapshot=True`）の場合はこの廃止反映を行いません。
        - 履歴: 取得日を境界として `stock_master_history` へ追記します
          （部分取得時は履歴も追記しません）。

        Args:
            records (list[dict]): FK 参照に変換されたレコード辞書リスト
            is_partial_snapshot (bool): True の場合は廃止反映・履歴追記をスキップします

        Returns:
            int: upsert 処理した合計件数（観測された銘柄数）
        """
        if not records:
            return 0

        # 取得日（履歴の valid_from / valid_to の境界）。先頭銘柄の data_date を代表とします。
        snapshot_date = _parse_snapshot_date(records[0].get("data_date"))

        # 既存の現行マスタ（廃止検知用）。実セッションでない場合（モック利用時）は
        # 空として扱い、廃止反映・履歴追記は行いません。
        existing_rows: list[StockMaster] = []
        if isinstance(self.session, AsyncSession):
            result = await self.session.execute(
                select(StockMaster).where(StockMaster.is_active == IS_ACTIVE)
            )
            existing_rows = list(result.scalars().all())

        observed_codes = {
            str(record["stock_code"]) for record in records if record.get("stock_code")
        }

        # 廃止検知: 前回有効だったが今回観測されなかった銘柄を inactive として残します
        delisted_records: list[dict[str, Any]] = []
        if not is_partial_snapshot:
            for row in existing_rows:
                if row.stock_code in observed_codes:
                    continue
                delisted_records.append(
                    {
                        "stock_code": row.stock_code,
                        "stock_name": row.stock_name,
                        "market_category_id": row.market_category_id,
                        "sector_33_id": row.sector_33_id,
                        "sector_17_id": row.sector_17_id,
                        "scale_id": row.scale_id,
                        "data_date": snapshot_date.strftime("%Y%m%d"),
                        "is_active": IS_INACTIVE,
                    }
                )

        # batch upsert（観測銘柄 + 廃止銘柄）。行は削除しません。
        total = 0
        all_records = list(records) + delisted_records
        for i in range(0, len(all_records), self.batch_size):
            chunk = all_records[i : i + self.batch_size]
            affected = await self.stock_master_repo.bulk_upsert(chunk)
            total += int(affected or 0)
            logger.info(
                "Processed batch",
                extra={"batch_number": i // self.batch_size + 1, "batch_size": len(chunk)},
            )

        # 履歴へ追記（部分取得時は未観測銘柄を廃止と誤認しないため行いません）
        if not is_partial_snapshot:
            history_repo = self._get_history_repo()
            if history_repo is not None:
                history_records = [
                    StockMasterHistory(
                        stock_code=str(record["stock_code"]),
                        stock_name=str(record["stock_name"]),
                        market_category_id=record.get("market_category_id"),
                        sector_33_id=record.get("sector_33_id"),
                        sector_17_id=record.get("sector_17_id"),
                        scale_id=record.get("scale_id"),
                        is_active=int(record.get("is_active") or IS_ACTIVE),
                        valid_from=snapshot_date,
                        valid_to=None,
                    )
                    for record in records
                    if record.get("stock_code")
                ]
                inserted = await history_repo.record_snapshot(history_records, as_of=snapshot_date)
                if inserted:
                    logger.info(
                        "Stock master history appended",
                        extra={"inserted": len(inserted), "as_of": str(snapshot_date)},
                    )

        # 戻り値は観測銘柄数（従来の updated_count の意味を維持します）
        return len(records)


__all__ = ["StockMasterSaver"]
