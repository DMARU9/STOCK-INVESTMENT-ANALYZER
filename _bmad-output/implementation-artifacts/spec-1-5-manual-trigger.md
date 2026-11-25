---
title: 'Story 1.5 手動データ取得とクライアント側ジョブ状態'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '3b35cacb2d0c1bb0f5a0485630277ca0275e1fc3'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** ダッシュボードにはデータ取得の手動トリガが無く、`DMARU` は「最新データが揃ったか」を確認してから分析を始められない。UX モックアップの `データ取得` ボタン／`取得完了 HH:MM` バッジ／`取得失敗。再試行` は未実装で、`hx-indicator`・30秒ポーリング・フォーカス復元・`aria-live` の状態遷移も存在しない。既存の fetch 系 Service はすべて実外部 I/O を伴い、v1 の同期トリガには使えない。

**Approach:** ユーザー承認により、v1 の同期対象は既存 `LatestStocksRefreshService.run_refresh()`（DB-only・実質 no-op）とする。新規 `/fragments/dashboard/trigger`（POST を実行し、完了/失敗の結果フラグメントを返す）と `/fragments/dashboard/job-status`（現在のクライアント側状態を描画）を JWT 適用で追加する。ジョブ状態はサーバに永続化せず、htmx の `hx-indicator`＋結果フラグメントのクライアント側状態機械（`未開始`→`取得中…`→`取得完了 HH:MM` / `取得失敗`）として実装し、完了まで `hx-trigger="every 30s"` で状態を再確認する。実外部データ取得は行わないことを明示する。

## Approved Decisions（人間承認・凍結）

- **v1 の同期対象 = DB-only refresh**: `LatestStocksRefreshService.run_refresh()` を呼ぶ。外部 API（Yahoo / JPX / EDINET / yfinance）へのアクセスは追加しない。実データの鮮度向上は行わず、ジョブ状態遷移と a11y 契約の確立を目的とする。

## Boundaries & Constraints

**Always:** 既存 `/fragments/*` のルーター全体 JWT・`text/html`・共有エラー契約（`partials/error.html`、`role="alert"`、code/message/request_id、再試行1つ）に従う。トリガと状態はクライアント側のみに保持し、DB／migration／サーバ側ジョブ永続化は追加しない（`BatchJobStatusResponse` / `JobStatus` 等の廃止済みスキーマは復活させない）。ボタン押下で `hx-indicator` の `取得中…` を即時表示し、開始後は `hx-trigger="every 30s"` で状態フラグメントをポーリング、完了／失敗確定でポーリングを停止する。成功は `取得完了 HH:MM`（JST）とデータ widget の差し替え、失敗は `取得失敗` と同じ位置の「再試行」ボタンを表示する。`htmx:afterSwap` で `tabindex="-1"` のステータスバッジへフォーカスを復元し、状態遷移時のみ `aria-live="polite"` で告知する（各ポーリング tick では告知しない）。既存4 widget の `.widget-card` レイアウト、CDN/SRI、JSON API 契約、`app.js` の認証ヘッダ／`aria-busy` 解除ロジックは変更しない。

**Never:** 実外部 API 取得（fetch_and_save / fetch_and_update / process_date_range 等）をトリガから呼ばない。WS/SSE、バックグラウンドワーカー、ジョブキュー、DB 永続化を導入しない。警告・エラーを全体エラーへ昇格させない。ボタンの二重押下で並列ジョブを開始しない。ポーリング tick ごとの `aria-live` 読み上げを行わない。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| 正常開始→完了 | 取得ボタンにフォーカスして Enter | 即 `取得中…`（hx-indicator）、完了で `取得完了 HH:MM` と4 widget を差し替え、バッジへフォーカス復元 | `aria-live` は完了の1回だけ |
| 失敗 | Service が例外 | `取得失敗` と「再試行」を同じ位置に表示、ポーリング停止、バッジへフォーカス | 共有 error fragment（`role="alert"`、code/request_id） |
| 二重押下 | 取得中に再押下 | ボタン disabled＋`取得中…` のまま、並列ジョブを開始しない | 追加リクエストを送らない |
| ポーリング | 開始後、完了まで | `every 30s` で job-status を取得し DOM の状態だけを更新 | 各 tick で `aria-live` を更新しない |
| 未認証 | JWT なしで trigger / job-status | ルーター既定の 401（既存契約） | 既存エラー契約に委ねる |
| a11y | キーボードのみ・360px 幅 | ボタンとバッジが到達可能、テキストで状態が伝わる | 色だけに依存しない |

