"""EDINET 文書のダウンロード・解凍・一度だけのパースを扱うユーティリティモジュール.

軽量ラッパーとして API クライアントからバイト列を受け取り、展開・パース・一時ファイル管理を行います。
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any, Optional

from lxml import etree

from app.services.data_synchronization.market_data.edinet.common.api_client import EdinetAPIClient

logger = logging.getLogger(__name__)


class EdinetDownloadService:
    """ダウンロード／解凍／一度だけのパースを統括するサービス.

    - `download_and_extract` は抽出先の `Path` を返す（内部 XBRL ファイルのパス）。
    - `download_and_extract_root` は `lxml.etree._Element`（パース済 root）を返す。
    - `cleanup` は抽出先ディレクトリ全体を削除する（例外はログに記録）。
      内部ファイルパスを受け取っても、`work_dir` 配下でダウンロード時生成された
      所有ディレクトリ（`tmpdir`）を特定して丸ごと消すため、ZIP と展開物が残らない。
    """

    def __init__(
        self, api_client: Optional[EdinetAPIClient] = None, work_dir: Optional[Path] = None
    ) -> None:
        """インスタンス初期化.

        テストや既存のフェッチャ互換のため `api_client` と `work_dir` は外部注入可能とする。
        """
        # API クライアント / 作業ディレクトリを受け取る（テストや既存の fetcher 互換性用）
        self.api_client: EdinetAPIClient = api_client or EdinetAPIClient()
        self.work_dir: Path = work_dir or Path("work/edinet_temp")
        self.work_dir.mkdir(parents=True, exist_ok=True)
        # download_and_extract が今回生成した一時ディレクトリを登録する。
        # 例外でパスを返せなかった場合（展開失敗・後段で例外等）の掃除に使う。
        self._temp_dirs: set[Path] = set()

    def _resolve_cleanup_target(self, path: Path) -> Optional[Path]:
        """cleanup 対象を所有ディレクトリに解決する.

        `path` が `work_dir` 配下で `tmpdir` 内のファイルなら `tmpdir` を、
        `tmpdir` 自体ならそのままを返す。`work_dir` 配下の直接の子でない場合や
        `work_dir` 外の場合は `path` 自体を返す（誤って上位を消さない）。
        `path` が `work_dir` 自体なら None を返す（`work_dir` は決して消さない）。
        """
        try:
            resolved_work = self.work_dir.resolve()
            resolved_path = Path(path).resolve()
        except Exception:
            return Path(path)
        if resolved_path == resolved_work:
            return None
        # work_dir 配下の直接の子 (`edinet_<doc>_<rand>` 等) が所有ディレクトリ
        try:
            relative = resolved_path.relative_to(resolved_work)
        except ValueError:
            return Path(path)
        parts = relative.parts
        if len(parts) >= 1:
            candidate = resolved_work / parts[0]
            if candidate.is_dir():
                return candidate
        return resolved_path

    async def download_and_extract(self, doc_id: str) -> Path:
        """ダウンロードして解凍した XBRL ファイル/ディレクトリのパスを返す.

        呼び出しは非同期。内部では既存の `EdinetDocumentFetcher.fetch` を使用する。
        展開に失敗した場合は生成した一時ディレクトリを掃除してから例外を伝播させる。
        """
        # download bytes via api_client and extract
        data = await self.api_client.download_document(doc_id)
        created_tmpdir: Optional[Path] = None

        def _sync_write_extract() -> Path:
            nonlocal created_tmpdir
            tmpdir = Path(tempfile.mkdtemp(prefix=f"edinet_{doc_id}_", dir=self.work_dir))
            created_tmpdir = tmpdir
            self._temp_dirs.add(tmpdir)
            try:
                zip_path = tmpdir / f"{doc_id}.zip"
                with open(zip_path, "wb") as f:
                    f.write(data)
                # extract
                with zipfile.ZipFile(zip_path, "r") as z:
                    z.extractall(tmpdir)
                # locate xbrl file under XBRL/PublicDoc (財務諸表本体)
                public_doc_paths = list(tmpdir.glob("**/PublicDoc/**/*.xbrl"))
                if public_doc_paths:
                    for p in public_doc_paths:
                        if "AuditDoc" not in str(p):
                            return p
                    return public_doc_paths[0]
                for p in tmpdir.rglob("*.xbrl"):
                    return p
                for p in tmpdir.rglob("*.xml"):
                    return p
                for p in tmpdir.rglob("*.htm"):
                    return p
                raise FileNotFoundError("No XBRL file found in archive")
            except Exception:
                # 失敗時はパスを返せないため、生成した一時物はここで掃除する
                self._remove_path(tmpdir)
                self._temp_dirs.discard(tmpdir)
                raise

        try:
            path = await asyncio.to_thread(_sync_write_extract)
        except Exception:
            # _sync_write_extract 内の掃除で足りないスレッド外残存を拾う
            if created_tmpdir is not None:
                self._temp_dirs.discard(created_tmpdir)
                self._remove_path(created_tmpdir)
            raise
        return path

    async def download_and_extract_root(self, doc_id: str) -> etree._Element:
        """ダウンロード→解凍→lxmlでパースして root を返す.

        パースはブロッキングなので `asyncio.to_thread` で実行する。
        パース成功・失敗いずれでも一時物は掃除する。
        """
        extracted_path = await self.download_and_extract(doc_id)
        try:

            def _parse() -> etree._Element:
                parser = etree.parse(str(extracted_path))
                return parser.getroot()

            root = await asyncio.to_thread(_parse)
            return root
        finally:
            self.cleanup(Path(extracted_path))

    def _remove_path(self, path: Path) -> None:
        """パスを削除する（失敗しても例外は投げずログのみ出す）."""
        try:
            if not path.exists():
                return
            if path.is_file():
                path.unlink()
            else:
                shutil.rmtree(path)
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.exception("抽出成果物のクリーンアップに失敗しました %s: %s", path, exc)

    def cleanup(self, path: Path) -> None:
        """抽出ディレクトリ全体を削除する。失敗しても例外は投げずログのみ出す.

        `download_and_extract` は内部 XBRL ファイルパスを返すため、
        そのまま消すと ZIP と展開ディレクトリが残る。ここでは `work_dir`
        配下の所有ディレクトリに解決して丸ごと消す。
        `path` が `work_dir` 外のファイルの場合はそのファイルだけを消し、
        `work_dir` 自体は消さない。
        """
        target = self._resolve_cleanup_target(Path(path))
        if target is None:
            # work_dir 自体は消さない（次回 mkdtemp が失敗するため）
            logger.warning("cleanup 対象が work_dir 自体のため何もしません: %s", path)
            return
        self._temp_dirs.discard(target)
        # 登録済みの一時ディレクトリが target の親/子関係にある場合も登録から外す
        self._temp_dirs = {d for d in self._temp_dirs if Path(d).resolve() != target}
        self._remove_path(target)

    def cleanup_all(self) -> None:
        """今回生成した一時ディレクトリをすべて掃除する.

        `download_and_extract` が例外でパスを返せなかった場合など、
        呼び出し側が対象パスを持たない場合のフォールバックとして使う。
        """
        for d in list(self._temp_dirs):
            self._remove_path(Path(d))
        self._temp_dirs.clear()

    async def search_documents(self, target_date: "date") -> list[dict[str, Any]]:
        """指定日付の書類を検索してメタ情報リストを返す."""
        return await self.api_client.search_documents(target_date)


__all__ = ["EdinetDownloadService"]
