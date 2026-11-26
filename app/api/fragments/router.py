"""ウィジェット用 HTML フラグメントのルーター.

``/fragments/<screen>/<part>`` は htmx が差し込む部分 HTML を返す専用経路。
JWT 認証をルーター全体に適用し、成功レスポンスは ``text/html``（``response_model``
は付けない）。エラーは例外ハンドラが ``partials/error.html`` に描画する。

Story 1.2 ではエラー契約の確立が目的のため、成功時はダミー HTML を返す。
"""

from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.services import (
    get_fundamental_view_service,
    get_latest_stocks_refresh_service,
    get_portfolio_valuation_service,
    get_screening_query_service,
    get_stock_master_service,
)
from app.exceptions.base import AppException
from app.exceptions.handlers import _get_or_create_request_id, _render_fragment_error
from app.schemas.screening import (
    DEFAULT_SORT_DIR,
    DEFAULT_SORT_KEY,
    MAX_PAGE_SIZE,
    ScreeningCondition,
    normalize_sort,
)
from app.services.data_synchronization.market_data.stock_master import StockMasterService
from app.services.data_synchronization.views.latest_stocks.refresh import (
    LatestStocksRefreshService,
)
from app.services.portfolio import (
    DashboardFreshnessStore,
    PortfolioValuationService,
    get_dashboard_freshness,
)
from app.services.query.fundamental_view_service import FundamentalViewService
from app.services.screening.screening_query_service import ScreeningQueryService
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
    return _get_or_create_request_id(request)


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
    try:
        valuation = await service.calculate(current_user.id)
        positions = await service.list_positions(current_user.id)
    except Exception:
        freshness.mark_failure(current_user.id)
        freshness.mark_failure()
        raise
    freshness.mark_success(valuation.computed_at, current_user.id)
    # ヘッダ骨格は認証を持たないため、共有スロットにも反映する。
    freshness.mark_success(valuation.computed_at)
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
    try:
        positions = await service.list_positions(current_user.id)
    except Exception:
        freshness.mark_failure(current_user.id)
        freshness.mark_failure()
        raise
    freshness.mark_success(datetime.now(timezone.utc), current_user.id)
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
    try:
        await service.run_refresh()
    except Exception as exc:
        # 共有エラー契約（partials/error.html）へ委ねる。再試行はトリガと同じ
        # 位置（バッジ）で同じ POST を打つため、target/url を上書きする。
        # code/message/request_id と再試行1つの契約は共有テンプレートが担う。
        return _render_fragment_error(
            request,
            503,
            getattr(exc, "error_code", None) or "DATA_REFRESH_FAILED",
            getattr(exc, "message", None) or f"データ取得に失敗しました: {exc}",
            _request_id(request),
            retry_url=TRIGGER_PATH,
            retry_target="#job-status-fragment",
            refresh_failed=True,
        )
    # 完了時刻は await の後に取得する（開始時刻を完了と誤表示しない）。
    completed_at = datetime.now(JST).strftime("%H:%M")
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
    freshness.mark_unavailable(current_user.id)
    raise _unavailable("主要指数")