</frozen-after-approval>

## Code Map

- `app/templates/base.html:31-39` — 共通ヘッダ。`header-meta`（鮮度）の直後にステータスバッジと取得ボタンを配置するモックアップ構成。CDN/SRI と `freshness.has_data` 分岐は変更しない。
- `app/templates/dashboard.html:7-81` — 4 widget のグリッド。`TOTAL_WIDGETS=4` と連動するため、トリガは widget ではなくヘッダに置き、カウントを壊さない。
- `app/static/js/app.js:24-62` — 認証ヘッダ付与と `aria-busy` 解除（4 settled で false）。状態機械・ポーリング制御・フォーカス復元をここに追加する（AD-11 の `app.js` は共通ブートストラップ暫定、画面別ファイルの導入は Story 1.6 で判断）。
- `app/static/css/app.css:163,195-197,338-397` — `.header-meta`、ボタン focus、widget/skeleton。`.badge` / `.btn` / `.hx-indicator` のスタイルが未定義なので追加する（Bootstrap の `.btn` と衝突しない名前を使う）。
- `app/api/fragments/router.py:26-31,81-139` — ルーター全体 JWT。`_unavailable()` / `AppException` / `_render()` の契約を再利用し、`/dashboard/trigger`（POST）と `/dashboard/job-status`（GET）を追加する。
- `app/services/data_synchronization/views/latest_stocks/refresh.py:12-35` — `LatestStocksRefreshService.run_refresh()` は no-op（例外時 `ServiceError`）。これをトリガの唯一の同期先とする。
- `app/api/dependencies/services.py:252-259` — `get_latest_stocks_refresh_service()` が DI provider として既存。新規 provider は不要。
- `app/templates/partials/dashboard/` — Story 1.4 の valuation/holdings テンプレート。成功時に再取得する widget フラグメントとして再利用する（新しい成功テンプレートは作らない）。
- `tests/unit/api/fragments/test_dashboard.py:1-237` — `auth_client` / `freshness` / `_install_service` / `HX_HEADERS`。新規テストで再利用する。
- `app/schemas/batch.py:80,139` — 廃止済み `BatchJobStatusResponse` / `JobStatus`。AD-12 により参照・復活禁止（差分で削除はしないが新規コードから参照しない）。

## Tasks & Acceptance

**Execution:**
- [x] `app/templates/partials/dashboard/` に `trigger.html`（データ取得ボタンとステータスバッジ、`hx-post="/fragments/dashboard/trigger"`、`hx-indicator`、`hx-target`、`tabindex="-1"`、`aria-live="polite"`）と `job_status.html`（4状態と再試行ボタン）を追加する。
- [x] `app/templates/base.html` に trigger/job-status のマウント点を追加し、`app/templates/dashboard.html` の4 widget と `TOTAL_WIDGETS=4` を変更しない。
- [x] `app/api/fragments/router.py` に `POST /fragments/dashboard/trigger` と `GET /fragments/dashboard/job-status` を追加する。trigger は `get_latest_stocks_refresh_service` を DI で呼び、成功で `取得完了 HH:MM`（JST）、失敗で共有 error fragment を返す。ジョブ状態はサーバ側に保存しない（レスポンスのみ）。
- [x] `app/static/css/app.css` に `.badge` / `.btn` / `.hx-indicator` の最小スタイルを追加し、focus ring と 360px 幅での到達性を満たす。
- [x] `app/static/js/app.js` に状態機械（disabled による二重押下防止、完了まで `every 30s` ポーリング、完了/失敗で停止、`htmx:afterSwap` でバッジへ `focus()`、状態遷移時のみ polite 告知）を追加する。既存の認証ヘッダ／`aria-busy` 解除を壊さない。
- [x] `tests/unit/api/fragments/test_dashboard.py` に、trigger 200→成功 HTML・503→共有 error fragment・job-status の4状態・JWT 401・再試行ボタンの存在・ポーリング停止設定を検証するテストを追加する。
- [x] `tests/unit/api/pages/test_shell.py` に、ヘッダに取得ボタンとステータスバッジ（tabindex=-1／aria-live）が含まれること、4 widget カウントが変わらないことを検証するテストを追加する。

