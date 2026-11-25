---
title: 'Story 1.6 ウィジェット表示・並びのカスタマイズ'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '2c5f12d5a4dc6fb62d59b0b457b5a02526e4fdc1'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** ダッシュボードの4ウィジェット（評価額／保有／指数／ニュース）と手動トリガは固定配置で、利用者は見たい情報だけを残すことも並び替えることもできない。Story 1.4/1.5 の画面ロジックは共通 `app.js` に集中しており、AD-11 の「画面ごと `<screen>.js`、共通 bootstrap のみ」という規約に反している。

**Approach:** Alpine.js 3.17.5 のローカル状態で `sia:v1:dashboard:widgets` に `{version:1,payload:[{id,visible,order}]}` の versioned envelope を読み書きし、表示／非表示と並び順を再訪時に復元する。キーボード操作は `Space` 掴み→`ArrowUp`/`ArrowDown` 移動→`Enter` 確定→`Esc` 取り消し、マウスでも代用できるボタンを設ける。保存失敗時は last-known-good にフォールバックし、完了時だけ「評価額を2番目に移動しました」を `aria-live="polite"` で1回告知する。Story 1.4/1.5 のダッシュボード専用 JS を `app/static/js/dashboard.js` へ分離し、`app.js` は共通ブートストラップに戻す。

## Approved Decisions（人間承認・凍結）

- **並び替え方式 = 実 DOM 移動**: CSS `order` のように見た目だけを変える方式は採用しない。`HTMLElement.appendChild()` 等で実 DOM を並べ替え、視覚順と Tab 順を一致させる（AD-7 準拠）。htmx の `hx-get` とフラグメント差し替えが壊れないことをテストで担保する。

## Boundaries & Constraints

**Always:** localStorage キーは `sia:v1:dashboard:widgets` のみを使用し、値は `{version:1,payload:[{id,visible,order}]}` 固定。読み出しは信頼できない入力として型検証し、不正・version 不一致・既知でない `id` ・重複 `order` は既定値へフォールバックする（AD-11）。既定の `id` は `valuation` / `holdings` / `indices` / `news` / `trigger`（5要素）とし、取得トリガも並び対象に含める。実 DOM を再順序付けして視覚順＝Tab 順を維持し、キーボード／マウス双方で全操作が完了する。並び替え完了時以外は `aria-live="polite"` を更新しない（`htmx:afterSwap` の既存 polite にも競合しない）。`prefers-reduced-motion` を尊重し、移動は即時反映（アニメーション必須にしない）。既存のフラグメント URL／JWT／共有エラー契約／SRI／`hx-indicator`／`aria-busy` 解除（4 widget）を変更しない。JS は `app/static/js/dashboard.js` に置き、`app.js` は共通（JWT 付与 / aria-busy 解除）のみを維持する。

**Never:** DB／migration／サーバ側設定 API を追加しない（`AD-11` の localStorage 契約）。`version:2` などの新 envelope や未知キーを書かない。外部状態管理ライブラリや SPA ルーティングを導入しない。既存4 widget の hx-get 先・高さ・JSON 契約・a11y 属性を壊さない。フォーカスを失わせる DOM 再挿入（swap 中の widget 差し替え）を行わない。保存失敗で画面を崩したりエラーを全体昇格させない。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| 初回アクセス | localStorage にキーなし | 既定順・全表示で描画し、キーを書かない（既定のまま） | N/A |
| 保存→再訪 | `version:1` の有効 envelope | 保存した visible/order で復元され、非表示 widget は DOM／Tab 順序から除外 | N/A |
| キーボード移動 | `Space`→`ArrowUp`/`Down`→`Enter` | フォーカスを維持したまま並びが変わり、「○をN番目に移動しました」を1回 polite 告知 | `Esc` は直前状態へ戻し告知なし |
| 表示切替 | チェックボタン／Enter | widget の表示/非表示が切り替わり localStorage に即保存 | 最後の1件は非表示にしない（自分自身を消さない） |
| 不正な保存値 | `version:2` / unknown id / 重複 order / 壊れた JSON | 既定値へフォールバックし画面は崩れない | 既存 last-known-good があればそれを使う |
| localStorage 書込失敗 | QuotaExceeded / プライベートモード | 画面は現在のままで継続、last-known-good を維持 |  polite 告知は行わない（成功時のみ） |
| マウス代替 | 上下ボタンをクリック | キーボードと同じ状態遷移・保存・告知 | 360px 幅でもボタンに到達可能 |

</frozen-after-approval>

## Code Map

