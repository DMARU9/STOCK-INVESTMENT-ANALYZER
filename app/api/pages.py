"""画面シェル上のページルート.

4 画面のスケルトンページを描画する。データ取得・ウィジェットは後続 Story が担当するため、
ここではテンプレートの選択と `active_nav` の受け渡しのみを行う。

ヘッダの鮮度はデータウィジェット実装前のため既定値を渡す（後続 Story が上書きする）。
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.services.portfolio import DashboardFreshnessStore, get_dashboard_freshness
from app.templates_config import templates

router = APIRouter(tags=["pages"])


def _shell_context(active_nav: str, page_title: str, freshness: dict | None = None) -> dict:
    """共通シェルのテンプレート変数を組み立てる."""
    return {
        "active_nav": active_nav,
        "freshness": freshness
        or {"time": datetime.now().strftime("%H:%M"), "failed": False, "has_data": False},
        "page_title": page_title,
    }


def _render(
    request: Request,
    name: str,
    active_nav: str,
    page_title: str = "",
    freshness: dict | None = None,
) -> HTMLResponse:
    """共通シェルテンプレートを描画する."""
    return templates.TemplateResponse(
        request, name, _shell_context(active_nav, page_title, freshness)
    )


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
    return _render(request, "stock_detail.html", "stocks", page_title="銘柄詳細")


@router.get("/stocks/{code}", response_class=HTMLResponse)
async def stock_detail_page(request: Request, code: str) -> HTMLResponse:
    """個別銘柄詳細のスケルトンを表示する."""
    return _render(request, "stock_detail.html", "stocks")


@router.get("/screener", response_class=HTMLResponse)
async def screener_page(request: Request) -> HTMLResponse:
    """スクリーニングのスケルトンを表示する."""
    return _render(request, "screening.html", "screening")


@router.get("/backtest", response_class=HTMLResponse)
async def backtest_page(request: Request) -> HTMLResponse:
    """バックテストのスケルトンを表示する."""
    return _render(request, "backtest.html", "backtest")
