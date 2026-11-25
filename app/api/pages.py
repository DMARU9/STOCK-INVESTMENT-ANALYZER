"""画面シェル上のページルート.

4 画面のスケルトンページを描画する。データ取得・ウィジェットは後続 Story が担当するため、
ここではテンプレートの選択と `active_nav` の受け渡しのみを行う。

ヘッダの鮮度はデータウィジェット実装前のため既定値を渡す（後続 Story が上書きする）。
"""

from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.templates_config import templates

router = APIRouter(tags=["pages"])


def _render(request: Request, name: str, active_nav: str, page_title: str = "") -> HTMLResponse:
    """共通シェルテンプレートを描画する."""
    return templates.TemplateResponse(
        request,
        name,
        {
            "active_nav": active_nav,
            "freshness": datetime.now().strftime("%H:%M"),
            "page_title": page_title,
        },
    )


@router.get("/", response_class=HTMLResponse)
async def dashboard_page(request: Request) -> HTMLResponse:
    """ダッシュボードのスケルトンを表示する."""
    return _render(request, "dashboard.html", "dashboard")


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
