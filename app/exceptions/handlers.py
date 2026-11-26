"""例外処理モジュール - FastAPI例外ハンドラ.

FastAPIアプリケーション全体の例外処理を統一するハンドラを提供します。
仕様書: docs/architecture/layers/common_modules.md 3.4章
"""

import logging
import math
import traceback
from datetime import datetime, timezone
from typing import Any

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException

from app.exceptions.base import AppException
from app.templates_config import templates

logger = logging.getLogger(__name__)

FRAGMENTS_PREFIX = "/fragments"
API_V1_PREFIX = "/api/v1"


def generate_request_id() -> str:
    """タイムスタンプベースのリクエストIDを生成する.

    Returns:
        str: 生成されたリクエストID（例: "req-YYYYmmddHHMMSSffffff"）
    """
    return f"req-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"


def create_error_response(
    error_code: str,
    message: str,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """統一されたエラーレスポンス形式を生成する.

    Args:
        error_code (str): エラーコード
        message (str): エラーメッセージ
        details (Optional[dict[str, Any]]): エラー詳細情報（オプション）
        request_id (Optional[str]): リクエストID（オプション）

    Returns:
        dict[str, Any]: エラーレスポンス形式の辞書
    """
    return {
        "error": {
            "code": error_code,
            "message": message,
            "details": details or {},
        },
        "meta": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": request_id or generate_request_id(),
        },
    }


def _get_request_path(request: Request) -> str:
    """リクエストパスを安全に取得する（モックリクエストにも対応）.

    Args:
        request (Request): FastAPIリクエストオブジェクト

    Returns:
        str: リクエストパス。取得できない場合は空文字列。
    """
    url = getattr(request, "url", None)
    return getattr(url, "path", "") or ""


def _is_fragment_request(request: Request) -> bool:
    """エラーを HTML フラグメントとして描画すべきリクエストか判定する.

    パスが ``/fragments/*`` の場合のみ True を返す。``/api/v1/*`` は
    ``HX-Request`` ヘッダの有無にかかわらず常に JSON 経路として扱う。

    Args:
        request (Request): FastAPIリクエストオブジェクト

    Returns:
        bool: フラグメント経路なら True
    """
    path = _get_request_path(request)
    if path.startswith(API_V1_PREFIX + "/") or path == API_V1_PREFIX:
        return False
    return path.startswith(FRAGMENTS_PREFIX + "/") or path == FRAGMENTS_PREFIX


def _get_or_create_request_id(request: Request) -> str:
    """同一リクエスト内で共有する request_id を取得（または生成）する.

    ハンドラ間・JSON/HTML 分岐間で id を揃えるため ``request.state`` に保存する。
    モックリクエストや state の型が不正な場合も安全に動作する。

    Args:
        request (Request): FastAPIリクエストオブジェクト

    Returns:
        str: 共有された、または新規生成されたリクエストID
    """
    state = getattr(request, "state", None)
    shared = getattr(state, "sia_request_id", None)
    if isinstance(shared, str):
        return shared
    request_id = generate_request_id()
    if state is not None:
        try:
            state.sia_request_id = request_id
        except (AttributeError, TypeError):
            pass
    return request_id


def _render_fragment_error(
    request: Request,
    status_code: int,
    error_code: str,
    message: str,
    request_id: str,
    headers: dict[str, str] | None = None,
    retry_target: str | None = None,
    refresh_failed: bool = False,
    retry_url: str | None = None,
) -> HTMLResponse:
    """`partials/error.html` を描画して HTML エラーレスポンスを返す.

    JSON envelope と同じ code/message/request_id をテンプレートへ渡す。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        status_code (int): 元の例外が持つ HTTP ステータスコード
        error_code (str): エラーコード
        message (str): エラーメッセージ
        request_id (str): 共有リクエストID
        headers (Optional[dict[str, str]]): 元の例外から引き継ぐヘッダ

    Returns:
        HTMLResponse: エラーフラグメントのレスポンス
    """
    envelope = create_error_response(error_code, message, request_id=request_id)
    hx_requested = str(getattr(request, "headers", {}).get("HX-Request", "")).lower() == "true"
    return templates.TemplateResponse(
        request,
        "partials/error.html",
        {
            "code": envelope["error"]["code"],
            "message": envelope["error"]["message"],
            "request_id": envelope["meta"]["request_id"],
            "hx_requested": hx_requested,
            "retry_url": retry_url or _get_request_path(request),
            # 元リクエストのメソッドを再試行へ引き継ぐ（POST 由来の 5xx を GET に変えない）。
            "retry_method": getattr(request, "method", "get").lower(),
            "retry_target": retry_target,
            "refresh_failed": refresh_failed,
        },
        status_code=status_code,
        headers=headers,
    )


