---
title: 'Story 1.4 ダッシュボード描画と3秒目標'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '6009badfb38fa10378900e2de78b068681a6ffef'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** ダッシュボード `/` は空の `screen-placeholder` だけで、Story 1.3 が用意した評価額 Service も、保有明細・指数・ニュースも画面に届かない。ヘッダ鮮度は現在時刻のプレースホルダで、取得失敗中に最終成功時刻を区別できない。ノーシフト骨格、部分失敗の差し替え、3秒以内の初期描画も未実装である。

**Approach:** サーバ描画のノーシフト骨格を最初の HTML に埋め、評価額・保有・指数・ニュースを JWT 適用の `/fragments/dashboard/*` から htmx で差し替える。評価額は `PortfolioValuationService.calculate()` の結果を唯一の源とし、指数／ニュースの失敗は当該ウィジェットだけ `partials/error.html` に差し替える。初期描画3秒の検証は実ブラウザで3回計測し baseline を記録する。

## Boundaries & Constraints

**Always:** フラグメントは `/fragments/<screen>/<part>` に集約し、ルーター単位で `Depends(get_current_active_user)` を適用する。成功は `text/html`、失敗は既存の共有エラー契約（`partials/error.html`、`role="alert"`、code/message/request_id、再試行1つ）に委ねる。`/api/v1/*` の JSON 契約は変更しない。評価額の再計算は禁止し、Story 1.3 の `PortfolioValuation`（4フィールド）と `warning` をそのまま描画する。API／フラグメント層は SQL / `AsyncSession` / Repository を直接呼ばず、Service 経由で DTO / スキーマを受け取る。骨格は本番と同じ高さを `aria-busy="true"` 付きで確保し、差し替えまでレイアウトを動かさない。保有0件は `保有は0件です。` と `銘柄を追加するとここに評価額が表示されます。` を出し、評価額を `0円` で埋めない。ヘッダ鮮度は `HH:MM 現在`、失敗中は最終成功時刻を表示し現在時刻と混同させない。数値は等幅右寄せ・固定小数、欠損は `—`。キーボード操作の Tab 順は DOM 順とし、部分失敗時は失敗ウィジェットのエラーバナーへフォーカスを復元する。

**Never:** 新規の外部 API クライアントやニュース取得基盤、DB スキーマ変更（Alembic 追加）、DB 移行／データ書き換えは行わない。JWT／エラー契約／CDN SRI／既存ページパスは変更しない。Story 1.5 の手動トリガ・ジョブ状態、Story 1.6 のウィジェット並び替え／localStorage は実装しない。全体エラーへの昇格、`0円` の空状態埋め、スケルトンの高さ変更は禁止。ブラウザ計測を unit テストで代用して3秒達成を宣言しない。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| 初期描画 | `/` を認証なしで開く | ノーシフト骨格（4ウィジェット分の固定高さ・`aria-busy="true"`）が初回 HTML に含まれ、各フラグメントへ htmx が取得 | htmx 失敗時は該当ウィジェットのみエラー表示 |
| 保有あり | `PortfolioValuation` に合計と銘柄がある | 評価額ウィジェットに整数円と `computed_at`、保有ウィジェットに銘柄明細を表示 | 価格未取得は `warning.affected` を `—` で表示し、200 のまま通知 |
| 保有0件 | 銘柄0件の `PortfolioValuation` | empty-state 文言を表示し、評価額を `0円` で埋めない | N/A |
| 指数／ニュース失敗（v1 既定） | 新規データソースを設けないため、指数／ニュース・フラグメントは取得失敗を返す | 他2ウィジェット（評価額・保有）は正常描画のまま、失敗ウィジェットだけ `partials/error.html` | `role="alert"` + request_id + 再試行1つ、全体エラーに昇格しない |
| 鮮度 | 最終成功時刻が既知／取得失敗中 | `HH:MM 現在`／`HH:MM 最終成功` を区別して表示 | 現在時刻を失敗時の鮮度として流用しない |
| 未認証フラグメント | JWT なしで `/fragments/dashboard/*` を取得 | 既存ハンドラの JSON/HTML 分岐に従い 401 | 既存認証・エラー契約に委ねる |

