---
title: 'Story 1.1 画面シェルとデザイントークンの確立'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '82fb23d932368a8c18493189e04b8db69b8de94a'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
  - '{project-root}/_bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/DESIGN.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** 現在は `admin/batch_trigger.html` が唯一のテンプレートで、共通レイアウトもデザイントークンも存在しない。4画面を同じ構造・視覚で実装するための土台がなく、旧管理画面と旧最新株価更新ルートが残っている。

**Approach:** Jinja2 の base テンプレートと CSS トークンで左固定ナビ・画面内ヘッダ・フォーカス規約を確立し、バージョン固定＋SRI の CDN アセットを読み込む。旧管理画面テンプレート／JS／ルートと旧更新ルートを削除し、4画面のスケルトンページを同じシェル上で描画できるようにする。

## Boundaries & Constraints

**Always:** テンプレートは `app/templates_config.py` の `Jinja2Templates(directory="app/templates")` を使用する。CSS は `app/static/css/app.css` にデザイントークン（色・等幅数値・角丸・4px スペーシング、sidebar 216px／header 56px／row 32px）として定義する。ナビは4項目を常時表示し、現在地は細線＋太字＋`aria-current` で示す。フォーカスリングはライト面 `#163A57`、ナビ面 `#B9D6F2`、塗りボタン上 `#FFFFFF`（2px 白オフセット）。数値は等幅右寄せ固定小数、欠損は `—`。CDN は Bootstrap 5.3.9 CSS／htmx 2.0.11／Alpine.js 3.17.5 を固定バージョン＋SRI で読み込む。既存 JWT・既存 JSON API のレスポンス shape は変更せず、既存 `GET /api/v1/views/latest-stocks/{symbol}` は維持する（AD-3 の旧 `/views/*` 全面削除は JSON 契約を壊すため適用外）。削除対象は旧管理画面テンプレート／JS／ルートと、`POST /api/v1/views/refresh-latest-stocks` のみである。

**Never:** SPA・新規ビルドパイプライン・ダークモード／テーマ切替・ゲーミフィケーションは導入しない。データウィジェットの実装、残す JSON API の削除・型変更、DB スキーマ変更は行わない。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| シェル描画 | 4画面のいずれかのスケルトンページを GET | 216px ナビ（4項目）＋56px ヘッダ（見出しと `15:42 現在` 形式の鮮度）が表示される | N/A |
| 現在地表示 | 各ページを開く | 該当ナビ項目に細線・太字・`aria-current="page"` が付き、色だけに依存しない | N/A |
| 旧ルート | 削除した旧 URL を GET／POST | 404 を返す（500 やテンプレートエラーにしない） | ルート登録自体を削除 |
| 欠損値 | 数値セルに欠損データを渡す | `0` や空欄ではなく `—` が等幅右寄せで表示される | N/A |

</frozen-after-approval>

## Open Questions

（なし）

## Code Map

- `app/templates_config.py:9` — `Jinja2Templates` を管理。変更不要、再利用する。
- `app/templates/admin/batch_trigger.html` — 旧管理画面（単独 HTML、extends／blocks なし）。削除対象。
- `app/static/js/batch_trigger.js`, `app/static/css/admin.css` — 旧 Bootstrap era のアセット（`--primary-color: #007bff` 等）。新旧混在を避け削除対象。
- `app/main.py:124,162-170` — `/static` マウント済み。管理ルータの include ブロックを削除し、新規ページルータを include する。既存例外ハンドラ・lifespan は変更しない。
- `app/api/admin/batch.py` — `GET /admin/batch` を定義。テンプレート削除後に 500 になるためディレクトリごと削除。
- `app/api/v1/latest_stocks.py:19-42` — `POST /refresh-latest-stocks` を定義。削除。`GET /latest-stocks/{symbol}`（45-81）は残す。
- `app/api/v1/__init__.py:26` — latest_stocks ルータは `/views` prefix のまま維持（既存契約）。
- `tests/conftest.py:91-146` — `client` fixture（TestClient、unit では DB モック）。そのまま利用。
- `tests/unit/api/admin/test_batch.py` — 旧ルートの登録を検証。削除対象。
- `tests/unit/api/v1/test_latest_stocks.py` — refresh の unit test を含む。POST 側のみ削除し GET 側は残す。
- `tests/e2e/test_refresh_and_get_latest_stock_e2e.py` — refresh と GET が混在。POST 側のみ整理する。
- ダッシュボードモック `mockups/dashboard.html:17-29,38-48,43-46` — トークン、flex シェル、`aria-current` 付きナビの参考价值。実装は DESIGN.md トークンを正とする。
- SRI（2026-11-25 に配信バイトを取得して算出した sha384。`base.html` の `integrity` にそのまま設定し、`crossorigin="anonymous"` を併記する）:
  - Bootstrap CSS 5.3.9: `https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/css/bootstrap.min.css` → `sha384-yEPZ7jP9S0QKiUQ0m3jjsO4ProIW7wvR9gXkI7JOGa2XVsw53Yke2bsdkBbjmmiX`
  - htmx 2.0.11: `https://unpkg.com/htmx.org@2.0.11/dist/htmx.min.js` → `sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg`
  - Alpine.js 3.17.5: `https://cdn.jsdelivr.net/npm/alpinejs@3.17.5/dist/cdn.min.js` → `sha384-FYLKjwG3aohNhNZoVG8sY/5ntunm+MqylL90Q+rT3OM7AwV9/BKFjk/RjoIpIgsI`