async def app_exception_handler(request: Request, exc: Exception) -> Response:
    """`AppException`（カスタム例外）を処理して統一レスポンスを返すハンドラ.

    ``/fragments/*`` 経路のみ HTML エラーフラグメントを返し、
    ``/api/v1/*`` と通常ページは既存の JSON envelope を維持する。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        exc (Exception): `AppException` または派生例外のインスタンス

    Returns:
        Response: 統一フォーマットのエラーレスポンス
    """
    request_id = _get_or_create_request_id(request)

    # 型チェック
    if not isinstance(exc, AppException):
        # 本ハンドラはAppException専用。異なる型の場合は一般ハンドラ相当で応答
        error_code = "INTERNAL_SERVER_ERROR"
        message = str(exc) or "Unexpected exception"
        if _is_fragment_request(request):
            return _render_fragment_error(
                request,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                error_code,
                message,
                request_id,
            )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=create_error_response(
                error_code=error_code,
                message=message,
                request_id=request_id,
            ),
        )

    # ログ出力
    logger.error(
        "[%s] AppException occurred: %s - %s",
        request_id,
        exc.error_code,
        exc.message,
        extra={
            "error_code": exc.error_code,
            "status_code": exc.status_code,
            "details": exc.details,
            "path": request.url.path,
            "method": request.method,
        },
    )

    # 元の例外がある場合はログに記録
    if exc.original_error:
        logger.error(
            "[%s] Original exception: %s",
            request_id,
            type(exc.original_error).__name__,
            exc_info=exc.original_error,
        )

    if _is_fragment_request(request):
        return _render_fragment_error(
            request,
            exc.status_code,
            exc.error_code,
            exc.message,
            request_id,
        )

    return JSONResponse(
        status_code=exc.status_code,
        content=create_error_response(
            error_code=exc.error_code,
            message=exc.message,
            details=exc.details,
            request_id=request_id,
        ),
    )


async def http_exception_handler(request: Request, exc: Exception) -> Response:
    """`HTTPException` を処理して統一レスポンスを返すハンドラ.

    ``/fragments/*`` 経路のみ HTML エラーフラグメントを返し、
    ``/api/v1/*`` と通常ページは既存の JSON envelope を維持する。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        exc (Exception): `HTTPException` のインスタンス

    Returns:
        Response: 統一フォーマットのエラーレスポンス
    """
    request_id = _get_or_create_request_id(request)

    # 型チェック
    if not isinstance(exc, HTTPException):
        error_code = "INTERNAL_SERVER_ERROR"
        message = str(exc) or "Unexpected exception"
        if _is_fragment_request(request):
            return _render_fragment_error(
                request,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                error_code,
                message,
                request_id,
            )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=create_error_response(
                error_code=error_code,
                message=message,
                request_id=request_id,
            ),
        )

    # ログ出力
    logger.warning(
        "[%s] HTTPException occurred: %s - %s",
        request_id,
        exc.status_code,
        exc.detail,
        extra={
            "status_code": exc.status_code,
            "detail": exc.detail,
            "path": request.url.path,
            "method": request.method,
        },
    )

    # exc.detailが既に辞書形式の場合はそれを使用、そうでなければ文字列として扱う
    details: dict[str, Any]
    if isinstance(exc.detail, dict):
        # ネストされた `error` オブジェクト形式をサポート
        if isinstance(exc.detail.get("error"), dict):
            error_obj = exc.detail.get("error", {})
            error_code = error_obj.get("code", "HTTP_ERROR")
            message = error_obj.get("message", str(error_obj))
            details = error_obj.get("details", {})  # type: ignore[assignment]
        else:
            # 旧来のフラット形式をサポート
            error_code = exc.detail.get("error", "HTTP_ERROR")
            message = exc.detail.get("message", str(exc.detail))
            details = exc.detail.get("details", {})  # type: ignore[assignment]
    else:
        error_code = "HTTP_ERROR"
        message = str(exc.detail)
        details = {}

    if _is_fragment_request(request):
        # HTML ボディの Content-Type / Content-Length を上書きされないよう除外する。
        headers = {
            k: v
            for k, v in (exc.headers or {}).items()
            if k.lower() not in {"content-type", "content-length"}
        }
        return _render_fragment_error(
            request,
            exc.status_code,
            error_code,
            message,
            request_id,
            headers=headers,
        )

    return JSONResponse(
        status_code=exc.status_code,
        content=create_error_response(
            error_code=error_code,
            message=message,
            details=details,
            request_id=request_id,
        ),
    )


