"""PR: 逐次+原子モードでの失敗集計・安全停止の回帰テスト（検品指摘対応）.

既定構成（max_workers=1 × transaction_atomic=True）でセーバが恒常的に
失敗する場合、従来どおり検出・集計され、連続失敗で全体が中止されること。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.services.data_synchronization.market_data.edinet.update_service import (
    EdinetAggregateUpdateService,
)


def _doc(doc_id: str) -> dict[str, Any]:
    return {
        "docID": doc_id,
        "docTypeCode": "120",
        "secCode": "72030",
        "submitDateTime": "2025-06-20",
        "filerName": "テスト",
    }


class _DownloadService:
    def __init__(self, path: Path, docs: list[dict[str, Any]]):
        self._path = path
        self._docs = docs
        self.downloaded: list[str] = []

    async def search_documents(self, target_date: date) -> list[dict[str, Any]]:
        return [d for d in self._docs if d["submitDateTime"] == target_date.isoformat()]

    async def download_and_extract(self, doc_id: str) -> Path:
        self.downloaded.append(doc_id)
        return self._path

    def cleanup(self, path: Path) -> None:
        return None


class _Converter:
    def to_pydantic(self, data: Any) -> Any:
        return data

    def from_pydantic(self, model: Any) -> Any:
        return model


class _DummySession:
    """begin()/begin_nested() を持つ最小セッション."""

    class _Ctx:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *args: Any) -> None:
            return None

    def begin(self) -> "_DummySession._Ctx":
        return self._Ctx()

    def begin_nested(self) -> "_DummySession._Ctx":
        return self._Ctx()


def _make_service(tmp_path: Path, docs: list[dict[str, Any]], *, max_workers: int, saver: Any):
    p = tmp_path / "s.xbrl"
    p.write_bytes(b"<root><d>1</d></root>")

    def parser(root: Any, *args: Any) -> dict[str, Any]:
        return {"a": 1}

    download = _DownloadService(p, docs)
    svc = EdinetAggregateUpdateService(
        download_service=download,  # type: ignore[arg-type]
        parser_saver_pairs=[(parser, _Converter(), saver)],
        max_workers=max_workers,
    )
    return svc, download


@pytest.mark.asyncio
async def test_sequential_atomic_saver_failure_aborts(tmp_path: Path):
    """既定構成（逐次×原子）でセーバ恒常失敗時に安全停止すること."""
    docs = [_doc(f"DOC{i}") for i in range(1, 9)]

    async def failing_saver(data: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("saver boom")

    svc, download = _make_service(tmp_path, docs, max_workers=1, saver=failing_saver)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=_DummySession(),  # type: ignore[arg-type]
        transaction_atomic=True,
    )
    assert summary["status"] == "failed"
    assert summary.get("aborted") is True
    assert summary["processed_documents"] == 0
    assert summary["failed_documents"] == 5
    assert summary.get("consecutive_failures") == 5
    # 閾値で止まるため全件は処理されない
    assert len(download.downloaded) == 5


@pytest.mark.asyncio
async def test_sequential_atomic_success(tmp_path: Path):
    """既定構成で成功時は従来どおり completed になること."""
    docs = [_doc(f"DOC{i}") for i in range(1, 4)]

    async def ok_saver(data: dict[str, Any]) -> dict[str, Any]:
        return {"saved": True}

    svc, _dl = _make_service(tmp_path, docs, max_workers=1, saver=ok_saver)
    summary = await svc.process_date_range(
        start_date=date(2025, 6, 20),
        end_date=date(2025, 6, 20),
        session=_DummySession(),  # type: ignore[arg-type]
        transaction_atomic=True,
    )
    assert summary["status"] == "completed"
    assert summary["processed_documents"] == 3
    assert summary["saved_items"] == 3
    assert summary["failed_documents"] == 0
