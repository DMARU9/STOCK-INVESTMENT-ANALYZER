"""PR: EDINET取得の並列化の回帰テスト.

対象:
1. 並列度の上限: ダウンロード・解析の同時実行数が設定値を超えない
2. 逐次との一致: 並列実行時の集計結果が逐次実行時の結果と一致する
3. 書き込み直列化: セーバ呼び出しが同時に重ならない（単一セッション前提の維持）
4. 403即時停止: ClientResponseError 403 で全体が即座に中止される
5. 連続失敗中止の維持: 並列時も元の順序で連続失敗を数えて中止する
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientResponseError

from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)


def _doc(doc_id: str) -> dict[str, Any]:
    return {
        "docID": doc_id,
        "docTypeCode": "120",
        "secCode": "72030",
        "docDescription": "有価証券報告書",
        "submitDateTime": "2025-06-20",
        "filerName": "テスト",
    }


class _DownloadService:
    """同時実行数を計測できるダウンロードの代替."""

    def __init__(self, path: Path, docs: list[dict[str, Any]], *, forbidden: bool = False):
        self._path = path
        self._docs = docs
        self._forbidden = forbidden
        self.downloaded: list[str] = []
        self.inflight = 0
        self.max_inflight = 0
        self._lock = asyncio.Lock()

    async def search_documents(self, target_date: date) -> list[dict[str, Any]]:
        return [d for d in self._docs if d["submitDateTime"] == target_date.isoformat()]

    async def download_and_extract(self, doc_id: str) -> Path:
        if self._forbidden:
            raise ClientResponseError(
                request_info=None,  # type: ignore[arg-type]
                history=(),
                status=403,
                message="Forbidden",
            )
        async with self._lock:
            self.inflight += 1
            self.max_inflight = max(self.max_inflight, self.inflight)
            self.downloaded.append(doc_id)
        try:
            await asyncio.sleep(0.02)
            return self._path
        finally:
            async with self._lock:
                self.inflight -= 1

    def cleanup(self, path: Path) -> None:
        return None


class _Converter:
    def to_pydantic(self, data: Any) -> Any:
        return data

    def from_pydantic(self, model: Any) -> Any:
        return model


def _make_service(
    tmp_path: Path,
    docs: list[dict[str, Any]],
    *,
    max_workers: int,
    forbidden: bool = False,
    saver_failures: int | None = None,
):
    xml = b"<root><d>1</d></root>"
    p = tmp_path / "s.xbrl"
    p.write_bytes(xml)

    def parser(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    saver_state = {"inflight": 0, "max_inflight": 0, "calls": 0}
    saver_lock = asyncio.Lock()

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        async with saver_lock:
            saver_state["inflight"] += 1
            saver_state["max_inflight"] = max(saver_state["max_inflight"], saver_state["inflight"])
            saver_state["calls"] += 1
            call_no = saver_state["calls"]
        try:
            await asyncio.sleep(0.01)
            if saver_failures is not None and call_no <= saver_failures:
                raise RuntimeError("saver boom")
            return {"saved": True}
        finally:
            async with saver_lock:
                saver_state["inflight"] -= 1

    download = _DownloadService(p, docs, forbidden=forbidden)
    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(parser, _Converter(), saver)],
        max_workers=max_workers,
    )
    return svc, download, saver_state


@pytest.mark.asyncio
async def test_parallel_respects_max_workers_and_matches_sequential(tmp_path: Path):
    """並列上限を守ること、集計結果が逐次実行と一致すること."""
    docs = [_doc(f"DOC{i}") for i in range(1, 13)]

    # 逐次（既定）の結果
    svc_seq, _dl_seq, state_seq = _make_service(tmp_path, docs, max_workers=1)
    seq = await svc_seq.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )

    # 並列（10）の結果
    svc_par, dl_par, state_par = _make_service(tmp_path, docs, max_workers=10)
    par = await svc_par.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )

    # 集計が逐次と一致する
    for key in ("status", "total_documents", "processed_documents", "saved_items", "failed_documents"):
        assert par[key] == seq[key], key
    assert par["status"] == "completed"
    assert par["processed_documents"] == 12
    assert par["saved_items"] == 12

    # ダウンロードは実際に並列実行され、上限を超えない（10並列指定でも全件は同時でない）
    assert dl_par.max_inflight > 1
    assert dl_par.max_inflight <= 10

    # 書き込みは直列に実行される（同時実行1）
    assert state_par["max_inflight"] == 1


@pytest.mark.asyncio
async def test_parallel_defaults_to_sequential(tmp_path: Path):
    """既定（設定なし）は逐次実行であること."""
    docs = [_doc(f"DOC{i}") for i in range(1, 6)]
    xml = b"<root><d>1</d></root>"
    p = tmp_path / "s.xbrl"
    p.write_bytes(xml)

    def parser(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    async def saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    download = _DownloadService(p, docs)
    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(parser, _Converter(), saver)],
    )
    assert svc.max_workers == 1
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert download.max_inflight == 1


@pytest.mark.asyncio
async def test_parallel_403_aborts_immediately(tmp_path: Path):
    """403 が発生したら件数によらず全体を即時停止すること."""
    docs = [_doc(f"DOC{i}") for i in range(1, 21)]
    svc, download, _state = _make_service(tmp_path, docs, max_workers=10, forbidden=True)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary.get("aborted") is True
    # 403 は最初のドキュメントで即時停止するため、ダウンロード試行は少数に収まる
    assert summary["failed_documents"] >= 1
    assert summary["failed_documents"] < 20


@pytest.mark.asyncio
async def test_parallel_window_supply_maintains_parallelism(tmp_path: Path):
    """長時間実行でもウィンドウ補充が効き、並列度が逓減しないこと.

    ウィンドウ内のタスクを消費しても補充されるため、後半でも
    ダウンロードの同時実行数が1に落ちず、max_workersに達する。
    """
    docs = [_doc(f"DOC{i}") for i in range(1, 41)]
    svc, dl, _state = _make_service(tmp_path, docs, max_workers=4)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "completed"
    assert summary["processed_documents"] == 40
    assert summary["saved_items"] == 40
    # ウィンドウ補充が効いていれば同時実行数は max_workers(4) に達する。
    # （補充が止まる実装では初回ウィンドウ以降に1へ逓減してしまう）
    assert dl.max_inflight == 4


@pytest.mark.asyncio
async def test_parallel_consecutive_failure_abort_in_order(tmp_path: Path):
    """並列時も連続失敗の早期中止が元の順序で働くこと."""
    docs = [_doc(f"DOC{i}") for i in range(1, 11)]
    svc, _dl, _state = _make_service(tmp_path, docs, max_workers=5, saver_failures=100)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        transaction_atomic=False,
    )
    assert summary["status"] == "failed"
    assert summary["failed_documents"] == 5
    assert summary["processed_documents"] == 5
    assert summary.get("aborted") is True
    assert summary.get("consecutive_failures") == 5
