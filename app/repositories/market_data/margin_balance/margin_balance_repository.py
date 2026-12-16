"""銘柄別信用取引残高（日次）Repository モジュール.

追記専用テーブル ``margin_balance`` への冪等な一括投入と、
バックテスト・候補抽出向けの読み取りクエリを提供します。

- 同一 (target_date, sec_code, balance_type, revision) は既存行を
  UPDATE / DELETE せず、既存行の存在確認で再投入を排除します（冪等）。
- 同じ対象日で内容が変わった場合（訂正・再公表）は、サービス層が
  revision を上げて新しい行を追加し、``is_latest`` を付け替えます。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import Select, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data.margin_balance import MarginBalance, MarginBalanceDocument
from app.repositories.core.base import BaseRepository
from app.utils.logger import get_logger

logger = get_logger(__name__)

#: SQLite のバインドパラメータ上限対策のバッチサイズ（行数）
_BATCH_SIZE = 500

#: 一意キーの列
_UNIQUE_COLUMNS = ("target_date", "sec_code", "balance_type", "revision")


class MarginBalanceRepository(BaseRepository[MarginBalance]):
    """銘柄別信用取引残高 Repository."""

    def __init__(self, session: AsyncSession) -> None:
        """初期化."""
        super().__init__(session, model=MarginBalance)

    async def insert_ignore(self, records: Sequence[Dict[str, Any]]) -> int:
        """重複を無視して一括挿入します（冪等）.

        既存の一意キーと衝突する行は挿入しません。既存行は更新しません。

        Args:
            records: MarginBalance のカラムを持つ辞書のリスト

        Returns:
            int: 実際に挿入された行数
        """
        inserted = 0
        for start in range(0, len(records), _BATCH_SIZE):
            chunk = list(records[start : start + _BATCH_SIZE])
            if not chunk:
                continue
            stmt = insert(MarginBalance).values(chunk)
            stmt = stmt.on_conflict_do_nothing(
                index_elements=list(_UNIQUE_COLUMNS)
            )
            result = await self.session.execute(stmt)
            inserted += getattr(result, "rowcount", None) or 0
        return inserted

    async def existing_keys(
        self, target_date: date, revision: int
    ) -> set[Tuple[str, str, int]]:
        """対象日・版における既存行の (sec_code, balance_type) と株数を返します.

        Args:
            target_date: 対象日
            revision: 版

        Returns:
            set[tuple[str, str, int]]: (sec_code, balance_type, 買い残株数) の集合
        """
        stmt = select(
            MarginBalance.sec_code,
            MarginBalance.balance_type,
            MarginBalance.margin_buy_shares,
        ).where(
            MarginBalance.target_date == target_date,
            MarginBalance.revision == revision,
        )
        result = await self.session.execute(stmt)
        return {(row[0], row[1], int(row[2])) for row in result.all()}

    async def max_revision(self, target_date: date) -> int:
        """対象日の最大版を返します（行が無ければ 0）."""
        stmt = select(func.max(MarginBalance.revision)).where(
            MarginBalance.target_date == target_date
        )
        result = await self.session.execute(stmt)
        value = result.scalar_one_or_none()
        return int(value) if value is not None else 0

    async def mark_previous_not_latest(self, target_date: date, revision: int) -> int:
        """対象日の revision 未満の行の ``is_latest`` を False にします.

        Args:
            target_date: 対象日
            revision: 新しい版

        Returns:
            int: 更新した行数
        """
        stmt = (
            update(MarginBalance)
            .where(
                MarginBalance.target_date == target_date,
                MarginBalance.revision < revision,
                MarginBalance.is_latest.is_(True),
            )
            .values(is_latest=False)
        )
        result = await self.session.execute(stmt)
        return getattr(result, "rowcount", None) or 0

    def latest_select(self) -> Select[Tuple[MarginBalance]]:
        """最新版のみを対象にする SELECT を返します（読み取り専用）."""
        return select(MarginBalance).where(MarginBalance.is_latest.is_(True))

    async def get_latest_on(
        self, target_date: date, sec_code: Optional[str] = None
    ) -> List[MarginBalance]:
        """対象日の最新版残高を返します.

        Args:
            target_date: 対象日
            sec_code: 銘柄コード（未指定なら全銘柄）

        Returns:
            list[MarginBalance]: 残高一覧
        """
        stmt = self.latest_select().where(MarginBalance.target_date == target_date)
        if sec_code is not None:
            stmt = stmt.where(MarginBalance.sec_code == sec_code)
        stmt = stmt.order_by(MarginBalance.sec_code, MarginBalance.balance_type)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def distinct_target_dates(self, limit: Optional[int] = None) -> List[date]:
        """蓄積済みの対象日を新しい順に返します."""
        stmt = (
            select(MarginBalance.target_date)
            .distinct()
            .order_by(MarginBalance.target_date.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return [row[0] for row in result.all()]

    # ------------------------------------------------------------------
    # 時点整合（as-of）クエリ
    # ------------------------------------------------------------------

    async def list_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        balance_type: str,
        limit: int = 100,
    ) -> List[MarginBalance]:
        """指定時点で公表済みの残高を新しい順に返します（as-of）.

        ``published_at <= as_of`` の行だけを対象にします。訂正前の時点では
        訂正前の行が返り、既存行は書き換えられません。

        Args:
            sec_code: 銘柄コード（JPX 5桁）
            as_of: 基準日時
            balance_type: 種別（margin_total など）
            limit: 最大件数

        Returns:
            list[MarginBalance]: 対象日の新しい順
        """
        stmt = (
            select(MarginBalance)
            .where(
                MarginBalance.sec_code == sec_code,
                MarginBalance.balance_type == balance_type,
                MarginBalance.published_at <= as_of,
            )
            .order_by(MarginBalance.target_date.desc(), MarginBalance.revision.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_latest_asof(
        self,
        sec_code: str,
        *,
        as_of: datetime,
        balance_type: str,
    ) -> Optional[MarginBalance]:
        """指定時点で知り得た最新の残高を返します（無い場合は None）."""
        rows = await self.list_asof(
            sec_code, as_of=as_of, balance_type=balance_type, limit=1
        )
        return rows[0] if rows else None

    async def list_on_date_asof(
        self,
        target_date: date,
        *,
        as_of: datetime,
        balance_type: str,
    ) -> List[MarginBalance]:
        """対象日・指定時点で公表済みの残高を銘柄別に返します.

        同じ銘柄で複数版がある場合は ``published_at`` が最大のものだけを返します。

        Args:
            target_date: 対象日
            as_of: 基準日時
            balance_type: 種別

        Returns:
            list[MarginBalance]: 銘柄コード順
        """
        rows = await self.list_asof_rows(
            target_date=target_date, as_of=as_of, balance_type=balance_type
        )
        latest: Dict[str, MarginBalance] = {}
        for row in rows:
            prev = latest.get(row.sec_code)
            if prev is None or (
                row.published_at,
                row.revision,
            ) > (
                prev.published_at,
                prev.revision,
            ):
                latest[row.sec_code] = row
        return [latest[code] for code in sorted(latest)]

    async def list_asof_rows(
        self,
        *,
        target_date: date,
        as_of: datetime,
        balance_type: str,
    ) -> List[MarginBalance]:
        """対象日の全版を as-of で絞って返します（内部用）."""
        stmt = select(MarginBalance).where(
            MarginBalance.target_date == target_date,
            MarginBalance.balance_type == balance_type,
            MarginBalance.published_at <= as_of,
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class MarginBalanceDocumentRepository(BaseRepository[MarginBalanceDocument]):
    """取得書類（PDF）管理 Repository."""

    def __init__(self, session: AsyncSession) -> None:
        """初期化."""
        super().__init__(session, model=MarginBalanceDocument)

    async def get_by_sha(self, sha256: str) -> Optional[MarginBalanceDocument]:
        """内容ハッシュで既存書類を検索します."""
        stmt = select(MarginBalanceDocument).where(
            MarginBalanceDocument.content_sha256 == sha256
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def max_revision(self, target_date: date) -> int:
        """対象日の最大版を返します（行が無ければ 0）."""
        stmt = select(func.max(MarginBalanceDocument.revision)).where(
            MarginBalanceDocument.target_date == target_date
        )
        result = await self.session.execute(stmt)
        value = result.scalar_one_or_none()
        return int(value) if value is not None else 0

    async def add_document(self, record: Dict[str, Any]) -> MarginBalanceDocument:
        """書類レコードを追加します（呼び出し側でコミット）."""
        doc = MarginBalanceDocument(**record)
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def mark_parsed(
        self,
        document_id: int,
        note: Optional[str] = None,
        published_at: Optional[datetime] = None,
        fetched_at: Optional[datetime] = None,
    ) -> None:
        """書類の解析状態を更新します（成功時は parsed=True）.

        Args:
            document_id: 書類 ID
            note: 解析メモ（警告や失敗理由）
            published_at: 公表日時（判明した場合に更新）
            fetched_at: 取得日時（更新する場合）
        """
        values: Dict[str, Any] = {
            "parsed": note is None or not note.startswith("parse failed"),
            "parse_note": note,
        }
        if published_at is not None:
            values["published_at"] = published_at
        if fetched_at is not None:
            values["fetched_at"] = fetched_at
        stmt = (
            update(MarginBalanceDocument)
            .where(MarginBalanceDocument.id == document_id)
            .values(**values)
        )
        await self.session.execute(stmt)

    async def list_target_dates(self) -> List[date]:
        """解析済み（蓄積済み）の対象日を返します."""
        stmt = (
            select(MarginBalanceDocument.target_date)
            .where(MarginBalanceDocument.parsed.is_(True))
            .distinct()
            .order_by(MarginBalanceDocument.target_date)
        )
        result = await self.session.execute(stmt)
        return [row[0] for row in result.all()]

    async def list_documents(self, target_date: Optional[date] = None) -> List[MarginBalanceDocument]:
        """書類の一覧を返します."""
        stmt = select(MarginBalanceDocument)
        if target_date is not None:
            stmt = stmt.where(MarginBalanceDocument.target_date == target_date)
        stmt = stmt.order_by(
            MarginBalanceDocument.target_date.desc(),
            MarginBalanceDocument.revision.desc(),
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
