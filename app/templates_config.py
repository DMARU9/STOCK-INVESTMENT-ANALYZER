"""テンプレートエンジンの設定モジュール.

循環インポートを避けるため、Jinja2Templatesのインスタンスを
このモジュールで管理します。
"""

import os

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="app/templates")


def is_testing() -> bool:
    """E2E 用のローカル vendor 切替が有効かを返す.

    `ENV=test` は unit 実行でも成立するため、vendor 切替は専用フラグ
    (`CHART_ASSET_SOURCE=local`) で明示的に有効化する。通常は CDN + SRI。
    """
    return os.getenv("CHART_ASSET_SOURCE", "cdn").lower() == "local"


# テンプレート側は ``{# if testing #}`` で分岐する（spec 2.3）。
# 既定値は False（CDN + SRI）。コンテキスト経由で E2E が上書きする。
templates.env.globals["testing"] = False