- `app/templates/dashboard.html:7-81` — `data-dashboard` グリッドと5要素（valuation/holdings/indices/news + ヘッダ trigger）。`x-data`/`x-for` で widget を描画する場合も、初期 HTML のノーシフト骨格・hx-get・SRI・`aria-busy` は維持する。
- `app/templates/base.html:31-49` — ヘッダの job-status と `app.js` 参照。ここに `dashboard.js` を 1 行追加する（読み込み順: htmx → Alpine → app.js → dashboard.js、Alpine は defer のため `alpine:init` でregistry 登録）。
- `app/static/js/app.js:1-218` — 共通 bootstrap（JWT 付与 / aria-busy 解除）と Story 1.5 の job 状態機械（約157行）。後者を `dashboard.js` へ移動し、`app.js` は共通のみに戻す。
- `app/static/css/app.css:338-397,480+` — widget カード・skeleton・badge。掴み中／移動可能・非表示の styling を追加する（Bootstrap 既定は上書きしない）。
- `tests/unit/api/pages/test_shell.py:1-205` — ダッシュボード初期 HTML の骨格・htmx 属性・ヘッダの job ボタン検証。既存テストは壊さず、`x-data`／`localStorage` キー／`dashboard.js` 参照を追加検証する。
- `tests/unit/api/fragments/test_dashboard.py:1-490` — 4 widget フラグメント・job trigger の契約。新規 JS のテストは文字列アサーションではなく Node 実行ベースにする（Story 1.5 の知見）。
- `_bmad-output/implementation-artifacts/spec-1-5-manual-trigger.md` — 直前 Story。job 状態を `app.js` に置いた経緯と FAIL→PASS（htmx before-swap は swap target 側）を引き継ぐ。

## Tasks & Acceptance

**Execution:**
- [x] `app/static/js/dashboard.js` を新規作成し、Alpine.js component（`x-data`）に widget の `id / visible / order` 状態、localStorage 読み書き、検証・フォールバック、キーボード（`Space` / `ArrowUp` / `ArrowDown` / `Enter` / `Esc`）とマウス操作、polite 告知を実装する。Story 1.5 の job 状態機械もここへ移す。
- [x] `app/static/js/app.js` から job/ダッシュボード専用ロジックを削除し、共通ブートストラップ（htmx configRequest の JWT 付与、aria-busy 解除）のみに戻す（AD-11）。既存の JS TEXT アサーションテストを更新する。
- [x] `app/templates/dashboard.html` と `app/templates/base.html` を編集し、`dashboard.js` を読み込む。5 widget の `id` を `data-widget-id` で付与し、実 DOM を `appendChild` で並べ替える（CSS `order` は使わず、視覚順＝Tab 順を維持）。
- [x] `app/static/css/app.css` に `data-widget-grabbed` / `data-widget-hidden` / 上下ボタン / 360px 用のスタイルを追加する。
- [x] `tests/unit/api/pages/test_shell.py` に初期 HTML 契約（`sia:v1:dashboard:widgets`、5 widget、envelope payload、dashboard.js 参照）を追加する。JS の挙動は Node ランタイムテスト（`app/static/js/dashboard.js` を `node --check` ＋ スタブ DOM でイベント発火）で検証する。
- [x] `_bmad-output/implementation-artifacts/deferred-work.md` に、Alpine 初期化と DOM 再描画の競合（htmx swap と x-for）を記録する。

**Acceptance Criteria:**
- Given ダッシュボードに5要素がある、when 初回アクセスを開くと、then 既定順・全表示で描画され、localStorage に不正な値を書かない。
- Given `Space` で評価額を掴み `ArrowDown`→`Enter` する、when 完了すると、then 評価額が2番目に移動し `sia:v1:dashboard:widgets` に `{version:1,payload:[{id,visible,order}]}` が保存され、「評価額を2番目に移動しました」が1回だけ polite で告知される。
- Given 移動中に `Esc` を押す、when 取り消すと、then 直前の並びと visible に戻り、告知は行われない。
- Given `version:2` や unknown id、壊れた JSON が保存されている、when 再訪すると、then 既定値（または last-known-good）で描画され画面が崩れない。
- Given localStorage への書込が失敗する、when 操作を確定すると、then 画面は現在の状態を維持し、news/indices の失敗契約や job 状態に影響しない。
- Given 上下ボタン／表示切替、when マウスで操作すると、then キーボードと同じ状態が保存され、360px 幅でもボタンに到達できる。
- Given `app.js` / `dashboard.js` のソース、when 配置を inspection すると、then `app.js` にウィジェット／job 状態が無く、`dashboard.js` に存在する（AD-11）。

## Implementation Notes

- Alpine.js 3.17.5 は CDN defer で読み込まれるため、`document.addEventListener("alpine:init", ...)` で `Alpine.data("dashboardWidgets", ...)` を登録する。既存の htmx `load` フラグメントは Alpine の DOM 再描画（`x-for`）と競合し得るため、初期 HTML の骨格を残しつつ表示／並びだけを `x-bind` で適用する（DOM の破壊的再生成を避ける）。
- 既存 `TOTAL_WIDGETS = 4` の aria-busy 解除は4つのデータ widget 専用。trigger（5番目）はヘッダにあるためカウントしない。job 状態機械を `dashboard.js` へ移す際もこの定数を維持する。
- 告知文は UX spine の「評価額を2番目に移動しました」を踏襲し、widget 名は日本語表示名（評価額／保有明細／指数／ニュース／データ取得）を使う。順序は 1-origin で告知する。

## Verification