**Acceptance Criteria:**
- Given 取得ボタンにフォーカスがある、when Enter を押す、then `hx-indicator` で即 `取得中…` が表示され、完了まで `hx-trigger="every 30s"` でジョブ状態をポーリングする（WS/SSE を使わない）。
- Given 同期が成功、when フラグメントが返る、then `取得完了 HH:MM`（JST）とデータ widget の差し替えが表示され、ポーリングが停止し、`tabindex="-1"` のバッジへフォーカスが復元される。
- Given 同期が失敗、when フラグメントが返る、then `取得失敗` と「再試行」が同じ位置に表示され、共有エラー契約（code/message/request_id）が満たされ、ポーリングが停止する。
- Given 取得中、when ボタンを再押下または Enter を連続入力する、then ボタンは disabled で並列ジョブは開始されない。
- Given ポーリング tick、when 状態が変わらない、then `aria-live="polite"` の内容は更新されない（状態変化時のみ1回告知）。
- Given JWT なし、when trigger / job-status を要求する、then ルーター既定の 401 が返る。
- Given 実外部 API、when トリガを実行する、then 一切呼ばれない（`LatestStocksRefreshService.run_refresh()` のみ）。

## Implementation Notes

- `LatestStocksRefreshService.run_refresh()` は現在 no-op で外部 I/O を持たない。そのため「最新データが揃う」実益は無く、unit も高速。ジョブ状態はこの no-op の成否を クライアント側で表現する契約テストの対象である。
- AD-6/12 に従いジョブキュー・WS/SSE・DB 永続化は導入しない。30秒ポーリングは `#job-status` フラグメントを `hx-get` するだけである。
- 成功時刻は UX 用語に合わせて JST（`Asia/Tokyo`）で表示する。Story 1.4 の `computed_at`（UTC、valuation 内）とは分離し、混同しない。
- `app.js` の `TOTAL_WIDGETS = 4` は4 widget 専用。トリガはヘッダに置くため変更不要で、4 widget の `aria-busy` 解除契約を維持する。

## Verification