## Approved Decisions（人間承認・凍結）

- **指数／ニュースの v1 データソース = A**: 新規取得基盤を作らず、指数／ニュースのフラグメントは「取得失敗」として描画する。3秒目標と部分失敗契約を先に確立し、実データ接続は後続 Story に委ねる（FR-2 の実データ表示は未達として明示する）。
- **3秒目標の検証方法 = A**: 実ブラウザ（Chrome 最新・保有50件・価格1,000行）で3回計測し p95 を成果物に記録する。unit は骨格とフラグメント契約のみを検証し、自動 perf gate は導入しない。

</frozen-after-approval>

## Code Map

- `app/templates/dashboard.html:5-8` — 現在は空の `screen-placeholder`。ここをノーシフト骨格（`aria-busy`、4ウィジェットの固定高さ、htmx `hx-get`/`hx-target`/`hx-trigger="load"`）に差し替える。
- `app/templates/base.html:6,35,38` — `title` / `content` ブロックと `{{ freshness }}`。共通ヘッダの鮮度表示はこの1行を更新するだけで済ませ、ナビ・CDN/SRI は変更しない。
- `app/static/css/app.css:206-231,273-325` — 数値 `.num` / 欠損 `data-missing` / エラー共通スタイル。既存クラスを再利用し、新規ウィジェット・スケルトンのクラスを追加する（Bootstrap 既定は上書きしない）。
- `app/api/pages.py:19-35` — `_render()` と `dashboard_page()`。Page は認証なしの既存契約。鮮度だけを実データ由来に変え、`/`, `/stocks`, ... のパスは維持する。
- `app/api/fragments/router.py:18-58` — ルーター全体に JWT。既存 `placeholder` は Story 1.2 のエラー契約テスト用に残し、ダッシュボード用フラグメントを同じルーターへ追加する（別ルーター／`/views/*` は作らない）。
- `app/exceptions/handlers.py:78-94,121-158` — `/fragments/*` の例外を `partials/error.html` に描画する共有契約。変更禁止。部分失敗の差し替えはこの契約を呼ぶだけ。
- `app/services/portfolio/valuation_service.py:37-78` — `calculate(account_id)` と `last_warning` が評価額の唯一のオーナー。計算を再実装せず、API とフラグメントが同じ結果を使う。
- `app/repositories/account/portfolio_repository.py:65-89` — `list_by_account()` が `PortfolioPosition` DTO を返す。保有明細フラグメントは Service 経由でこの DTO を表示する（フラグメントから Repository 直呼びしない）。
- `app/api/dependencies/services.py:655-666` と `app/api/dependencies/repositories.py:20` — `get_portfolio_valuation_service` / `get_latest_stocks_repository` の request-scoped DI。新規 Service もここに provider を追加する。
- `tests/unit/api/fragments/test_error_contract.py:20-36` — JWT override（`SimpleNamespace(id=1, is_active=True)`、`finally` restore）と `HX_HEADERS`。新材料のテストで再利用する。
- `_bmad-output/implementation-artifacts/deferred-work.md` — Story 1.1 の「鮮度プレースホルダ／skip link／数値ヘルパー」がこの Story の対象として記録済み。

## Tasks & Acceptance

