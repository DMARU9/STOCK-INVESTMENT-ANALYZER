"""PDF から ``pdftotext -bbox`` の XML テキストを取り出すモジュール.

行と列の対応を保つため、JPX の表 PDF 解析には座標付きの bbox 出力を
使います。``pdftotext``（poppler-utils）は外部コマンドとして呼び出し、
タイムアウトを必ず付けます。
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Optional

#: pdftotext 実行のタイムアウト（秒）。109ページの PDF で数十秒かかる。
DEFAULT_TIMEOUT_SECONDS = 180


class PdfTextExtractionError(RuntimeError):
    """pdftotext が使えない・失敗した場合の例外."""


def pdftotext_available() -> bool:
    """``pdftotext`` が実行環境にあるかを返します."""
    return shutil.which("pdftotext") is not None


def extract_bbox_xml(
    pdf_path: str, timeout: int = DEFAULT_TIMEOUT_SECONDS
) -> str:
    """PDF から座標付きテキスト（bbox XHTML）を抽出します.

    Args:
        pdf_path: PDF のファイルパス
        timeout: 実行タイムアウト（秒）

    Returns:
        str: ``pdftotext -bbox`` の XML 出力

    Raises:
        PdfTextExtractionError: pdftotext が無い・タイムアウト・失敗時
    """
    if not pdftotext_available():  # pragma: no cover - 環境依存
        raise PdfTextExtractionError(
            "pdftotext is not installed (poppler-utils required)"
        )
    try:
        proc = subprocess.run(
            ["pdftotext", "-bbox", pdf_path, "-"],
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfTextExtractionError(
            f"pdftotext timed out after {timeout}s for {pdf_path}"
        ) from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise PdfTextExtractionError(
            f"pdftotext failed (rc={proc.returncode}) for {pdf_path}: {stderr}"
        )
    return proc.stdout.decode("utf-8", errors="replace")


def extract_layout_text(
    pdf_path: str, timeout: int = DEFAULT_TIMEOUT_SECONDS
) -> Optional[str]:
    """補助用: ``pdftotext -layout`` のテキストを返します（失敗時は None）."""
    if not pdftotext_available():  # pragma: no cover - 環境依存
        return None
    try:
        proc = subprocess.run(
            ["pdftotext", "-layout", pdf_path, "-"],
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:  # pragma: no cover - 環境依存
        return None
    if proc.returncode != 0:  # pragma: no cover - 環境依存
        return None
    return proc.stdout.decode("utf-8", errors="replace")