## Tasks & Acceptance

**Execution:**
- [ ] `app/templates/base.html` -- 新規作成 -- 4画面共通の `<html>`、ナビ、ヘッダ、CDN アセット（Bootstrap CSS → app.css、htmx → Alpine → app.js）、blocks `title` / `content` を定義。ナビ項目は `/`、`/stocks`、`/screener`、`/backtest` へのリンクを持ち、表示名は「ダッシュボード」「銘柄詳細」「スクリーニング」「バックテスト」とする（`/stocks/{code}` はコードを伴うためナビリンクには使わない）。現在地は `active_nav` 変数で判定。
- [ ] `app/static/css/app.css` -- 新規作成 -- DESIGN.md frontmatter のトークンを `:root` CSS 変数化し、`.sidebar`（216px固定）、`.screen-header`（56px）、`.nav-active-indicator`、`.metric` / `.num`（等幅右寄せ tabular-nums）、focus ring（通常／ナビ／塗りボタン）を定義。360px ではナビを上部横並びへ折りたたむ。
- [ ] `app/static/js/app.js` -- 新規作成（空の初期化ファイル） -- htmx 2.0.11 / Alpine.js 3.17.5 のロード順と将来の画面ローカル JS の置き場所を確保する。振る舞いは実装しない。
- [ ] `app/templates/dashboard.html`, `app/templates/stock_detail.html`, `app/templates/screening.html`, `app/templates/backtest.html` -- 新規作成 -- base を extends し、見出しと鮮度プレースホルダ、`content` block の空スケルトンのみを置く。データ取得・ウィジェットは後続 Story に委ねる。
- [ ] `app/api/pages.py` -- 新規作成 -- `APIRouter` で `GET /`、`/stocks`（コードなしのナビ用）、`/stocks/{code}`、`/screener`、`/backtest` を定義し、stock_detail.html を含む上記テンプレートを `TemplateResponse` で描画（引数 `request` と `active_nav`）。ページルートには JSON `response_model` を付けない。
- [ ] `app/main.py` -- 編集 -- 管理ルータの include ブロックを削除し、`app.api.pages` のルータを登録する。`/static` と `/health` は維持。
- [ ] 旧アセットとルート -- 削除 -- `app/templates/admin/batch_trigger.html`、`app/static/js/batch_trigger.js`、`app/static/css/admin.css`、`app/api/admin/` 一式、`app/api/v1/latest_stocks.py` の `POST /refresh-latest-stocks`。`app/api/v1/views/latest-stocks/{symbol}`（GET）は維持。
- [ ] `tests/unit/api/pages/test_shell.py` -- 新規作成 -- `client` fixture で4ページの 200 とナビ4項目、`aria-current`、トークン／focus 用 CSS の存在、旧ルート2本の 404 を検証。
- [ ] `tests/unit/api/admin/test_batch.py` -- 削除 -- 旧ルートが消えたため。
- [ ] `tests/unit/api/v1/test_latest_stocks.py` -- 書き換え -- 現在の2テストは POST refresh のみで GET テストは存在しない。POST を削除した上で、`GET /api/v1/views/latest-stocks/{symbol}` のルート登録と `LatestStockResponse` の response_model を検証する contract test を新規に追加し、空ファイル（pytest exit 5）にならないようにする。
- [ ] `tests/e2e/test_refresh_and_get_latest_stock_e2e.py` -- 編集 -- `test_refresh_latest_stocks_triggers_api`（52-92 行目）を削除。`test_refresh_latest_stocks_saves_to_view`（95-138 行目）はビュー投入を POST に依存しているため、GET ケースを残すなら stock_price fetch 後のビュー投入を /api/v1/* の残存 API で行う代替手順を追加する。代替が無い場合は GET ケースごと削除し、残存ファイルが空にならないようファイルも削除する（後続 Story で再追加）。

**Acceptance Criteria:**
- Given リポジトリルートから `poetry run uvicorn app.main:app` で起動している、when `/` を GET すると、then 216px の左ナビに4項目と56px ヘッダが表示され、現在地が細線＋太字＋`aria-current="page"` で示される。
- Given いずれかのページを表示している、when フォーカス可能な要素にキーボードフォーカスを当てると、then ライト面は `#163A57`、ナビ面は `#B9D6F2`、塗りボタン上は `#FFFFFF` の内側リング＋2px 白オフセットが適用される。
- Given `app/static/css/app.css` を読む、when トークンを確認すると、then 色・等幅数値・角丸・4px スペーシングと 216/56/32px が CSS 変数として存在し、数値クラスが右寄せ固定小数で欠損を `—` と表示する。
- Given 旧アセットを削除済み、when `GET /admin/batch` と `POST /api/v1/views/refresh-latest-stocks` を呼ぶと、then どちらも 404 を返す。
- Given 既存の `GET /api/v1/views/latest-stocks/{symbol}` がある、when `tests/unit/api/v1/test_latest_stocks.py` を実行すると、then ルート登録と `LatestStockResponse` の response_model を検証する contract test が pass する（空ファイルで exit 5 にならない）。

## Implementation Notes

- 4画面のスケルトンページと thin なページルートを Story 1.1 で用意する判断: ナビの4リンクがすべて 200 を返し、後続 Story が同じテンプレートにフラグメントを差し込めるようにするため。実データ・ウィジェットは実装しない。
- 旧 `admin.css` も削除する判断: `batch_trigger.html` と無関係な参照が残らず、Bootstrap 由来の `--primary-color` 等が新しいデザイントークンと競合しないようにするため（AC の列挙にないが孤立ファイルになる）。
- `GET /api/v1/views/latest-stocks/{symbol}` を残す判断: 既存 JSON 契約が非破壊要件のため。旧 `/views/*` の全面削除は契約変更を伴うため v1 では行わない。epic-1-context.md の「旧 `/views/*` を 404」は、POST refresh と旧管理画面に限定して解釈する。
- `LatestStocksRefreshService` / `get_latest_stocks_refresh_service()` / `tests/unit/services/.../test_refresh.py` は今回削除しない判断: 手動データ取得の backend（Story 1.5）で再利用するため。POST ルートと関連 unit test のみを削除し、Service 層は残す。
- CDN アセットの SRI は上記の算出値を使用。vendoring 切り替え（E2E 用 `app/static/vendor/`）は後続 Story で扱う。

## Verification

**Commands:**
- `poetry run pytest -o addopts="" tests/unit/api/pages/test_shell.py tests/unit/api/v1/test_latest_stocks.py` -- expected: すべて pass、旧 refresh テストが残っていない。
- `poetry run pytest -o addopts="" tests/unit/api/` -- expected: 既存 API unit が pass（契約非破壊）。
- `poetry run python -c "from app.main import app; print(sorted(r.path for r in app.routes if 'batch' in r.path or 'refresh-latest' in r.path or r.path in ('/','/screener','/backtest')))"` -- expected: 旧パスが出力になく、新規ページパスのみ並ぶ。

**Manual checks:**
- ブラウザで `/` を開き、ナビ4項目・ヘッダ・フォーカスリングが表示され、4リンクすべてが 404 にならないことを確認する。

## Review Triage Log

| Finding | Verdict | Evidence / route |
|---|---|---|
| Focus ring overridden by Bootstrap `.nav-link:focus-visible` / `.btn:focus-visible` (blind, edge, verification) | high | Bootstrap 5.3.9 ships `.nav-link:focus-visible{outline:0;box-shadow:...}` at specificity 0-2-0; app.css's shorthand lives in `:where(...)` (0-1-0) and `.sidebar :where(...)` only sets `outline-color` — the specified ring/offset is not rendered. → patch |
| Freshness `datetime.now()` placeholder indistinguishable from real last-success time (blind ×2) | medium | `pages.py:26` passes render time. Story 1.1 has no data source; replacing it needs a later story's timing contract → defer |
| No skip-to-content link in base.html (blind) | medium | WCAG 2.4.1 applies to the keyboard-first shell; adding one is a small template change but no spec line requires/covers it → defer |
| Numeric test authored as inline Jinja, no shared `num`/`metric` helper (blind) | low | Verified `test_shell.py:137-151` uses inline template. Later stories can build helpers when widgets exist; no present defect → low kept as informational, defer |
| `data-missing` renders capitalized `True` but CSS matches lowercase `true` (edge, verification) | medium | `test_shell.py:143` asserts `"True"`; `app.css:220` matches `[data-missing="true"]`. Muted missing styling never applies to the tested pattern → patch |
| SRI test checks prefix only, not exact pinned hashes (verification) | medium | `test_shell.py:67-89` asserts `.startswith("sha384-")`; a wrong hash would ship while tests pass → patch |
| E2E GET silently ignores non-200, weak `>1` symbols assertion (blind) | medium | `test_refresh...py:82-91` skips non-200; five samples seeded, assertion only >1 → defer (existing E2E pattern; no live data run in unit CI) |
| E2E filename/artifact still says `test_refresh_and_get_latest_stock_e2e` (blind) | low | Cosmetic/historical name; no consumer benefit demonstrated → reject (low cosmetic, fix not a direct correction) |
| Old static files / template absence not asserted (blind) | low | Git deletion is authoritative; reintroducing would require a new commit → reject (low, unlikely in everyday use) |
| Direct endpoint test with `object()` bypasses Pydantic response_model (blind) | low | Route registration test asserts `response_model is LatestStockResponse`; a TestClient call needs real DB/service wiring not in scope → low kept as informational, defer |
| Dropped `ServiceError → 500` unit assertion (blind) | low | Generic branch at `latest_stocks.py:52-55` still covered by E2E; adding a unit path is straightforward → patch |
| `/stocks/{code}` accepts arbitrary code with identical output (blind) | medium | `pages.py:44-47` ignores `code`; spec only asks skeleton pages, no data-driven title yet → defer |
| No migration note for removed routes; `docs/tasks/milestones.md` stale (blind) | low | Docs beyond spec scope; consumer harm not shown → reject (low) |
| CDN-only assets, no vendored E2E fallback (blind) | medium | Architecture says vendor for E2E; no E2E browser test loads CDN in this story, story 5.4 handles E2E setup → defer |
| `tests/unit/api/pages/` lacks `__init__.py` (blind) | low | Ran targeted tests under default addopts and xdist; no collision observed → reject (low, no present harm) |
| Numeric contract CSS token declarations vs computed style / responsive untested (blind) | low | `app.css:91-92,140-141` does use `var(--sidebar-width)` / `var(--header-height)`; substring-only assertions are acceptable for a unit layer with no browser engine → reject |
| No shared component tokens/classes for later stories (blind) | medium | DESIGN.md has more tokens than story AC requires; later story 1.2+ can introduce them when usage exists → defer |
| app.js loaded synchronously while Alpine deferred (blind) | low | Empty placeholder file; load order matters only when future code registers components → defer |
| Orphaned `get_latest_stocks_refresh_service` / refresh service after POST deletion (edge) | low | Spec implementation notes explicitly retain them for Story 1.5 → false (deliberate, documented) |

All remaining non-rejected, non-deferred findings group into two patch entries: (1) focus-ring cascade correctness, (2) test contract gaps (data-missing casing, SRI exact hashes, ServiceError→500). No intent_gap or bad_spec root cause: the spec's code-map and ACs were sufficient; gaps are in the diff's implementation details. The spec was amended once before review to add explicit nav labels, and that change survives (KEEP: four nav labels must be ダッシュボード / 銘柄詳細 / スクリーニング / バックテスト, with `aria-current` and `active_nav`).
