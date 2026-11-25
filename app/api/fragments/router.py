"""ウィジェット用 HTML フラグメントのルーター.

``/fragments/<screen>/<part>`` は htmx が差し込む部分 HTML を返す専用経路。
JWT 認証をルーター全体に適用し、成功レスポンスは ``text/html``（``response_model``
は付けない）。エラーは例外ハンドラが ``partials/error.html`` に描画する。

Story 1.2 ではエラー契約の確立が目的のため、成功時はダミー HTML を返す。
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.api.dependencies.auth import get_current_active_user
from app.exceptions.base import AppException
from app.templates_config import templates
from app.utils.config import get_settings

router = APIRouter(
    prefix="/fragments",
    tags=["fragments"],
    dependencies=[Depends(get_current_active_user)],
)


@router.get("/dashboard/placeholder", response_class=HTMLResponse)
async def dashboard_placeholder(
    request: Request,
    force_error: str | None = None,
) -> HTMLResponse:
    """ダッシュボードのプレースホルダフラグメントを返す.

    ``force_error`` で例外を強制できる（エラー契約テスト用）:
    ``app`` は ``AppException``（500）、``http`` は ``HTTPException``（404）。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        force_error (Optional[str]): ``app`` / ``http`` で例外を強制

    Returns:
        HTMLResponse: ``text/html`` のフラグメント
    """
    # force_error は契約テスト用のフック。本番では無効化して意図しない 500 を防ぐ。
    if force_error and get_settings().is_test:
        if force_error == "app":
            raise AppException(
                message="Flag fragment failure",
                error_code="FRAGMENT_TEST_ERROR",
                status_code=500,
            )
        if force_error == "http":
            raise HTTPException(status_code=404, detail="Fragment not found")

    return templates.TemplateResponse(
        request,
        "partials/placeholder.html",
        {"screen": "dashboard", "part": "placeholder"},
        media_type="text/html",
    )
