---
title: 'Story 2.3 8タイムフレームチャートとキーボード操作'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: 'b9c3db16d98b9cdedfe2fff490c475c279ebaf69'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-2-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/spec-2-2-ohlcv-schema.md'
---

<intent-contract>

## Intent

**Problem:** 銘柄詳細にはチャートが無く、価格の推移を視覚にもテキストにも頼らず読む手段が無い。対応時間足は 1m/5m/15m/30m/1h/4h/日/週 の8種類で、キーボードOnlyでの値の読み取りと、読み込み中のレイアウトシフトの無い描画が求められる。

**Approach:** `app/static/js/chart.js` を Lightweight Charts 5.3.0 の唯一の adapter として追加し、8 タイムフレームタブから Story 2.2 の `OHLCVPoint` を取得して描画する。canvas に `tabindex="0"` / `role="img"` / `aria-label`（期間・終値・出来高）を付け、`ArrowLeft`/`ArrowRight` で crosshair を移動、hover と focus で同一ツールチップを表示する。直後に `<caption>` 付きテキスト代替テーブルを置き、タブは `aria-controls`/`aria-selected` でパネルと紐づける。

## Boundaries & Constraints

**Always:** チャート生成は `chart.js` の `createChart()` を唯一の入口に集約。データ取得は `/api/v1/chart/{symbol}/{timeframe}`（Story 2.2 の契約）経由。タブは `aria-controls`/`aria-selected`、パネルは `role="tabpanel"`、canvas は `tabindex="0"`/`role="img"`/`aria-label`。初期描画は高さ固定の骨格で aria-busy を true→false に遷移。テキスト代替は `<caption>` 付き `<table>`。欠損データは固定メッセージを出し他タブを操作可能に保つ。

**Never:** タイムフレームごとに別スキーマ／adapter を作る、canvas 0 個经营状态、初期描画 1秒の目標を満たさない構成の放置、CSS `order` による見た目だけの並べ替え、CSS 画像のみのツールチップ（`aria-label`/テキスト代替なきもの）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_TAB | タブ `1h` 選択 | `OHLCVPoint[]` を Lightweight Charts で描画、`aria-selected=true`、選択タブへフォーカス（WAI-ARIA 準拠。パネルへ移さない） | なし |
| LOADING | データ待ち | 高さ固定骨格、`aria-busy=true`、完了で false | なし |
| ERROR | fetch 失敗／ライブラリ例外 | `role=alert` + `データ取得に失敗しました。`、no-data と区別、`aria-busy=false` | 共有エラー契約（HTTP 失敗時は error partial） |
| A11Y_CANVAS | canvas focus | `role=img` + aria-label（期間・終値・出来高）が読み上げられる | なし |
| CROSSHAIR | ArrowLeft/Right | crosshair が1点移動、ツールチップ更新 | なし |
| TOOLTIP | hover vs focus | 同一内容のツールチップが表示される | なし |
| TEXT_ALT | 描画後 | `<caption>` 付きテーブル（期間/始値/高値/安値/終値/出来高）が直後に存在 | なし |
| NO_DATA | 空配列 timeframes | `この時間足のデータはありません。`、他タブ操作可 | なし |
| SRI | CDN 読み込み | `integrity` + `crossorigin=anonymous` が付与、E2E は vendor 切替 | CDN 失敗時はローカル vendor |

</intent-contract>

## Code Map

- `app/templates/stock_detail.html` -- 検索フォームのみのスケルトン。ここに 8 タブ＋チャートパネル＋テーブルを追加。
- `app/static/js/stock_detail.js` -- 検索キーボード処理（IME guard / aria-selected）。チャートとは分離。
- `app/static/js/dashboard.js` -- `alpine:init` 登録、`Alpine.store`、`data-*` selector、Node probe の module.exports パターン。
- `app/static/js/app.js` -- 共通 bootstrap のみ。画面固有ロジック追加禁止。
- `app/templates/base.html` -- SRI 付き CDN 読込（`integrity`/`crossorigin`）＋ `screen_scripts` ブロック。Lightweight Charts を追加し `EXPECTED_SRI`/`CDN_SOURCES` を更新。
- `app/api/v1/chart.py` -- Story 2.2 の `/api/v1/chart/{symbol}/{timeframe}`。`response_model=OHLCVResponse`、auth 依存、上限100。
- `app/schemas/chart.py` -- `OHLCVPoint` 単一契約（日足 `YYYY-MM-DD` / intraday `YYYY-MM-DDTHH:MM`）。
- `app/static/css/app.css` -- トークン、`.num`、focus ring、`@media (max-width:359px)` / `prefers-reduced-motion`。
- `tests/unit/api/pages/test_shell.py` -- SRI / script load order / aria 静的契約の参照。
- `tests/unit/api/pages/test_{widget_customization,job_state_machine,stock_detail}_js.py` -- Node probe パターン。
- `tests/browser/test_sri_cdn.py` -- opt-in 実バイト SRI 検証。

## Tasks & Acceptance