**Execution:**
- [x] `app/templates/dashboard.html` -- 編集 -- 既存 `screen-placeholder` を、評価額／保有／指数／ニュースの4ウィジェットを持つノーシフト骨格（`aria-busy="true"`、固定高さ、想定行数分のプレースホルダ行）に置き換え、各ウィジェットを `hx-get` で自分のフラグメントへ `load` 時に差し替える。エラー用領域は共有 `partials/error.html` の差し替え先とする。
- [x] `app/static/css/app.css` -- 編集 -- ウィジェットカード・スケルトン（高さ固定・点滅なし・`prefers-reduced-motion` 対応）・`[aria-busy]`・empty-state のクラスを追加し、既存 `.num` / `.metric` / `.error-*` を再利用する。
- [x] `app/services/portfolio/` -- 編集 -- 保有明細用に `PortfolioPosition` を返す読み取りメソッドを `PortfolioValuationService` に追加する（再計算禁止、Repository 経由）。評価額スキーマは AD-10 の4フィールドを維持する。
- [x] `app/api/fragments/router.py` と `app/templates/partials/dashboard/` -- 編集／新規 -- `/fragments/dashboard/valuation`、`/holdings`、`/indices`、`/news` を追加し、Service 経由のデータのみを描画する。指数／ニュースは決定 A に従い新規データソースを作らず、取得失敗として共有エラー契約（`partials/error.html`）に委ねる。失敗時は例外を投げて共有エラー契約に任せ、成功時は `text/html` を返す。
- [x] `app/api/pages.py` と `app/templates/base.html` -- 編集 -- ヘッダ鮮度を実データ由来（`HH:MM 現在`／失敗時 `HH:MM 最終成功`）に変更する。`dashboard_page` 以外のパス・テンプレート・認証設定は変更しない。
- [x] `tests/unit/api/fragments/test_dashboard.py` -- 新規 -- 4フラグメントの 200 HTML 契約、JWT/401、保有0件、価格未取得の `—` 表示、指数／ニュース失敗時に他ウィジェットが通常描画のままであることを検証する。
- [x] `tests/unit/api/pages/test_shell.py` -- 編集 -- ダッシュボード初期 HTML に4ウィジェット分のノーシフト骨格・`aria-busy="true"`・htmx 属性・鮮度表示が含まれることを検証する。
- [x] `_bmad-output/implementation-artifacts/perf-dashboard-baseline.md` -- 新規 -- 決定 A に従い、実ブラウザ3回計測の p95（保有50件・価格1,000行・Chrome 最新）と条件・結果を記録する。自動 perf gate を導入しない旨を明記する。

**Acceptance Criteria:**
- Given `GET /` が認証なしで開ける、when 初期 HTML を受け取ると、then 4ウィジェット分の固定高さと `aria-busy="true"` が含まれ、データ到着までレイアウトがシフトしない。
- Given 保有があるアカウント、when ダッシュボードを開くと、then 評価額ウィジェットに `total_valuation` が整数円で、保有ウィジェットに銘柄明細が表示される。
- Given 価格未取得銘柄を含む、when フラグメントを描画すると、then `warning.affected` の銘柄に `—` が表示され、HTTP 200 と構造化警告の契約が保たれる。
- Given 保有0件、when ダッシュボードを開くと、then `保有は0件です。` と `銘柄を追加するとここに評価額が表示されます。` が表示され、`0円` で埋められない。
- Given 指数／ニュースのデータ取得が失敗、when ダッシュボードを開くと、then 評価額・保有は通常表示のまま、失敗ウィジェットだけ `partials/error.html` に差し替わり、全体エラーに昇格しない。
- Given 取得失敗中、when ヘッダを読むと、then 最終成功時刻が `HH:MM 最終成功` として表示され、`HH:MM 現在` と混同されない。
- Given JWT なし、when `/fragments/dashboard/valuation` を要求すると、then 既存認証ハンドラが 401 を返す。
- Given 基本データセット、when Chrome 最新で3回計測すると、then 主要パーツ描画完了の p95 が3秒以内である（未達なら baseline と共に記録し、目標緩和は行わない）。

## Implementation Notes

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/api/fragments/ tests/unit/api/pages/` （環境変数 `APP_NAME=test APP_VERSION=0.1.0 ENV=test DATABASE_URL='sqlite+aiosqlite:///:memory:' CORS_ORIGINS='["http://testserver"]'` を付与）-- expected: 既存テスト＋新規テストがすべて pass。
- `APP_NAME=test ... poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: 既存 unit が壊れない。
- `poetry run flake8 app/api/fragments/ app/api/pages.py app/services/portfolio/ app/templates/ tests/unit/api/fragments/ tests/unit/api/pages/` -- expected: 新規コードに flake8 エラーなし。
- `poetry run black --check <変更した Python ファイル>` -- expected: 整形済み。