**Commands:**
- `APP_NAME=test APP_VERSION=0.1.0 ENV=test DATABASE_URL='sqlite+aiosqlite:///:memory:' CORS_ORIGINS='["http://testserver"]' poetry run pytest -o addopts='' -q tests/unit/api/fragments/ tests/unit/api/pages/` -- expected: すべて pass。
- 同じ環境で `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: 既存 unit（970件）が壊れない。
- `poetry run flake8 app/api/fragments/ tests/unit/api/fragments/ tests/unit/api/pages/` と `poetry run black --check <変更 Python>` -- expected: エラーなし。
- `node --check app/static/js/app.js` -- expected: 構文 OK。

**Manual checks:**
- 実ブラウザで取得ボタンに Tab 到達→Enter→`取得中…`→`取得完了 HH:MM`→バッジへフォーカス、30秒ポーリング停止、`aria-live` が完了1回のみを確認する。
- 360px 幅でボタン／再試行に到達できることを確認する。

## Review Triage Log

| Finding | Verdict | Evidence / route |
|---|---|---|
| 503 エラーフラグメントが htmx 2.0.11 既定（`swap:false` for 4xx/5xx）で差し替わらず、失敗表示と再試行が実ブラウザで出ない（blind, edge, verification） | high | trigger に `hx-on::before-swap="event.detail.shouldSwap = true"` 追加、再試行ボタンにも同属性＋`data-job-trigger` を追加。共有 error template は `refresh_failed` 時のみ these 属性を描画し、通常エラー契約は不変。テスト: `test_trigger_error_retry_swaps_and_guards_double_submit`。 |
| `hx-swap="innerHTML"` により `#job-status-fragment` がネストし、`currentState()` が古い外側の `not_started` を読み続ける（blind, edge） | high | trigger / retry を `hx-swap="outerHTML"` に変更、`fragment()` が `mount.id === "job-status-fragment"` なら自身を返すように修正。`stopPolling()` も差し替え後の要素から属性を削除。 |
| `POLL_URL` 固定 `?state=running` で、running 状態が描画されない限り 30秒ポーリングが開始されない（blind, edge） | high | `htmx:beforeRequest` で `startPolling()` を呼ぶよう修正（startPolling 側の `job.polling` ガードで二重開始を防止）。 |
| `job_status.html` が `completed_at=None` を「取得完了 None」と描画（blind, edge, verification） | medium | `{% set completed_at = completed_at if completed_at else '' %}` と success ラベルの条件付き連結に修正。テスト: `test_job_status_success_without_time_has_no_none`。 |
| `announceIfChanged()` が同ラベルの tick で `aria-live` 属性を削除し、テンプレートの polite 契約を壊す（blind, verification の派生） | medium | 属性削除をやめ、同じラベルでは何もしない（テンプレートの静的 `aria-live="polite"` を維持）。状態変化時のみ `lastLabel` を更新。 |
| 再試行ボタンが連打で並列ジョブを開始し得る（blind, edge） | medium | 再試行に `data-job-trigger` と `hx-indicator` を追加し、`beforeRequest` の `disableTrigger()` が適用されるようにした。 |
| JST 時刻が文字列形状だけで検証され UTC に変更されても pass する（verification） | medium | `test_trigger_success_uses_jst_clock` を追加し、`Asia/Tokyo` の before/after と一致することを検証。 |
| 共通 error template の retry 既定値（`hx-get` / `closest .error-fragment`）が未検証（verification） | medium | `test_generic_error_retry_keeps_get_and_closest_target` を追加（force_error=app で検証）。 |
| JS 状態機械が文字列アサーションのみで実行 verification が無い（blind, verification） | medium | `node --check` を spec の検証コマンドに含める。実行時 DOM イベント検証は Node/jsdom 依存新增を避け deferred（`a7cf6aff` が Story 1.4 で実行した Node プローブと同種の検証を最終ゲートで実施）。 |
| 405/500 の共有エラーパスで trigger の `X-Request-ID` ヘッダが無く内部例外文が UI に漏れる可能性（blind） | low | 既存共有ハンドラの request_id を `_request_id()` が再利用し、HTML 側 `data-request-id` に描画。`message` に Raw 例外文が入る点は UX モック（メッセージ表示）と整合するため false 相当。 |
| Widget 再取得が成功時に js と htmx load trigger で二重に走る／`settled` が増加のみ（blind） | low | `refreshWidgets()` は `window.htmx.ajax` で明示取得、既存 load  triggers は1回のみ。CLS 0 の Story 1.4 計測を維持。deferred。 |
| 360px ヘッダで要素が潰れる可能性（blind, edge） | low | CSS に `@media (max-width: 359px)` の gap/padding 調整を追加済み。実寸計測は Story 1.4 の methodology に委ねる。deferred。 |
| spec メタデータが古い／flake8 に JS が含まれる／sprint が in-progress（blind） | low | レビューは staging 時点のスナップショット。完了時に spec `done`・sprint `done`・検証コマンドを修正して整合させる。 |

### Post-review follow-up (verification agent FAIL → PASS)

- `hx-on::before-swap` を trigger／retry **ボタン**に付けた最初の修正は、htmx 2.0.11 が `htmx:beforeSwap` を swap target（`#job-status-fragment`）へ dispatch するため効かなかった（実 htmx ソースを Node で実行して確認）。→ ハンドラを `job_status.html` の `#job-status-fragment` ルートと `error.html` の `refresh_failed` div へ移動。ボタンからは削除。再検証で 503/400 の境界、`shouldSwap=true`、`afterSwap` 発火を実イベント probe で確認し PASS（988 unit passed）。