**Execution:**
- `app/static/js/chart.js`（新規） -- `createChart()` を唯一の入口とし、8 timeframe の描画・crosshair・tooltip・aria-label 更新を実装 -- Node probe で DOM スタブ実行可能にする。
- `app/templates/stock_detail.html` -- 8 タブ（`role=tab` / `aria-controls` / `aria-selected`）、`role=tabpanel`、canvas（`tabindex=0`/`role=img`/`aria-label`）、高さ固定骨格、`<caption>` 付きテーブル、no-data メッセージを追加 -- キーボード完結と no-shift を担保。
- `app/templates/base.html` -- Lightweight Charts 5.3.0 を SRI 付きで読込、E2E 用 vendor 切替を用意 -- `EXPECTED_SRI` と `CDN_SOURCES` を同時更新。
- `app/static/css/app.css` -- チャートパネル・骨格・tab スタイル（360px / reduced-motion 対応）を追加 -- no-shift と a11y を担保。
- `tests/unit/api/pages/test_chart_js.py`（新規） -- Node probe で全8 timeframe のadapter呼出、crosshair 移動、tooltip parity、aria-label 更新、no-data を検証 -- I/O Matrix の JS 側。
- `tests/unit/api/pages/test_shell.py` -- SRI／load order／aria/table 静的契約を追加 -- テンプレート側を検証。
- `tests/browser/test_sri_cdn.py` -- `CDN_SOURCES` に Lightweight Charts を追加 -- 実バイト SRI 検証を維持。

**Acceptance Criteria:**
- Given 8 timeframes、when タブ選択、then 各 `OHLCVPoint[]` が初期描画1秒以内に描画され、ロード中は高さ固定骨格＋`aria-busy=true` になる。
- Given canvas focus、when ArrowLeft/Right、then crosshair が移動し hover と同一内容のツールチップが出る。直後に `<caption>` 付きテキスト代替テーブルが存在する。
- Given データなし timeframes、when 選択、then 固定メッセージが出て他タブは操作可能なままになる。

## Spec Change Log

- 2026-11-26 (Epic 2 retro A5): HAPPY_TAB のフォーカス先を「パネル」から「選択タブ」へ修正（WAI-ARIA の tab パターンに準拠した実装と整合）。I/O Matrix に ERROR row（no-data と実障害の分離）を追記。

## Review Triage Log

## Design Notes

8 timeframes のうち `4h` は StockPriceService の TIMEFRAME_REPOSITORY_MAP に無い（1m/5m/15m/30m/1h/1d/1wk/1mo）。`4h` は `1h` データを 4 本ずつ集約するクライアント側 conversion で対応し、`chart.js` の adapter 内部に閉じ込める（API/schemas は変更しない）。`1mo` を週タブには使わず `1wk` を使う。

E2E 用 vendor 切替は `{# if testing #}` テンプレート分岐で `url_for('static', filename='vendor/...')` を参照し、テスト時にのみローカルファイルを置く方式とする。production は CDN + SRI のまま。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/api/pages/test_chart_js.py tests/unit/api/pages/test_shell.py` -- expected: all pass。
- `RUN_SRI_CHECK=1 poetry run pytest -o addopts='' -q tests/browser/test_sri_cdn.py` -- expected: all pass。
- `node --check app/static/js/chart.js` -- expected: exit 0。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean。

## Auto Run Result

Status: done
Blocking condition: none

## Review Triage Log

### 2026-11-26 — Review pass 1
- verdicts: 15 findings — high 5, medium 7, low 1, defer 2
- findings:
  - `[high]` `[patch]` タブの矢印キー移動が `setSelectedTab()` のみで `selectTimeframe()` を呼ばず、表示チャート／テーブル／aria-label が前の時間足のままになる。キーボード完了条件の核心。
  - `[high]` `[patch]` 8タブすべてが `aria-controls="chart-panel-<tf>"` を宣言するが描画されるパネルは `chart-panel-1h` のみ。7つの参照が未解決。単一パネル方式に統一し `aria-labelledby` も選択タブへ追従させる。
  - `[high]` `[patch]` `selectTimeframe()` の `.catch()` が 401/500/ライブラリ失敗をすべて「データなし」に変換。実障害と空系列を区別できない。
  - `[high]` `[patch]` `CHART_ASSET_SOURCE=local` が参照する `/static/vendor/lightweight-charts...js` が存在せず、E2E では 404→ライブラリ未読込。vendor 配置手順／ファイルを追加。
  - `[high]` `[patch]` `host.clientWidth === 0` のとき `createChart()` を黙ってスキップし `aria-busy=false` にする。チャート無しの「読み込み完了」状態になる。フォールバック幅で生成する。
  - `[medium]` `[patch]` no-data 状態で canvas focus/mousemove が `updateAccessible(label, tooltip, undefined)` を呼び、aria-label / tooltip が空文字になる。`NO_DATA_MESSAGE` を保持。
  - `[medium]` `[patch]` fetch エラー経路が前の时间足の aria-label / tooltip を残す。クリアする。
  - `[medium]` `[patch]` `aggregate4h()` が先頭要素から4本ずつ区切り、途中開始・欠損でずれたバーになる。暦の4時間境界で集約するか、非整除の端数を除外。
  - `[medium]` `[patch]` `aggregate4h()` が `point.volume || 0` で欠損を0に置換。`OHLCVPoint` の `None` 契約に反する。
  - `[medium]` `[patch]` タブの矢印キーに IME ガードが無い（canvas 側にはある）。
  - `[medium]` `[patch]` Bearer ヘッダ／`data-symbol` からの URL 生成が Node probe で未検証（スタブが options を無視）。テスト追加。
  - `[medium]` `[patch]` LC ライブラリ（約199KB）が base.html 経由で全画面に読み込まれ、ダッシュボードの1秒目標に不要なコスト。screen_scripts へ移動。
  - `[defer]` 360px 未満の横スクロール／テーブル同期は DOM レベル検証が必要で、リポジトリはブラウザランナーを意図的に持たない。実ブラウザ検証に委ねる。
  - `[defer]` 初期描画1秒の実測が無い。`epic-2-context.md` の perf 再計測導線に従い実データ接続後に計測する。
  - `[low]` 8タイムフレーム定義が `CHART_TIMEFRAMES` / `TIMEFRAMES` / テストに重複。すぐ実害は無いが次 Story で共有化を検討。