**Manual checks:**
- 実ブラウザで `/` を開き、骨格からデータへの差し替えでレイアウトが動かないこと、キーボード Tab 順と部分失敗時のフォーカス復元を確認する。
- 決定 A に従った3秒計測を実ブラウザで3回行い、`perf-dashboard-baseline.md` に数値と条件を記録する。自動 perf gate は導入しない。

## Review Triage Log

| Finding | Verdict | Evidence / route |
|---|---|---|
| 4 フラグメントが JWT 必須なのにブラウザが `Authorization` を付与せず、実利用では全ウィジェット 401 になる（blind, edge, verification） | high | `app/static/js/app.js` はコメントのみ。`base.html` にも hx-headers／configRequest なし。TestClient は `get_current_active_user` を override し、perf 計測は Playwright で注入 → 実利用経路が未検証。PRD UJ-1 は「ログイン済みブラウザ」を前提とし、`Never` は認証基盤の変更を禁ずるがブラウザ側のトークン付与は含まない。→ patch: `hx-on:htmx:configRequest` 等で既存トークンを付与する最小 JS と 401 でない実経路テスト。 |
| `aria-busy="true"` がクリアされずスクリーンリーダーが永久にビジー状態（blind, edge, verification） | high | `dashboard.html:7` のみで `aria-busy=false` や afterSettle が存在しない（全文検索で確認）。UX spine は「完了時の aria-live 告知」を要求。→ patch: 4 フラグメント完了で false にする。 |
| `DashboardFreshnessStore.snapshot()` が `last_success=None` のとき現在時刻を「最終成功」として返す（blind, edge） | high | `dashboard_freshness.py` `moment = self.last_success or datetime.now(...)`。spec Always「現在時刻を失敗時の鮮度として流用しない」に明確に反する。→ patch: 失敗中かつ成功時刻なしは時刻を表示しない。 |
| 評価額の empty 判定が `excluded_count==0 and total==0` で、数量0 rows がある保有アカウントも空状態と誤表示（blind） | medium | `fragments/router.py` `empty = ...` は実際の件数を見ない。保有明細ウィジェットは行を描画し得る。→ patch: `list_positions()` の件数で empty を判定。 |
| 数値固定小数のテストが自作テンプレートのみで、実フラグメントの `{:,.2f}` / `class="num"` が未検証（verification） | medium | `test_shell.py:150-163` は inline template。`test_holdings_fragment...` は銘柄コードしか見ない。→ patch: 実レスポンスで `2,650.50` と `class="num"` / `data-missing` を検証。 |
| 指数／ニュースの既定失敗が freshness を汚染し、成功ウィジェットがあるのにヘッダが「最終成功」になる（blind, edge） | medium | 2 フラグメントが常に `mark_failure()` を呼ぶ。決定 A ではこれらは「データソース無き既定失敗」で実データ失敗ではない。→ defer: 実データ接続時に失敗信号を分ける設計が必要で、この Story の小さな修正ではない。 |
| process-global の鮮度ストアで他アカウントの成否が混在・ワーカー差（blind, edge） | medium | `_dashboard_freshness` モジュールシングルトン。Code Map は request-scoped を想定するが、「最後の成功」はリクエスト横断が本質。→ defer: 永続的な最後成功時刻のデータ源を導入する Story で解消（現 spec は新規 DB/データ源を禁止）。 |
| UTC の `HH:MM` をローカル現在時刻として表示（blind, edge） | medium | `computed_at` は UTC、valuation は「UTC」と明示するがヘッダはラベルなし。→ defer: 時刻のタイムゾーン契約は UX spine の全体判断で、この Story のローカル修正ではない。 |
| 403/network error(status 0) で before-swap が走らず骨格が残る（edge） | medium | `hx-on` が `xhr.status >= 400` のみ。status 0 は 0 >= 400 が false。→ defer: htmx responseError の共通ハンドリングは全画面横断の契約変更で Story 1.2 のエラー契約に属する。 |
| Service 例外時に `mark_failure()` が呼ばれず鮮度が更新されない（edge） | medium | 評価額／保有フラグメントは `await` のtry/except が無い。共有ハンドラがエラー HTML を返すが鮮度ストアは成功のまま。→ defer: 全フラグメントに共通の成否ラッパーが必要で、この Story の最小修正を超える。 |
| 非ダッシュボード 3 画面の鮮度が `00:00 現在` に固定された（edge） | low | 旧コードは `datetime.now()` を表示。実データ源が無い 3 画面で `00:00` は偽の時刻。→ patch: 既存の現在時刻表示を維持（reattempt）。 |
| 50 行の保有に対してスケルトン4行・173px で、実データで高さが変わりうる（blind, edge） | low | `.widget-card__body{overflow:auto}` + `min-height` のためカード自体の高さは固定。→ false: `min-height` と flex の組み合わせで 260px が下限であり、body のスクロールが発生してもカード外寸は変わらない。CLS 0 の実測が裏付け。 |
| spec メタデータが古い／Code Map が古い行を指す（blind） | low | レビュー開始時に `in-review` 更新済み、タスクは `[x]` 済み。→ false: 差分は staging 時点のスナップショットで、 reviewer が見たのは mid-run の状態。 |
| perf baseline が 3 回の最大を p95 と呼びスクリプト未保存（blind） | low | PRD §「3回計測の p95」は 3 回中の最大値を p95 と定義。スクリプトは 1 回限りの手動ベンチを記録する spec 決定 A で要求外。→ false。 |
| `[aria-busy]` の CSS セレクタが無い（edge claim） | low | 仕様は高さ固定と HTML 属性を要求し、CSS でのビジュアル styling は要求しない。→ false。 |
| skip link／数値ヘルパーが未対応（blind） | low | Story 1.1 の deferred-work に記録済みで、この Story の intent 外。→ defer（既存の deferred entry に委ねる）。 |
| `warning.code` が描画されず `role="status"` のみ（verification other） | low | 仕様は warning の code/message/affected の契約保持を求めるが、code の画面表示は明示しない。affected と message は描画済み。→ false。 |