async def validation_exception_handler(request: Request, exc: Exception) -> Response:
    """`RequestValidationError` を整形して返すハンドラ.

    ``/fragments/*`` 経路のみ HTML エラーフラグメントを返し、
    ``/api/v1/*`` と通常ページは既存の JSON envelope を維持する。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        exc (Exception): `RequestValidationError` のインスタンス

    Returns:
        Response: 統一フォーマットのエラーレスポンス（バリデーション詳細含む）
    """
    request_id = _get_or_create_request_id(request)

    # 型チェック
    if not isinstance(exc, RequestValidationError):
        error_code = "BAD_REQUEST"
        message = str(exc) or "Bad request"
        if _is_fragment_request(request):
            return _render_fragment_error(
                request,
                status.HTTP_400_BAD_REQUEST,
                error_code,
                message,
                request_id,
            )
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=create_error_response(
                error_code=error_code,
                message=message,
                request_id=request_id,
            ),
        )

    # バリデーションエラーの詳細を整形
    validation_errors = []
    for error in exc.errors():
        field = ".".join(str(loc) for loc in error["loc"])
        input_value = error.get("input")
        # NaN / Infinity は JSON 非準拠のため文字列化してから envelope に載せる。
        if isinstance(input_value, float) and not math.isfinite(input_value):
            input_value = str(input_value)
        validation_errors.append(
            {
                "field": field,
                "message": error["msg"],
                "type": error["type"],
                "input": input_value,
            }
        )

    # ログ出力
    logger.warning(
        "[%s] Validation error occurred",
        request_id,
        extra={
            "validation_errors": validation_errors,
            "path": request.url.path,
            "method": request.method,
        },
    )

    if _is_fragment_request(request):
        return _render_fragment_error(
            request,
            status.HTTP_400_BAD_REQUEST,
            "VALIDATION_ERROR",
            "Request validation failed",
            request_id,
        )

    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content=create_error_response(
            error_code="VALIDATION_ERROR",
            message="Request validation failed",
            details={"validation_errors": validation_errors},
            request_id=request_id,
        ),
    )


async def general_exception_handler(request: Request, exc: Exception) -> Response:
    """予期しない例外をキャッチして統一レスポンスを返す汎用ハンドラ.

    ``/fragments/*`` 経路のみ HTML エラーフラグメントを返し、
    ``/api/v1/*`` と通常ページは既存の JSON envelope を維持する。
    本番環境ではスタックトレースや例外メッセージを露出しない。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        exc (Exception): 発生した例外オブジェクト

    Returns:
        Response: 統一フォーマットのエラーレスポンス
    """
    request_id = _get_or_create_request_id(request)

    # 詳細なエラーログを出力
    logger.critical(
        "[%s] Unexpected exception occurred: %s - %s",
        request_id,
        type(exc).__name__,
        str(exc),
        extra={
            "exception_type": type(exc).__name__,
            "exception_message": str(exc),
            "path": request.url.path,
            "method": request.method,
            "traceback": traceback.format_exc(),
        },
        exc_info=True,
    )

    # 本番環境では詳細なエラー情報を隠す。DEBUGはアプリ状態から参照
    debug_mode = False
    # getattrを用いて安全に属性参照（例外を投げない）
    app_obj = getattr(request, "app", None)
    app_state = getattr(app_obj, "state", None)
    settings = getattr(app_state, "settings", None) if app_state else None
    debug_mode = bool(getattr(settings, "DEBUG", False))

    response_details: dict[str, Any] = {"exception_type": type(exc).__name__}
    if debug_mode:
        response_details["traceback"] = traceback.format_exc()

    error_code = "INTERNAL_SERVER_ERROR"
    message = (
        "An unexpected error occurred" if not debug_mode else str(exc) or "Unexpected exception"
    )

    if _is_fragment_request(request):
        return _render_fragment_error(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code,
            message,
            request_id,
        )

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=create_error_response(
            error_code=error_code,
            message=message,
            details=response_details,
            request_id=request_id,
        ),
    )