**Commands:**
- `APP_NAME=test APP_VERSION=0.1.0 ENV=test DATABASE_URL='sqlite+aiosqlite:///:memory:' CORS_ORIGINS='["http://testserver"]' poetry run pytest -o addopts='' -q tests/unit/api/pages/ tests/unit/api/fragments/` -- expected: 既存＋新規テストが pass。
- 同じ環境で `-n auto tests/unit/` -- expected: 既存 unit（988件）が壊れない。
- `node --check app/static/js/app.js && node --check app/static/js/dashboard.js` -- expected: 構文 OK。
- `node <dashboard.js をスタブ DOM で読み込むプローブ>` -- expected: キーボード移動／保存／不正値フォールバック／書込失敗が実行時に検証できる。
- `poetry run flake8 app/api/ tests/unit/api/pages/ tests/unit/api/fragments/` と `black --check <変更 Python>` -- expected: 新規コードにエラーなし。

**Manual checks:**
- 実ブラウザで `Space` → `ArrowDown` → `Enter`、`Esc`、マウス上下ボタン、再訪時復元、360px 幅到達性を確認する。

## Review Triage Log

### Step 4 (in-review → done)

| Source | Finding | Disposition | Evidence |
|---|---|---|---|
| Edge Case Hunter | 子ボタン（掴む/↑/↓/表示）の Enter/Space がsection の `onKeydown` へバブルし `preventDefault()` でネイティブ click が抑制される | Fixed | `dashboard.js:onKeydown` が `event.target` に `data-widget-id` が無い場合 early return。Node probe に Enter バブル guards を追加。 |
| Edge Case Hunter | 自分自身を非表示にするとfocus が body へ落ちる | Fixed | `toggleVisible()` が非表示前に `active` を保存し、直後の可視 widget の `[data-widget-visible]` へ退避。テンプレ 5要素に `data-widget-visible` を付与、Node probe に検証追加。 |
| Fresh Edge Case | 保存済み `trigger` 非設定が他画面ヘッダに反映されない（Alpine proxy 更新不足） | Fixed | `setSharedVisibility()` が生 object と `Alpine.store` proxy の両方を更新。 initialization で `readEnvelope()` を読み込み、Node probe に再訪アサーション追加。 |
| Fresh Edge Case | 連続する同一移動で aria-live が発火しない／掴んだだけで移動していないのに告知される | Fixed | `announce()` が `Alpine.nextTick` で once-clear-then-set。`pendingOrder` で実移動を検出し no-op commit は告知なし。Node probe に連続移動・no-op アサーション追加。 |
| Fresh Edge Case | 未確定移動が別 widget の表示切替保存に混ざる | Fixed | `toggleVisible()` が先に `cancel()` し、`toggleGrab()` が掴み直し前に `cancel()`。Node probe に検証追加。 |
| Fresh Edge Case | 非表示 widget を含んだ移動・告知が視覚順と一致しない | Fixed | `move()`/`moveByButton()`/`announcePosition()` が可視 widget のみで位置を算出。Node probe に可視順アサーション追加。 |
| Verification Gap | 再訪 visible 復元、単一違反 envelope（未知 id/重複 order/不正 visible/範囲外 order/0 visible）、blur 復元 branch が未検証 | Fixed | Node probe に各 5件 payload・blur simulate・再訪 visible アサーションを追加。 |
| Verification Gap | Alpine 登録／マウスボタン bind／app.js からの job ロジック削除が文字列のみ | Fixed | `test_shell.py` に各 widget の `moveUp/moveDown/toggleVisible` bind、ヘッダ store bind、`app.js` forbidden identifier 検証を追加。 |
| Verification Gap | `applyDomOrder()` の focus restore branch がテストで到達不能 | Fixed | appendChild が activeElement をクリアする stub を追加し branch を発火させる。 |
| Blind Hunter | 初期 envelope / CSS order 不使用 / Tab 順 / last-known-good alias | Triaged | `validate()` は `state.push({...})` でコピーするため alias なし。CSS order 不使用は HTML テストが検証。 |
| Deferred | htmx swap と DOM 移動の競合、実ブラウザ 360px/reduced-motion | Deferred | `deferred-work.md` に記録（実ブラウザ／jsdom 要、新規ツール依存を避け既存 Story の手動検証に委ねる）。 |
| Independent Verification (FAIL→PASS) | `EnvelopeStore.write()` が生配列を `lastKnownGood` へ別名保持し、コミット後の Esc／書込失敗が確定済み状態を壊す | Fixed | `write()` が `widgets.map(w => ({id,visible,order}))` でスナップショットコピー。Node probe に連続コミット＋Esc＋書込失敗の検証追加。 |
| Independent Verification (FAIL→PASS) | キーパスが Tab 到達可能な要素から開始できない（section の keydown が子ボタンを無視） | Fixed | `onKeydown` が `data-widget-grip` アンカーからのイベントも section と同じく処理。Node probe に grip ターゲットでの Space→Arrow→Enter/Esc 検証追加。（再検証で `press()` helper が第4引数 target を落としていたため修正し、実 grip ターゲットを通すようにした）。 |