@router.get("/dashboard/news", response_class=HTMLResponse)
async def dashboard_news(
    request: Request,
    current_user=Depends(get_current_active_user),
    freshness: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """ニュースフラグメント. v1 はデータソースを持たないため失敗を返す."""
    freshness.mark_unavailable(current_user.id)
    raise _unavailable("最新ニュース")


@router.get("/stock_detail/search", response_class=HTMLResponse)
async def stock_detail_search(
    request: Request,
    q: str = "",
    limit: int = 100,
    offset: int = 0,
    service: StockMasterService = Depends(get_stock_master_service),
) -> HTMLResponse:
    """銘柄検索候補を ``text/html`` で描画する.

    Service が返す DTO のみをテンプレートへ渡す。検索失敗は例外を透過させ、
    共有ハンドラが ``partials/error.html`` を描画する。
    """
    try:
        result = await service.search_symbols(
            q, limit=max(1, min(limit, 100)), offset=max(0, offset)
        )
    except Exception as exc:
        # 共有エラーハンドラへ委ね、partials/error.html を描画させる。
        raise AppException(
            message="銘柄検索に失敗しました。",
            error_code="STOCK_SEARCH_FAILED",
            status_code=503,
            context={"original_error": exc},
        ) from exc
    return _render(
        request,
        "partials/stock_detail/search.html",
        {"result": result, "query": q},
    )


@router.get("/stock_detail/fundamentals", response_class=HTMLResponse)
async def stock_detail_fundamentals(
    request: Request,
    symbols: str = "",
    service: FundamentalViewService = Depends(get_fundamental_view_service),
) -> HTMLResponse:
    """ファンダメンタル比較テーブルを ``text/html`` で描画する.

    `symbols` はカンマ区切り（利用者の比較追加順）。Service が返す DTO だけを
    テンプレートへ渡し、欠損はテンプレート側で em dash として描画する。
    取得失敗は共有エラーハンドラへ委ねる。
    """
    selected = [s.strip() for s in symbols.split(",") if s.strip()][:100]
    try:
        result = await service.get_comparison(selected, limit=100, offset=0)
    except Exception as exc:
        raise AppException(
            message="ファンダメンタルデータの取得に失敗しました。",
            error_code="FUNDAMENTALS_UNAVAILABLE",
            status_code=503,
            context={"original_error": exc},
        ) from exc
    return _render(
        request,
        "partials/stock_detail/fundamentals.html",
        {"result": result, "symbols": selected},
    )


@router.get("/screening/results", response_class=HTMLResponse)
async def screening_results(
    request: Request,
    per_min: Optional[float] = None,
    per_max: Optional[float] = None,
    pbr_min: Optional[float] = None,
    pbr_max: Optional[float] = None,
    roe_min: Optional[float] = None,
    period_from: Optional[str] = None,
    period_to: Optional[str] = None,
    limit: int = MAX_PAGE_SIZE,
    offset: int = 0,
    sort_by: str = DEFAULT_SORT_KEY,
    sort_dir: str = DEFAULT_SORT_DIR,
    service: ScreeningQueryService = Depends(get_screening_query_service),
) -> HTMLResponse:
    """スクリーニング結果テーブルを ``text/html`` で描画する（Story 3.2）.

    条件は DTO を経由して Repository の SQL 式で適用され、結果件数は
    envelope の ``total`` を表示する。sort はホワイトリストで検証し、
    テンプレートへ実の aria-sort / ▲▼ を渡す。失敗は共有ハンドラへ委ね、
    ``partials/error.html`` を描画する。
    """
    active_sort_key, active_sort_dir = normalize_sort(sort_by, sort_dir)
    try:
        condition = ScreeningCondition(
            per_min=per_min,
            per_max=per_max,
            pbr_min=pbr_min,
            pbr_max=pbr_max,
            roe_min=roe_min,
            period_from=period_from,
            period_to=period_to,
        )
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    try:
        result = await service.run(
            condition,
            limit=max(1, min(limit, MAX_PAGE_SIZE)),
            offset=max(0, offset),
            sort_by=active_sort_key,
            sort_dir=active_sort_dir,
        )
    except Exception as exc:
        raise AppException(
            message="スクリーニング結果の取得に失敗しました。",
            error_code="SCREENING_UNAVAILABLE",
            status_code=503,
            context={"original_error": exc},
        ) from exc
    # クエリ引継ぎ用: 条件 + limit/offset + 正規化済み sort。
    forwarded = []
    for field, value in condition.model_dump(exclude_none=True).items():
        forwarded.append((field, str(value)))
    forwarded.extend(
        [
            ("limit", str(result.limit)),
            ("offset", str(result.offset)),
            ("sort_by", active_sort_key),
            ("sort_dir", active_sort_dir),
        ]
    )
    return _render(
        request,
        "partials/screening/results.html",
        {
            "result": result,
            "condition": condition,
            "conditions_display": condition.describe(),
            "cursor": result,
            "sort_key": active_sort_key,
            "sort_dir": active_sort_dir,
            "query_params": request.url.query,
            "screening_query": urlencode(forwarded),
        },
    )