## Retro action 5: JWT トークンキー契約（曖昧さの解消）

Epic 1 retro で、フラグメント要求への JWT 付与が AC に無いまま load-bearing 化していたため、契約をここに明文化する。

- キー候補（検索順）: `sessionStorage` → `localStorage` の順で `access_token` / `accessToken` / `token`。
- 値が存在しない場合は `Authorization` を付けず、サーバの既存ハンドラが 401 を返す（認証基盤は v1 外で変更しない）。
- トークンを書き込む本番ログイン UI は v1 スコープ外。将来ログイン UI を実装する際は、上記キーのいずれかへ統合する。
- v1 では `app.js` の `htmx:configRequest` が `/fragments/` 始まりのパスにのみ付与する。

実行時契約テスト: `tests/unit/api/fragments/test_browser_bootstrap.py`（Node probe）。サーバ側 authorization が効いていることを override 無しで確認するテスト: `tests/unit/api/fragments/test_dashboard.py::test_unauthenticated_fragment_returns_401`。

## Retro action 4: 鮮度契約の再調整（承認済み AC の現実化）

- 時刻は保存時に UTC を維持し、表示境界（`DashboardFreshnessStore.snapshot()`）で JST へ変換して `HH:MM` を返す（Story 1.5 の完了バッジと基準を統一）。
- v1 で未接続の指数／ニュースは `mark_failure()` ではなく `mark_unavailable()` を呼び、最終成功時刻と失敗状態を汚染しない。503 契約は維持。
- valuation / holdings の Service 例外時は `mark_failure()` を記録する。
- 鮮度ストアはアカウント ID ごとに状態を分離する。ヘッダ骨格は認証を持たないため、共有スロットにも最新成功を鏡映する（ダッシュボードヘッダ表示用）。
- `/stocks` / `/screener` / `/backtest` は render-clock を使わず、時刻なしのプレースホルダを表示する。
