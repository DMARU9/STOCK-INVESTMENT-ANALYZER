# ブラウザ契約検証 (retro action 10)

`tests/browser/` は、実ブラウザ／実ネットワークでしか確かめられない契約を扱う。
`tests/e2e/` の autouse DB フィクスチャの影響を受けないよう、独立ディレクトリに置く。
Node スタブによる実行時テストは `tests/unit/api/pages/` と `tests/unit/api/fragments/` に置き、
CI の軽量 unit 実行に含める。

| 検証 | 方法 | 実行 |
|---|---|---|
| SRI 実バイト再計算 | 固定 CDN URL をフェッチし sha384 を再計算 | `RUN_SRI_CHECK=1 poetry run pytest tests/browser/test_sri_cdn.py -o addopts=''` |
| htmx swap × DOM reorder 競合 | `dashboard.js` の `applyDomOrder()`、`htmx:afterSwap` ハンドラを Node DOM スタブで発火（unit probe） | `poetry run pytest -o addopts='' tests/unit/api/pages/` |
| 360px / `prefers-reduced-motion` | `app/static/css/app.css` の `@media` 定義を静的チェック（unit test） | `poetry run pytest -o addopts='' tests/unit/api/pages/test_shell.py` |
| タブ間 storage 同期 | `window.addEventListener('storage')` ハンドラを Node で発火（unit probe） | `poetry run pytest -o addopts='' tests/unit/api/pages/test_widget_customization_js.py` |

SRI チェックはネットワークを使用するため既定ではスキップする。
CDN のバージョンまたはバイトが変わった場合のみ明示的に実行し、
`app/templates/base.html` の `integrity` と `tests/unit/api/pages/test_shell.py` の `EXPECTED_SRI`
を同時に更新する。ブラウザランナー（Playwright 等）はリポジトリの依存に追加しない。
環境に存在する場合のみ手動で利用する。
