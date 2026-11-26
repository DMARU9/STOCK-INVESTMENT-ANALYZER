"""画面シェル上のページルート.

4 画面のスケルトンページを描画する。データ取得・ウィジェットは後続 Story が担当するため、
ここではテンプレートの選択と `active_nav` の受け渡しのみを行う。

ヘッダの鮮度はデータウィジェット実装前のため既定値を渡す（後続 Story が上書きする）。
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.services.portfolio import DashboardFreshnessStore, get_dashboard_freshness
from app.templates_config import is_testing, templates

router = APIRouter(tags=["pages"])

# app/static/js/chart.js::TIMEFRAMES と同じ 8 タイムフレーム。
CHART_TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"]


def _shell_context(active_nav: str, page_title: str, freshness: dict | None = None) -> dict:
    """共通シェルのテンプレート変数を組み立てる."""
    return {
        "active_nav": active_nav,
        # 他画面はダッシュボード由来の鮮度を持たないため、時刻を出さない。
        "freshness": freshness or {"time": None, "failed": False, "has_data": False},
        "page_title": page_title,
        "chart_timeframes": CHART_TIMEFRAMES,
        "symbol": "",
        "testing": is_testing(),
    }


def _render(
    request: Request,
    name: str,
    active_nav: str,
    page_title: str = "",
    freshness: dict | None = None,
    **extra: object,
) -> HTMLResponse:
    """共通シェルテンプレートを描画する."""
    context = _shell_context(active_nav, page_title, freshness)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def _freshness(store: DashboardFreshnessStore) -> dict:
    """鮮度ストアからヘッダ表示用の値を組み立てる."""
    time, failed = store.snapshot()
    return {"time": time, "failed": failed, "has_data": time is not None}


@router.get("/", response_class=HTMLResponse)
async def dashboard_page(
    request: Request,
    freshness_store: DashboardFreshnessStore = Depends(get_dashboard_freshness),
) -> HTMLResponse:
    """ダッシュボードのノーシフト骨格を表示する. 鮮度は実データ由来."""
    return _render(
        request,
        "dashboard.html",
        "dashboard",
        freshness=_freshness(freshness_store),
    )


@router.get("/stocks", response_class=HTMLResponse)
async def stocks_page(request: Request) -> HTMLResponse:
    """銘柄詳細（ナビ用・コードなし）のスケルトンを表示する."""
    return _render(
        request,
        "stock_detail.html",
        "stocks",
        page_title="銘柄詳細",
        # /stocks?q=... は銘柄検索フォームの GET 先。スクリーニング戻り導線ではない。
        return_query="",
    )


@router.get("/stocks/{code}", response_class=HTMLResponse)
async def stock_detail_page(request: Request, code: str) -> HTMLResponse:
    """個別銘柄詳細のスケルトンを表示する.

    ``?q=...`` が付く場合はスクリーニング一覧からの遷移とみなし、
    同じ条件で戻る導線を描画する（Story 3.2）。キーワード検索の ``q`` と
    衝突しないよう、``key=value`` 形式の条件文字列のみを戻り導線とみなす。
    """
    q = request.query_params.get("q", "")
    return_query = q if "=" in q and "&" in q else ""
    return _render(
        request,
        "stock_detail.html",
        "stocks",
        symbol=code,
        return_query=return_query,
    )


@router.get("/screener", response_class=HTMLResponse)
async def screener_page(request: Request) -> HTMLResponse:
    """スクリーニングのスケルトンを表示する."""
    return _render(request, "screening.html", "screening")


@router.get("/backtest", response_class=HTMLResponse)
async def backtest_page(request: Request) -> HTMLResponse:
    """バックテストのスケルトンを表示する."""
    return _render(request, "backtest.html", "backtest")
