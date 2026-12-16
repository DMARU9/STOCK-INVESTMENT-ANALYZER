"""一時ファイル掃除の並列競合に対する回帰テスト.

EDINET 取得の並列化（10並列）以降、再取得実行中に一時ファイル掃除で
`RuntimeError: Set changed size during iteration` が発生した。
発生箇所は `EdinetDownloadService.cleanup` の登録集合の再構築であり、
スレッドプール側の登録（`download_and_extract`）と競合していた。

本テストは、並列に cleanup／登録・解除が走っても例外にならないこと、
および並列時でも他タスク使用中の一時ディレクトリを消さない
既存の抑止（`cleanup_all` 抑止等）を壊さないことを検証する。
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import threading
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from app.services.data_synchronization.market_data.edinet.download_service import (
    EdinetDownloadService,
)

XML_CONTENT = b"<root><d>1</d></root>"


def _zip_bytes(xml: bytes = XML_CONTENT) -> bytes:
    bio = BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("SAMPLE/XBRL/PublicDoc/sample.xbrl", xml)
    return bio.getvalue()


class DummyAPIClient:
    """ZIPバイト列を返すだけのスタブAPIクライアント."""

    def __init__(self, zip_bytes: bytes) -> None:
        """Initialize with zip payload bytes."""
        self._zip = zip_bytes

    async def download_document(self, doc_id: str) -> bytes:
        """Return the stubbed zip bytes."""
        await asyncio.sleep(0)
        return self._zip


def _make_registered_dir(svc: EdinetDownloadService, name: str) -> Path:
    """work_dir 配下に一時ディレクトリを作って登録し、中身ファイルも作る."""
    p = svc.work_dir / name
    p.mkdir(parents=True, exist_ok=True)
    (p / "doc.txt").write_text("x")
    svc._register_temp_dir(p)
    return p


# ---------------------------------------------------------------------------
# cleanup と登録・解除の並列競合
# ---------------------------------------------------------------------------


def test_cleanup_concurrent_with_registration_no_error(tmp_path: Path) -> None:
    """cleanup（登録集合の再構築）と登録・解除の並列実行で例外が出ないこと.

    修正前は `cleanup` が登録集合をイテレートしながら再代入するため、
    別スレッドの登録と競合して `Set changed size during iteration` になった。
    登録集合を大きくして競合窓口（resolve による遅延）を広げる。
    """
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=tmp_path)
    registered = [_make_registered_dir(svc, f"edinet_DOC{i}_aaaa") for i in range(300)]
    target = registered[0]

    errors: list[BaseException] = []
    stop = threading.Event()

    def _register_loop() -> None:
        n = 0
        while not stop.is_set():
            p = _make_registered_dir(svc, f"edinet_NEW{n}_bbbb")
            svc._unregister_temp_dir(p)
            shutil.rmtree(p, ignore_errors=True)
            n += 1

    def _cleanup_loop() -> None:
        for _ in range(20):
            try:
                svc.cleanup(Path(target / "doc.txt"))
            except Exception as exc:  # noqa: BLE001 - テストで収集して検証する
                errors.append(exc)
                return

    registrar = threading.Thread(target=_register_loop, daemon=True)
    registrar.start()
    cleaner = threading.Thread(target=_cleanup_loop, daemon=True)
    cleaner.start()
    cleaner.join(timeout=30)
    stop.set()
    registrar.join(timeout=30)

    assert not cleaner.is_alive()
    assert not registrar.is_alive()
    assert errors == []
    # cleanup 対象は消えていること
    assert not target.exists()


def test_cleanup_all_concurrent_with_registration_no_error(tmp_path: Path) -> None:
    """cleanup_all と登録の並列実行で例外が出ず、スナップショット後に
    登録された分は巻き込んで消さないこと（既存の並列時抑止と両立）."""
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=tmp_path)
    first = [_make_registered_dir(svc, f"edinet_DOC{i}_cccc") for i in range(50)]

    errors: list[BaseException] = []
    stop = threading.Event()
    late_registered: list[Path] = []

    def _register_loop() -> None:
        n = 0
        while not stop.is_set():
            p = _make_registered_dir(svc, f"edinet_LATE{n}_dddd")
            late_registered.append(p)
            n += 1

    def _cleanup_all_loop() -> None:
        for _ in range(10):
            try:
                svc.cleanup_all()
            except Exception as exc:  # noqa: BLE001 - テストで収集して検証する
                errors.append(exc)
                return

    registrar = threading.Thread(target=_register_loop, daemon=True)
    registrar.start()
    cleaner = threading.Thread(target=_cleanup_all_loop, daemon=True)
    cleaner.start()
    cleaner.join(timeout=30)
    stop.set()
    registrar.join(timeout=30)

    assert not cleaner.is_alive()
    assert not registrar.is_alive()
    assert errors == []
    # スナップショット時点の登録分は掃除済み（登録も解除済み）
    for p in first:
        assert not p.exists()
    remaining = set(svc._snapshot_temp_dirs())
    # スナップショット後に登録された分は登録が残り、ディレクトリも消えていない
    still_existing = [p for p in late_registered if p in remaining]
    assert still_existing, "cleanup_all が新規登録分を巻き込んで消していないこと"
    for p in still_existing:
        assert p.exists()


@pytest.mark.asyncio
async def test_download_and_extract_parallel_no_cleanup_error(tmp_path: Path) -> None:
    """download_and_extract の並列実行（登録）中に cleanup が走っても
    例外にならず、全件の一時ディレクトリが掃除されること."""
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=tmp_path)

    async def _one(doc_id: str) -> Path:
        extracted = await svc.download_and_extract(doc_id)
        svc.cleanup(Path(extracted))
        return Path(extracted)

    results = await asyncio.wait_for(
        asyncio.gather(*[_one(f"DOC{i}") for i in range(30)], return_exceptions=True),
        timeout=60,
    )
    for r in results:
        assert not isinstance(r, Exception), f"並列実行で例外が発生: {r!r}"
    # 全件の所有ディレクトリが掃除され、登録も空になっていること
    assert svc._snapshot_temp_dirs() == []
    assert list(tmp_path.rglob("*")) == []


def test_cleanup_does_not_follow_concurrent_registration(tmp_path: Path) -> None:
    """cleanup 中に登録された別ディレクトリを誤って消さないこと.

    cleanup は対象の所有ディレクトリだけを消し、登録集合の再構築で
    並行して登録されたディレクトリを巻き込まない。
    """
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=tmp_path)
    target_dir = _make_registered_dir(svc, "edinet_DOCtarget_eeee")
    other_dir = _make_registered_dir(svc, "edinet_DOCother_ffff")

    svc.cleanup(Path(target_dir / "doc.txt"))

    assert not target_dir.exists()
    assert other_dir.exists()
    assert svc._snapshot_temp_dirs() == [other_dir]


def test_tempfile_cleanup_not_leaking_on_parallel(tmp_path: Path) -> None:
    """並列に登録・cleanup_all を繰り返しても work_dir に残骸が溜まらないこと
    （溜まる問題の回帰防止）。スナップショット後に登録された分は
    次の cleanup_all で掃除される前提で、最終的に空になることを確認する."""
    svc = EdinetDownloadService(api_client=DummyAPIClient(_zip_bytes()), work_dir=tmp_path)

    def _batch(idx: int) -> None:
        for j in range(10):
            _make_registered_dir(svc, f"edinet_B{idx}_{j}_gggg")

    threads = [threading.Thread(target=_batch, args=(i,), daemon=True) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive()

    svc.cleanup_all()
    assert svc._snapshot_temp_dirs() == []
    assert list(tmp_path.rglob("*")) == []
    # tempfile.mkdtemp の既定プレフィックス残骸も無いこと
    leftovers = [p for p in tmp_path.iterdir() if p.name.startswith("edinet_")]
    assert leftovers == []
