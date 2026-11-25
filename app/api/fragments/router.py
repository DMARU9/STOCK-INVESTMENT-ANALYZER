"""ウィジェット用 HTML フラグメントのルーター.

``/fragments/<screen>/<part>`` は htmx が差し込む部分 HTML を返す専用経路。
JWT 認証をルーター全体に適用し、成功レスポンスは ``text/html``（``response_model``
は付けない）。エラーは例外ハンドラが ``partials/error.html`` に描画する。

Story 1.2 ではエラー契約の確立が目的のため、成功時はダミー HTML を返す。
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import (
    get_latest_stocks_refresh_service,
    get_portfolio_valuation_service,
)
from app.exceptions.base import AppException
from app.exceptions.handlers import generate_request_id
from app.services.data_synchronization.views.latest_stocks.refresh import (
    LatestStocksRefreshService,
)
from app.services.portfolio import (
    DashboardFreshnessStore,
    PortfolioValuationService,
    get_dashboard_freshness,
)
from app.templates_config import templates
from app.utils.config import get_settings

JST = ZoneInfo("Asia/Tokyo")
JOB_STATES = ("not_started", "running", "success", "failed")
TRIGGER_PATH = "/fragments/dashboard/trigger"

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


def _render(request: Request, name: str, context: dict, status_code: int = 200) -> HTMLResponse:
    """フラグメントテンプレートを ``text/html`` で描画する."""
    return templates.TemplateResponse(
        request, name, context, status_code=status_code, media_type="text/html"
    )


def _request_id(request: Request) -> str:
    """共有エラー契約と同じ request_id をリクエスト内で再利用する."""
    state = getattr(request, "state", None)
    existing = getattr(state, "sia_request_id", None)
    if isinstance(existing, str):
        return existing
    request_id = generate_request_id()
    if state is not None:
        try:
            state.sia_request_id = request_id
        except (AttributeError, TypeError):
            pass
    return request_id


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


@router.get("/dashboard/job-status", response_class=HTMLResponse)
async def dashboard_job_status(
    request: Request,
    state: str = "not_started",
    completed_at: str | None = None,
    current_user=Depends(get_current_active_user),
) -> HTMLResponse:
    """クライアント側ジョブ状態を描画する（サーバ側に永続化しない）.

    状態はクエリ参数で受け取り、既知の4状態以外は ``not_started`` に戻す。
    各ポーリング tick で同じ状態が来ても ``aria-live`` の内容は変えない。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        state (str): ``not_started`` / ``running`` / ``success`` / ``failed``
        completed_at (Optional[str]): JST の ``HH:MM``（success のみ使用）
        current_user: 認証済み利用者（JWT 適用のための依存）

    Returns:
        HTMLResponse: ``text/html`` のステータスバッジ
    """
    if state not in JOB_STATES:
        state = "not_started"
    return _render(
        request,
        "partials/dashboard/job_status.html",
        {
            "state": state,
            "completed_at": completed_at if state == "success" else None,
            "trigger_path": TRIGGER_PATH,
            "request_id": None,
            "error_code": None,
        },
    )


@router.post("/dashboard/trigger", response_class=HTMLResponse)
async def dashboard_trigger(
    request: Request,
    current_user=Depends(get_current_active_user),
    service: LatestStocksRefreshService = Depends(get_latest_stocks_refresh_service),
) -> HTMLResponse:
    """手動データ取得を同期実行し、結果フラグメントを返す.

    v1 の同期先は ``LatestStocksRefreshService.run_refresh()``（DB-only・実質 no-op）
    のみ。実外部 API は呼ばない。成功時は JST の完了時刻をバッジで返し、
    失敗時は共有エラー契約（``partials/error.html``）へ委ねる。ジョブ状態は
    サーバに保存せず、レスポンスのみクライアントへ返す。

    Args:
        request (Request): FastAPIリクエストオブジェクト
        current_user: 認証済み利用者（JWT 適用のための依存）
        service (LatestStocksRefreshService): DB-only refresh サービス

    Returns:
        HTMLResponse: ``text/html`` の成功バッジまたは共有エラーフラグメント
    """
    completed_at = datetime.now(JST).strftime("%H:%M")
    try:
        await service.run_refresh()
    except Exception as exc:
        # 共有エラー契約（partials/error.html）へ委ねる。再試行はトリガと同じ
        # 位置（バッジ）で同じ POST を打つため、method/target を上書きする。
        # code/message/request_id と再試行1つの契約は共有テンプレートが担う。
        return _render(
            request,
            "partials/error.html",
            {
                "code": getattr(exc, "error_code", None) or "DATA_REFRESH_FAILED",
                "message": getattr(exc, "message", None) or f"データ取得に失敗しました: {exc}",
                "request_id": _request_id(request),
                "hx_requested": str(request.headers.get("HX-Request", "")).lower() == "true",
                "retry_url": TRIGGER_PATH,
                "retry_method": "post",
                "retry_target": "#job-status-fragment",
                "refresh_failed": True,
            },
            status_code=503,
        )
    return _render(
        request,
        "partials/dashboard/job_status.html",
        {
            "state": "success",
            "completed_at": completed_at,
            "trigger_path": TRIGGER_PATH,
            "request_id": None,
            "error_code": None,
        },
    )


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
