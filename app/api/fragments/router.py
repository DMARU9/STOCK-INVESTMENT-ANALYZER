"""ウィジェット用 HTML フラグメントのルーター.

``/fragments/<screen>/<part>`` は htmx が差し込む部分 HTML を返す専用経路。
JWT 認証をルーター全体に適用し、成功レスポンスは ``text/html``（``response_model``
は付けない）。エラーは例外ハンドラが ``partials/error.html`` に描画する。

Story 1.2 ではエラー契約の確立が目的のため、成功時はダミー HTML を返す。
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import get_portfolio_valuation_service
from app.exceptions.base import AppException
from app.services.portfolio import (
    DashboardFreshnessStore,
    PortfolioValuationService,
    get_dashboard_freshness,
)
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


def _render(request: Request, name: str, context: dict) -> HTMLResponse:
    """フラグメントテンプレートを ``text/html`` で描画する."""
    return templates.TemplateResponse(request, name, context, media_type="text/html")


def _unavailable(part: str) -> AppException:
    """データソース未接続のウィジェット失敗を共有エラー契約へ委ねる."""
    return AppException(
        message=f"{part}のデータを取得できませんでした。",
        error_code="DASHBOARD_DATA_UNAVAILABLE",
        status_code=503,
    )


@router.get("/dashboard/valuation", response_class=HTMLResponse)
async def dashboard_valuation(
    request: Request,
    current_user=Depends(get_current_active_user),
    service: PortfolioValuationService = Depends(get_portfolio_valuation_service),
    freshness: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """評価額フラグメントを描画する. 評価額は Service の結果のみを使う."""
    valuation = await service.calculate(current_user.id)
    freshness.mark_success(valuation.computed_at)
    positions = await service.list_positions(current_user.id)
    return _render(
        request,
        "partials/dashboard/valuation.html",
        {
            "valuation": valuation,
            "warning": service.last_warning,
            # 実際の保有件数で空状態を判定する（金額や除外件数から推測しない）
            "empty": len(positions) == 0,
        },
    )


@router.get("/dashboard/holdings", response_class=HTMLResponse)
async def dashboard_holdings(
    request: Request,
    current_user=Depends(get_current_active_user),
    service: PortfolioValuationService = Depends(get_portfolio_valuation_service),
    freshness: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """保有明細フラグメントを描画する. Repository は Service 経由でのみ呼ぶ."""
    positions = await service.list_positions(current_user.id)
    freshness.mark_success(datetime.now(timezone.utc))
    return _render(request, "partials/dashboard/holdings.html", {"positions": positions})


@router.get("/dashboard/indices", response_class=HTMLResponse)
async def dashboard_indices(
    request: Request,
    current_user=Depends(get_current_active_user),
    freshness: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """指数フラグメント. v1 はデータソースを持たないため失敗を返す."""
    freshness.mark_failure()
    raise _unavailable("主要指数")


@router.get("/dashboard/news", response_class=HTMLResponse)
async def dashboard_news(
    request: Request,
    current_user=Depends(get_current_active_user),
    freshness: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """ニュースフラグメント. v1 はデータソースを持たないため失敗を返す."""
    freshness.mark_failure()
    raise _unavailable("最新ニュース")
