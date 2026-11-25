---
status: final
stepsCompleted: ['step-01-validate-prerequisites', 'step-02-design-epics', 'step-03-create-stories', 'step-04-final-validation']
inputDocuments:
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/addendum.md
  - _bmad-output/planning-artifacts/architecture/architecture-STOCK-INVESTMENT-ANALYZER-2026-11-24/ARCHITECTURE-SPINE.md
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/DESIGN.md
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/EXPERIENCE.md
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/mockups/dashboard.html
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/mockups/stock-detail.html
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/mockups/screening.html
  - _bmad-output/planning-artifacts/ux-designs/ux-STOCK-INVESTMENT-ANALYZER-2026-11-24/mockups/backtest.html
---

# STOCK-INVESTMENT-ANALYZER - Epic Breakdown

## Overview

This document provides the complete epic and story breakdown for STOCK-INVESTMENT-ANALYZER, decomposing the requirements from the PRD, UX Design if it exists, and Architecture requirements into implementable stories.

## Requirements Inventory

### Functional Requirements

- **FR-1 ポートフォリオサマリー表示** — 利用者はダッシュボードで評価額と保有銘柄一覧を確認でき、主要パーツは3秒以内に描画され、保有0件では空状態が表示される（UJ-1）。
- **FR-2 主要インデックスと最新ニュース** — 利用者は主要インデックスの時系列と最新ニュースを確認でき、外部取得失敗時は失敗パーツのみエラー状態で表示されダッシュボード全体は描画される（UJ-1）。
- **FR-3 手動トリガとジョブステータス** — 利用者は手動トリガでデータ同期を開始し、running → success/failed の状態遷移と失敗時のエラー・再試行を確認できる（UJ-1）。
- **FR-3a ウィジェットカスタマイズ** — 利用者はダッシュボードの主要ウィジェット（評価額・保有・指数・ニュース・手動トリガ）の表示／非表示と並び順を選択でき、再訪時に復元され、キーボードのみで完結する（UJ-1）。
- **FR-3b 横断的 a11y / レスポンシブ** — 全画面は WCAG 2.1 AA と 360〜1920px を満たし、UJ-1〜4 がキーボードのみで完了し、コントラスト 4.5:1（大文字 3:1）、`aria-sort`、hover/focus 等価、360/1920 で主要操作到達を満たす。
- **FR-4 銘柄検索** — 利用者は銘柄コード／名称の部分一致で検索し、該当一覧から銘柄詳細へ遷移でき、該当なしでは空状態が表示される（UJ-2）。
- **FR-5 複数タイムフレームのチャート表示** — 利用者は選択銘柄の OHLCV を8タイムフレームで確認でき、初期描画1秒以内、データなしフレームでは空状態となる（UJ-2）。
- **FR-6 ファンダメンタル情報と比較機能** — 利用者は EPS/BPS/売上/営業利益/純利益/ROE/自己資本比率を表示し、複数銘柄を横並び比較でき、欠損値は `—` で表示される（UJ-2）。
- **FR-7 複合条件による絞り込み** — 利用者は PER/PBR/ROE 等の指標と期間を組み合わせて銘柄を絞り込み、ソート・フィルタが200ms 以内に応答し、0件では空状態を表示する（UJ-3）。
- **FR-8 条件の保存と再利用** — 利用者は絞り込み条件を保存して再選択適用でき、同一条件の重複保存時に通知される（UJ-3、保存先は localStorage）。
- **FR-9 CSV エクスポート** — 利用者は絞り込み結果を UTF-8（BOM 付き）CSV でエクスポートでき、列と行数が画面の絞り込み結果（全件・現在条件）と一致する（UJ-3）。
- **FR-10 バックテスト設定と実行** — 利用者は期間・初期資金・売買ルールを指定してバックテストを同期実行でき、必須パラメータ未入力時は実行せずエラーを表示する（UJ-4）。
- **FR-11 バックテスト結果の可視化** — 利用者は資産曲線・取引ログ（日時/銘柄/売買区分/数量/価格）・主要評価指標を同一画面で確認でき、失敗時にエラーと再試行が提供される（UJ-4）。
- **FR-12 レイヤー依存順の整合** — 新規・修正コードは Presentation→API→Schemas→Services→Repositories→Models に従い、Services の直接 DB アクセスと API の Repository 直接呼び出しが是正される（修正対象は UJ 直結ファイルに限定）。
- **FR-13 未実装機能の backend 追加** — ダッシュボード（評価額・保有・インデックス・ニュース）／スクリーニング／バックテストの API・Service・Schema が追加され、OpenAPI に掲載され、ORM を直接返さず既存 API 契約を破壊しない。
- **FR-14 API レスポンス改善** — 一覧・集計系にページネーション／上限を設け、screening の year フィルタを SQL 側へ移して暗黙の100件切り詰めを解消し、N+1 を解消して 3秒/200ms の目標を妨げない。

### NonFunctional Requirements

- **NFR-1 初期表示性能** — ダッシュボード主要パーツの初期表示は3秒以内（未計測 baseline、Chrome・50保有銘柄・1,000行・3回計測の p95）。
- **NFR-2 操作応答性能** — ソート／フィルタ操作は200ms 以内（同上の測定条件）。
- **NFR-3 チャート描画性能** — チャート初期描画は1秒以内。
- **NFR-4 アクセシビリティ** — WCAG 2.1 AA、本文4.5:1／大文字3:1、`aria-sort`、`aria-live polite` の状態変化のみ、`role="alert"` の別チャンネル、キーボードフォーカス可視、チャートのテキスト代替とキーボード十字カーソル（SM-7/8）。
- **NFR-5 レスポンシブ** — 360px と1920px で全ジャーニーが完結し、情報の切り捨てが起きず操作ボタンは画面内に残る（SM-9）。
- **NFR-6 API 契約非破壊** — 既存 `/api/v1/*` のレスポンス形状について追加は許可、削除・型変更は禁止。Pydantic response_model と pytest contract test でガードする。
- **NFR-7 データ形式** — 日時は ISO-8601、数値は等幅右寄せ固定小数、通貨は円・整数（`Decimal`/`ROUND_HALF_UP`）、欠損は `—`、CSV は UTF-8 BOM 付き。
- **NFR-8 ページネーション** — 一覧 shape は `{"items","total","limit","offset","next_cursor"}`, `MAX_PAGE_SIZE=100` を一本化。
- **NFR-9 クライアント永続化** — localStorage キーは `sia:v1:<screen>:<purpose>` 登録制・`{version:1,payload}` envelope・型検証フォールバック。
- **NFR-10 テスト導線** — unit 軽量並列実行を維持し、contract test と fragment エラー契約テストを unit に含める。E2E は実 API・実 DB の既存制約を維持。
- **NFR-11 セキュリティ／認証** — 既存 JWT/bcrypt を変更せず、JSON API とフラグメントの双方に既存認証依存を適用する（認証画面は v1 外）。

### Additional Requirements

- レイヤー依存順（AD-1 / FR-12）と Repository 独占 SQL。修正は UJ 直結ファイルに限定（AD-1）。
- 通信経路は2つだけ: HTML フラグメント `/fragments/<screen>/<part>`（AD-9、Services チェーン経由、JWT 適用、`response_model` 対象外）と JSON `/api/v1/*`（response_model 必須）。既存 `/views/*` と `/admin/batch` は廃止（AD-2/3/9）。
- 評価額は `PortfolioValuationService.calculate()` が唯一のオーナー。`Decimal(str(price))*qty` を `ROUND_HALF_UP` scale=0 で銘柄ごとに丸めて合計し、`PortfolioValuation` スキーマで共有（AD-10）。
- 同期バックテスト（htmx 同期、DB 永続化なし、v2 でキュー再評価）と localStorage 条件保存（AD-6/11）。
- 除外判断の継承: データ取得効率化／クライアントイベントログ／銘柄詳細ニュース／期間比較／認証・設定画面／全コードベース一括是正。
- 重複整理の既存判断（docs/develop-guide/refactor-decisions.md）を尊重し converter/fetcher/saver/parser の新規共通化は行わない（AD/DEFER）。
- Deferred（v2）: htmx 4 / Bootstrap 6、バックテスト非同期化、条件の DB 共有、マルチワーカー化、WebSocket/SSE（v1 は30秒ポーリング固定）。
- E2E 依存回避: E2E 用 `app/static/vendor/` に JS を vendoring し CDN 到達性に依存しない（Frontend asset pinning）。

### UX Design Requirements

- **UX-DR-1〜5 デザイントークン**: ライト単一テーマ（色 hex 21 種、nav focus `#B9D6F2`、border-strong `#7A8698`、focus-ring `#163A57`、focus-ring-on-fill `#FFFFFF`、up `#0C6C4A`、down `#B42318`）、7タイプロール（system sans＋等幅数値 metric 24/600・number-table 13/400・右寄せ固定小数・欠損 `—`）、rounded/sm〜full、4px spacing scale（sidebar 216 / header 56 / row 32 / focus 2）、Bootstrap 5.3.9 継承。詳細は `.openclaude/skills/bmad-ux/.../DESIGN.md` を参照。
- **UX-DR-6〜19 コンポーネント**: 別名表（EXPERIENCE↔DESIGN）に従い、`nav-sidebar`（active `#B9D6F2`＋太字）／`widget-card`＋新規 `reorder-grip`（Space→Arrow→Enter/Esc、`sia:v1:dashboard:widgets`）／`metric-cell`／`data-table`（`aria-sort`・ライブ件数・URL ページング）／`filter-bar`（PER/PBR/ROE＋期間、Enter 確定、`sia:v1:screening:conditions`）／`status-badge`＋`not-started-state`（4状態をテキスト併記）／`error-banner`＋新規 `error-fragment`（role=alert・code/message/request_id・再試行1つ）／`chart-frame`＋キーボード十字カーソルと `<caption>` 付き代替テーブル／新規 `backtest-layout`（設定＋結果同画面、`sia:v1:backtest:conditions`）／新規 `export-control`（UTF-8 BOM）／`button`/`empty-state`/`skeleton`（ノーシフト・静止またはゆっくり点滅）。
- **UX-DR-20〜34 状態パターン**: 必須パラメータ欠落（aria-invalid+フォーカス復帰）／計算中（disabled＋「計算中…」）／計算失敗（role=alert・設定残存）／取引0件（ログ「取引はありません。」・指標 `—`）／コールドロード（aria-busy+ノーシフト）／保有0件／検索0件／スクリーニング0件／部分失敗（widget のみ差替）／全体エラー／手動トリガ状態機械（hx-indicator→成功/失敗フラグメント・30秒ポーリング）／重複保存通知／基礎データ欠損 `—`／時間足データなし／鮮度（`15:42 現在`・失敗中は最終成功時刻）。
- **UX-DR-35〜41 キーボード/a11y**: UJ-1〜4 キーボード完結、Tab=DOM 順、fragment ごとの focus 権限者（`tabindex=-1`＋`htmx:afterSwap`）、hover/focus 等価、WCAG AA コントラスト実測値、aria-live polite/assertive 分離、360px escape hatch（`role=region`＋`tabindex=0`）、aria-invalid+aria-describedby。
- **UX-DR-42 ボイス＆トーン**: 日本語・短文・数値と時刻を主語近く。助言／推奨／感嘆／熱量表現禁止。`15:42 現在`／`取得完了 15:42`／`該当なし。条件を変更してください。`／`8,240 件（1–50 件目）` 等。
- **UX-DR-43〜45 レスポンシブ**: 360–767（nav 横並び・表横スクロール＋固定列・チャート代替表下）／768–1199（nav アイコン＋短縮ラベル・widget 2カラム）／1200–1920（nav フル・widget 3カラム・バックテスト設定と結果を左右並列・保存値は viewport 非依存）。
- **UX-DR-46〜49 キーフローとモック**: Flow 1 朝の確認／Flow 2 銘柄調査／Flow 3 スクリーニング／Flow 4 戦略検証。視覚リファレンス `mockups/{dashboard,stock-detail,screening,backtest}.html`、spine 優位。

### FR Coverage Map

FR-1: Epic 1 — 評価額・保有サマリーと backend（portfolio API/Service/Repository）
FR-2: Epic 1 — インデックス・ニュースと部分失敗表示
FR-3: Epic 1 — 手動トリガとクライアント側ジョブ状態（30秒ポーリング）
FR-3a: Epic 1 — ウィジェット表示/並びの保存・復元（キーボード完結）
FR-3b: Epic 5（各 Epic 受入にも埋め込み）— WCAG 2.1 AA / 360–1920px / キーボード完結
FR-4: Epic 2 — 銘柄コード/名称の部分一致検索と詳細遷移
FR-5: Epic 2 — 8タイムフレームの OHLCV チャート（1秒以内・キーボード十字カーソル付き）
FR-6: Epic 2 — ファンダメンタル表示と複数銘柄比較（欠損 `—`）
FR-7: Epic 3 — 複合条件絞り込み（200ms・SQL 側 filtering）
FR-8: Epic 3 — 条件の localStorage 保存・再利用・重複通知
FR-9: Epic 3 — UTF-8 BOM CSV エクスポート（全件・条件引継ぎ）
FR-10: Epic 4 — バックテスト設定と同期実行（必須バリデーション）
FR-11: Epic 4 — 資産曲線・取引ログ・評価指標の可視化と失敗再試行
FR-12: Epic 5（各 Epic の修正ファイルで適用）— レイヤー依存順と Repository 独占 SQL
FR-13: Epic 1/2/3/4 — 各画面を支える API/Service/Schema の新規追加（ORM 直接返却禁止・契約非破壊）
FR-14: Epic 3（100件切り詰め解消を主担当）＋ Epic 5 — ページネーション/N+1/上限の全体最適

## Epic List

### Epic 1: ダッシュボードと画面基盤

DMARU はアプリを開いた最初の画面で、評価額・保有・主要指数・最新ニュースを3秒以内に把握し、ウィジェットを自分用に並べ替え、データ同期を開始・完了確認できる。完了後はこの画面と shell（左固定ナビ・ヘッダ・デザイントークン）が利用可能になり、以降の Epic はこの上に構築する（KV:3.1 FR-1/2/3/3a、FR-13/14 の一部）。

### Epic 2: 銘柄調査（検索・チャート・比較）

DMARU は気になる銘柄をコード/名称で検索し、詳細画面で8タイムフレームの価格チャートとファンダメンタル情報を確認し、複数銘柄を横並びで比較できる。チャートはキーボードでも値を読め、欠損値は `—` で明示される（FR-4/5/6、FR-13 の一部）。Epic 1 の shell/nav を利用する。

### Epic 3: スクリーニングと結果活用

DMARU は PER/PBR/ROE と期間の複合条件で銘柄を絞り込み、200ms 以内の応答で結果を確認し、条件を保存・再利用し、結果を CSV で取り出せる。従来の暗黙100件切り詰めは解消され、スクリーナーから銘柄詳細へ往復しても条件が復元される（FR-7/8/9、FR-14 主担当、FR-13 の一部）。Epic 1/2 の shell と詳細遷移を利用する。

### Epic 4: バックテスト戦略検証

DMARU はバックテスト画面で期間・初期資金・売買ルールを設定して同期実行し、資産曲線・取引ログ・評価指標を同じ画面で読み、必要なら CSV を取り出せる。設定は結果表示後も残り、失敗時はエラーと再試行が提供される（FR-10/11、FR-13 の一部）。Epic 1 の shell を利用する。

### Epic 5: 横断的品質と契約ガード

全画面に対して a11y（キーボード完結・focus 復元・ARIA・コントラスト）、API 契約非破壊（contract test）、性能測定条件（未計測 baseline の確立）、軽量 unit 並列導線の維持を単独の成果として検証・整備する。各 Epic の受入条件にも同じ基準を埋め込み、ここで最終ゲートをかける（FR-3b/12/14 の横断面、NFR-1〜11）。
---

## Epic 1: ダッシュボードと画面基盤

DMARU はアプリを開いた最初の画面で、評価額・保有・主要指数・最新ニュースを3秒以内に把握し、ウィジェットを自分用に並べ替え、データ同期を開始・完了確認できる。完了後は shell（左固定ナビ・ヘッダ・デザイントークン）が利用可能になり、以降の Epic はこの上に構築する。

### Story 1.1: 画面シェルとデザイントークンの確立

As a 開発者,
I want 左固定ナビ（4画面）・画面内ヘッダ・Bootstrap 5.3.9 を基盤にデザイントークンを適用した共通レイアウトを持つ,
So that 以降の全画面が同じ構造・視覚で実装できる。

**実装する要件:** FR-13 — UX-DR-1〜5, 7, 43〜45; AD-2/3

**Acceptance Criteria:**

**Given** リポジトリルートから `poetry run uvicorn app.main:app` で起動している
**When** 任意の画面テンプレートを描画する
**Then** 216px の左固定ナビに「ダッシュボード／銘柄詳細／スクリーニング／バックテスト」の4項目が常時表示され、現在地は `#B9D6F2` の細線と太字で示され、色だけに依存しない
**And** 56px の画面内ヘッダに見出しと `15:42 現在` 形式の鮮度が表示され、フォーカスリングはライト面 `#163A57` / ナビ面 `#B9D6F2` / 塗りボタン上 `#FFFFFF`（+2px 白オフセット）になる
**And** `DESIGN.md` の色・タイポグラフィ（system sans + 等幅数値）、rounded、4px スペーシング（sidebar 216 / header 56 / row 32）が CSS トークンとして定義され、数値は右寄せ固定小数・欠損は `—` で表示される
**And** `app/templates/admin/batch_trigger.html` と `app/static/js/batch_trigger.js`、`GET /admin/batch`、`POST /views/refresh-latest-stocks` は登録・ファイルともに削除され、旧ルートは 404 になる（AD-3/9）

### Story 1.2: フラグメント／JSON の二経路と共通エラー contract

As a 開発者,
I want `/fragments/<screen>/<part>` と `/api/v1/*` の二経路を確立し、共通エラーフラグメントを持つ,
So that 全画面が同じ認証・エラー規約で部分更新できる。

**実装する要件:** FR-13 — AD-2/3/9/12; UX-DR-14

**Acceptance Criteria:**

**Given** 既存 JWT でログイン済みの利用者がいる
**When** `app/api/fragments/` のルーターへリクエストする
**Then** 全フラグメントに既存 JWT 認証依存が適用され、`text/html` を返し、`response_model` の対象外になる
**And** `AppException` / `HTTPException` は捕捉され、`app/templates/partials/error.html`（`role="alert"`、code・message・request_id・アイコン、「再試行」ボタン）が適切な status で返り、JSON envelope ハンドラは `/api/v1/*` 専用になる
**And** `tests/unit/api/` に `HX-Request: true` を付けたフラグメント用エラー契約テスト（text/html・4xx/5xx・code/message 含有）があり、unit 軽量並列実行に含まれる

### Story 1.3: ポートフォリオ backend（評価額の単一オーナー）

As a DMARU,
I want ダッシュボードで評価額と保有銘柄一覧を取得できる,
So that 朝の数秒で保有状況を把握できる。

**実装する要件:** FR-1, FR-13 — AD-8/10; UX-DR-25

**Acceptance Criteria:**

**Given** `AccountPortfolios` ORM に保有銘柄が記録されている
**When** `GET /api/v1/portfolio` を呼ぶ
**Then** `PortfolioValuation {total_valuation:int, excluded_symbols:list[str], excluded_count:int, computed_at:datetime}` が返り、評価額は `PortfolioValuationService.calculate()` のみが計算する
**And** 各銘柄は `Decimal(str(price))*qty` を `ROUND_HALF_UP` scale=0（円）に丸めてから合計され、ORM を直接返さず既存 API 契約を破壊しない
**And** 価格未取得銘柄は HTTP 200 + 構造化警告（code/message/affected）で通知され、評価額から除外される
**And** `account/portfolio_repository.py` → `services/portfolio/` → `schemas/portfolio.py` → `api/v1/portfolio.py` の依存順を守り、Services が AsyncSession / `select()` を直接触らない

### Story 1.4: ダッシュボード描画と3秒目標

As a DMARU,
I want ダッシュボードで評価額・保有・指数・ニュースを3秒以内に確認できる,
So that 朝の市場確認が一画面で完結する。

**実装する要件:** FR-1, FR-2 — UX-DR-24/25/28/34; NFR-1

**Acceptance Criteria:**

**Given** 保有50件・価格データ1,000行・外部 API 応答を含む基本データセット
**When** ダッシュボードを開く
**Then** 主要パーツの描画完了まで3秒以内（Chrome 最新、3回計測の p95）で、初期 HTML はノーシフト骨格（`aria-busy="true"`、想定行数分の高さ固定）から本番データへ差し替わる
**And** 保有0件では `保有は0件です。` と `銘柄を追加するとここに評価額が表示されます。` が表示され、評価額を `0円` で埋めない
**And** 指数／ニュースの取得失敗時は評価額・保有は通常表示のまま、失敗ウィジェットのみ `partials/error.html` に差し替わり、全体エラーへ昇格しない
**And** ヘッダの鮮度は `15:42 現在`、取得失敗中は最終成功時刻を表示し現在時刻と混同させない

### Story 1.5: 手動データ取得とクライアント側ジョブ状態

As a DMARU,
I want ダッシュボードからデータ同期を開始し、完了または失敗を確認できる,
So that 最新データが揃ったことを確認してから 分析 を始められる。

**実装する要件:** FR-3 — UX-DR-30/36/39; AD-6/12

**Acceptance Criteria:**

**Given** データ取得ボタンにフォーカスがある
**When** Enter を押す
**Then** `hx-indicator` で即 `取得中…` が表示され、完了まで `hx-trigger="every 30s"` でジョブ状態をポーリングする（WS/SSE は使わない）
**And** 成功時は `取得完了 HH:MM` とデータ差し替え、失敗時は `取得失敗` と「再試行」が表示され、ジョブ状態はクライアント側のみでサーバに永続化しない
**And** 差し替え後は `tabindex="-1"` のステータスバッジへフォーカスが復元され、`htmx:afterSwap` で `.focus()` が呼ばれ、完了時にポーリングを停止する
**And** 失敗・成功の状態変化のみ `aria-live="polite"` で告知され、ポーリングの各 tick には使わない

### Story 1.6: ウィジェット表示・並びのカスタマイズ

As a DMARU,
I want ダッシュボードのウィジェット表示と並び順を自分用に保存・復元できる,
So that 日によって見たい情報を差し替えずに確認できる。

**実装する要件:** FR-3a — UX-DR-8/9/39; AD-11

**Acceptance Criteria:**

**Given** ダッシュボードに評価額・保有・指数・ニュース・取得ボタンのウィジェットがある
**When** キーボードで `Space` でウィジェットを掴み、`ArrowUp`/`ArrowDown` で移動、`Enter` で確定、`Esc` で取り消す
**Then** 表示/非表示と並び順が `sia:v1:dashboard:widgets` に `{version:1,payload:[{id,visible,order}]}` で保存され、再訪時に復元される
**And** 保存失敗時は last-known-good の値にフォールバックし画面は崩れず、完了時に「評価額を2番目に移動しました」が1回だけ polite で告知される
**And** 操作はマウスでも代替可能で、360px 幅でも並び替え操作に到達できる
---

## Epic 2: 銘柄調査（検索・チャート・比較）

DMARU は気になる銘柄をコード/名称で検索し、詳細画面で8タイムフレームの価格チャートとファンダメンタル情報を確認し、複数銘柄を横並びで比較できる。チャートはキーボードでも値を読め、欠損値は `—` で明示される。Epic 1 の shell/nav を利用する。

### Story 2.1: 銘柄検索と候補選択

As a DMARU,
I want 銘柄コードまたは名称の部分一致で銘柄を検索し、候補から詳細へ移動できる,
So that 気になる銘柄をすぐに調べ始められる。

**実装する要件:** FR-4 — UX-DR-11/26/35; AD-5

**Acceptance Criteria:**

**Given** `stock_master.py` に約4,000件の銘柄が登録されている
**When** 検索欄に部分一致文字列を入力して Enter を押す
**Then** `GET /api/v1/stock-master/symbols?limit&offset` が `limit` 上限付きで該当候補を返し、結果一覧が `text/html` フラグメントで表示される
**And** `ArrowDown` で候補を選択し Enter で `/stocks/{code}` へ遷移し、`Tab` 順序は DOM 順で候補操作がキーボードのみで完結する
**And** 該当なしでは `該当なし。銘柄コードまたは名前を確認してください。` が表示され、候補を推測せず入力は保持される

### Story 2.2: OHLCV チャートスキーマと価格 API の統一

As a 開発者,
I want チャート用の単一スキーマ `OHLCVPoint` とアダプタを持つ,
So that タイムフレーム切替で日付や調整後終値が食い違わない。

**実装する要件:** FR-5, FR-14 — AD-13; NFR-6/8

**Acceptance Criteria:**

**Given** 既存 `stock_price.py` に `timestamp` / `adj_close` を含む複数の価格表現がある
**When** `GET /api/v1/stock_price/{symbol}/{timeframe}` が呼ばれる
**Then** `app/schemas/chart.py::OHLCVPoint`（`time` は JST `YYYY-MM-DD`、`open/high/low/close/volume`、昇順・重複なし）のみで応答し、`adj_close` は `close` に正規化される
**And** `tests/unit/api/` にフィールド完全一致・昇順を検証する契約テストがあり、ORM レスポンスモデルを直接返さない
**And** 1リクエストの件数に上限が設けられ、10,000行のような未制限返却が発生しない（FR-14）

### Story 2.3: 8タイムフレームチャートとキーボード操作

As a DMARU,
I want 選択銘柄の価格を8種類の時間足で確認し、キーボードで値を読める,
So that 値動きを視覚にもテキストにも頼らず把握できる。

**実装する要件:** FR-5 — UX-DR-15/16/33/38; AD-13

**Acceptance Criteria:**

**Given** 銘柄詳細画面を開いている
**When** 1分/5分/15分/30分/1時間/4時間/日/週 のタブを選択する
**Then** 対応する `OHLCVPoint` データが Lightweight Charts で初期描画1秒以内に描画され、読み込み中は高さ固定のノーシフト骨格になる
**And** canvas に `tabindex="0"` + `role="img"` + `aria-label`（期間・終値・出来高）が付き、`ArrowLeft`/`ArrowRight` で十字カーソル（crosshair）が移動し、hover と focus で同じツールチップが表示される
**And** 直後に `<caption>` 付きテキスト代替 `<table>`（期間/始値/高値/安値/終値/出来高）があり、タブは `aria-controls` / `aria-selected` でパネルと紐づき、移動後は新しいパネルへフォーカスが移る
**And** データのない時間足では `この時間足のデータはありません。` が表示され、他のタブは操作可能なままになる

### Story 2.4: ファンダメンタル表示と複数銘柄比較

As a DMARU,
I want EPS/BPS/売上/営業利益/純利益/ROE/自己資本比率を確認し、複数銘柄を比較できる,
So that 指標の単位を揃えたまま値を突き合わせられる。

**実装する要件:** FR-6 — UX-DR-10/32/40

**Acceptance Criteria:**

**Given** 銘柄詳細でファンダメンタルデータが取得できる
**When** 比較対象銘柄を追加する
**Then** 指標が銘柄ごとに横並びで表示され、数値は等幅右寄せ固定小数で描画される
**And** 欠損値は `—` で表示され、`0` / `N/A` / 空欄で埋められず、比較テーブルでも同じ規則が適用される
**And** 比較操作はキーボードのみで追加・解除でき、360px / 1920px の両方で表の主要列に到達できる（escape hatch: `role="region"` + `tabindex="0"`）
---

## Epic 3: スクリーニングと結果活用

DMARU は PER/PBR/ROE と期間の複合条件で銘柄を絞り込み、200ms 以内の応答で結果を確認し、条件を保存・再利用し、結果を CSV で取り出せる。暗黙100件切り詰めは解消され、詳細画面へ往復しても条件が復元される。Epic 1/2 の shell と詳細遷移を利用する。

### Story 3.1: 複合条件による絞り込みとSQL側フィルタリング

As a DMARU,
I want PER/PBR/ROE と期間を組み合わせて銘柄を絞り込める,
So that 条件に一致する銘柄を漏れなく200ms 以内に確認できる。

**実装する要件:** FR-7, FR-14 — AD-5; NFR-2/8

**Acceptance Criteria:**

**Given** スクリーニング画面で PER 8–15 / PBR 0.8–1.5 / ROE 8%以上 / 期間 2026-01-01〜2026-11-24 が入力されている
**When** Enter で条件を確定する
**Then** `POST /api/v1/screening/run?limit&offset` が Repository の SQL 式中で年・指標条件を絞り、Python 側の後フィルタリングを行わず、`{"items","total","limit","offset","next_cursor"}` envelope で返す
**And** 従来の `repo.list()` 既定 `limit=100` による暗黙の件数切り詰めが解消され、100件を超える該当件数が `total` に正しく反映される
**And** `GET /fragments/screening/results` が結果テーブルと `N 件（start–end 件目）` のライブ合計を返し、ソート操作は200ms 以内に応答する（Chrome、3回計測の p95）
**And** 0件では `条件に合う銘柄は0件です。` と条件一覧のテキスト再表示と「条件を変更」ボタンが表示され、条件は保持される

### Story 3.2: ソート state とURLページネーションの復元

As a DMARU,
I want 結果の並び順とページ位置を保ったまま銘柄詳細へ往復できる,
So that 調査の途中で位置を失わずに作業を再開できる。

**実装する要件:** FR-7 — UX-DR-11/36; AD-5

**Acceptance Criteria:**

**Given** 結果テーブルが `aria-sort="descending"` の ROE 列で2ページ目を表示している
**When** 行を選択して `/stocks/{code}` へ移動し、スクリーニングへ戻る
**Then** `limit&offset` とソート列・方向が URL クエリに保持され、復元時に同じ条件・並び・ページ位置が再現される
**And** 列見出しはボタン化され、ソート状態は `aria-sort` の実値（ascending/descending/none）と ▲/▼ 的文本で示され、色だけに依存しない
**And** 行選択は Enter でも可能で、差し替え後は結果見出しの件数要素（`tabindex="-1"`）へフォーカスが復元される

### Story 3.3: 条件の保存・再利用と重複通知

As a DMARU,
I want 絞り込み条件を保存して次回以降に再利用できる,
So that 同じ条件を毎回打ち直さずに済む。

**実装する要件:** FR-8 — UX-DR-9/12/31; AD-11

**Acceptance Criteria:**

**Given** 条件が入力済みで `sia:v1:screening:conditions` に既存の保存条件がある
**When** 「条件を保存」を押す
**Then** `{version:1,payload}` envelope で localStorage に保存され、保存済み条件のチップ（例 `短期割安` / `高ROE`）から再選択適用できる
**And** 同一条件の重複保存時は `同じ条件が保存されています。` を一度だけ告知し、保存自体は成功扱いとして上書き/保持の選択を出さない
**And** 読み出し時に型検証を行い、不正な値は既定値へフォールバックして画面が崩れない
**And** 「リセット」は条件を空に戻し、0件状態ではなく初期状態へ戻す

### Story 3.4: CSV エクスポート（全件・条件引継ぎ）

As a DMARU,
I want 絞り込み結果を CSV で取り出せる,
So that 表で見た内容をそのまま外部で集計できる。

**実装する要件:** FR-9 — UX-DR-18; NFR-7

**Acceptance Criteria:**

**Given** 現在の条件・並び順・ページ範囲がスクリーニング画面に表示されている
**When** CSV エクスポートを実行する
**Then** `GET /api/v1/screening/export` が UTF-8（BOM 付き）で、列見出しと行順が画面のテーブルと一致する**全件**をストリーム出力する
**And** 現在の条件・並び順が引き継がれ、ダウンロード後も画面の状態（ページ位置・ソート・選択）は変わらない
**And** 契約テストで列数・行順・文字コード（BOM）が検証され、Unit 軽量並列実行に含まれる
---

## Epic 4: バックテスト戦略検証

DMARU はバックテスト画面で期間・初期資金・売買ルールを設定して同期実行し、資産曲線・取引ログ・評価指標を同じ画面で読み、必要なら結果を CSV に出せる。設定は結果表示後も残り、失敗時はエラーと再試行が提供される。Epic 1 の shell を利用する。

### Story 4.1: バックテスト backend（同期実行・DB 永続化なし）

As a DMARU,
I want 指定した条件でバックテストを同期実行して結果を得られる,
So that 戦略の妥当性をその場で確認できる。

**実装する要件:** FR-10, FR-13 — AD-6; NFR-6

**Acceptance Criteria:**

**Given** 期間・初期資金・売買ルール（購入条件と売却条件）が入力されている
**When** `POST /api/v1/backtest/run` が呼ばれる
**Then** `app/services/backtest/` が同期で計算し、レスポンスは `app/schemas/backtest.py` の Pydanticモデル（資産曲線・取引ログ・評価指標）で返る
**And** 結果はレスポンスと画面のみで扱い、DB への永続化・Model / Repository / migration の追加は行わない（AD-6）
**And** 価格時系列は `OHLCVPoint` スキーマを再利用し、ORM を直接返さず既存 API 契約を破壊しない
**And** 必須パラメータ未入力では実行せず、HTTP 400 とエラー content を返す（UI 側は Story 4.2 でバリデーション表示）

### Story 4.2: 設定フォームとバリデーション

As a DMARU,
I want 期間・初期資金・ルールを同じ画面で設定し、入力漏れをその場で知りたい,
So that 誤った条件で計算を無駄に走らせない。

**実装する要件:** FR-10 — UX-DR-20/21/41; AD-11

**Acceptance Criteria:**

**Given** バックテスト画面を開いた直後
**When** 期間または初期資金を未入力のまま「実行」ボタンを押す
**Then** 未入力欄へフォーカスが戻り、`aria-invalid="true"` と `aria-describedby` で `必須項目です。` が関連付けられ、実行は開始されない
**And** 入力値は `sia:v1:backtest:conditions` に `{version:1,payload}` で保存され、結果表示後も設定フォームは消えずに残る
**And** 「計算中…」の間は実行ボタンが disabled になり、結果領域は高さ固定のスケルトン（`aria-busy="true"`）になる
**And** 設定変更はキーボードのみで完了し、360px / 1920px の両方で必須欄に到達できる

### Story 4.3: 資産曲線・取引ログ・評価指標の可視化

As a DMARU,
I want 資産曲線・取引ログ・主要指標を同じ画面で読める,
So that 下落区間と取引の対応を画面を行き来せずに確認できる。

**実装する要件:** FR-11 — UX-DR-17/36/45; AD-13

**Acceptance Criteria:**

**Given** バックテストが成功し結果フラグメントが返った
**When** 結果セクションが表示される
**Then** 資産曲線（Lightweight Charts）、取引ログ（日時/銘柄/売買区分/数量/価格、右寄せ等幅）、評価指標（シャープレシオ/最大ドローダウン/年間リターン）の3パネルが同じ画面に並ぶ
**And** 画面へフォーカスが復元され（`tabindex="-1"` の結果見出し、`htmx:afterSwap`）、設定は残ったまま条件が保存される
**And** 1200px 以上では設定と結果が左右に並び、768–1199px では上下に並ぶ（UX-DR-17/45）
**And** 数値は `—` / 固定小数 / 右寄せの規則を守り、取引ログの省略や `0` での埋め合わせは行わない

### Story 4.4: 失敗・ゼロ取引・CSV の状態対応

As a DMARU,
I want 計算失敗や取引なしのときも状況を理解し、成功時は結果を書き出したい,
So that 一向に理由が分からない画面に直面しない。

**実装する要件:** FR-11 — UX-DR-18/22/23/39

**Acceptance Criteria:**

**Given** 計算が失敗した、または取引が1件も発生しなかった
**When** 結果領域を描画する
**Then** 失敗時は `role="alert"` のエラーフラグメント（code/message/request_id と「再試行」）が表示され、設定は保持される
**And** 取引0件では3パネル構成を維持し、ログに `取引はありません。`、指標に `—` を表示する（`0` で埋めない）
**And** 成功時に CSV エクスポートを実行すると、UTF-8（BOM 付き）で現在の条件・並び順を引き継いだ取引ログが出力され、画面状態は変わらない
**And** 失敗時の状態変化のみ `aria-live="polite"` / `role="alert"` で告知され、tick ごとの読み上げは行わない
---

## Epic 5: 横断的品質と契約ガード

全画面に対して a11y（UJ 完結・focus 復元・ARIA・コントラスト）、API 契約非破壊（contract test）、性能測定条件（未計測 baseline の確立）、軽量 unit 並列導線の維持を単独の成果として検証・整備する。各 Epic の受入条件にも同じ基準を埋め込み、ここで最終ゲートをかける。

### Story 5.1: レイヤー依存順と API 契約ガードの自動化

As a 開発者,
I want 全 API の契約を Pydantic スキーマと contract test で固定し、レイヤー逸脱を検出できる,
So that 新しい画面実装が既存クライアントや設計規約を壊さない。

**実装する要件:** FR-12, FR-13, FR-14 — NFR-6/10; AD-1/4

**Acceptance Criteria:**

**Given** 既存 `/api/v1/*` レスポンス形状と新規エンドポイントが存在する
**When** `tests/unit/` を軽量実行する
**Then** TestClient + service mock の contract test が全契約エンドポイントを検証し、golden schema に対して「欠落・型変更は fail、余分なキーは permit」で判定する
**And** ORM レスポンスモデルを直接返すエンドポイントが0件で、Services の `AsyncSession` / `select()` 直接アクセスと API の Repository 直接呼び出しが修正対象ファイル内で解消される
**And** `SimpleNamespace` スタブの直接呼び出しや OpenAPI スナップショットのみが契約テストの代替とみなされず、Unit 軽量並列実行（`tests/unit/`）に含まれる

### Story 5.2: クライアント共通の a11y 基盤と focus 復元

As a DMARU,
I want 全画面でキーボードのみの操作と差し替え後の確実なフォーカス復元が保証される,
So that UJ-1〜UJ-4 をマウスなしで最後まで完了できる。

**実装する要件:** FR-3b — UX-DR-35〜37/40; AD-7

**Acceptance Criteria:**

**Given** 4画面すべてのフラグメントが実装済み
**When** キーボード（`Tab` / `Shift+Tab` / `Enter` / `Space` / `Arrow*` / `Esc`）のみで操作する
**Then** Tab 順序は常に DOM 順（左ナビ→ヘッダ→本文→表→フッタ）で、CSS による視覚順序の入れ替えがない
**And** `htmx:afterSwap` 後に各 fragment の定められた focus 権限者（トリガ完了=ステータスバッジ／部分失敗=error-banner／結果切替=件数見出し／時間足切替=新規選択タブ／バックテスト完了=結果見出し）へ `.focus()` が呼ばれ、`body` にフォーカスが飛ばない
**And** hover で見える情報（ツールチップ・行アクション・チャート値）は focus でも同一内容で表示され、meta/マウス専用の操作は存在しない
**And** 360px の横スクロール表領域は `role="region"` + `tabindex="0"` + `aria-label` を持ち、Tab 1回で次のランドマークへ抜けられる

### Story 5.3:  コントラストと ARIA の受入検証

As a DMARU,
I want 色彩や状態表現が WCAG 2.1 AA を満たしていることを確認したい,
So that 色覚特性や低視力でも数値を誤読せずに使える。

**実装する要件:** FR-3b — UX-DR-38/39/41; NFR-4/5

**Acceptance Criteria:**

**Given** `DESIGN.md` の色トークンが適用済み
**When** 自動または手動で各画面の配色を検証する
**Then** 本文コントラスト 4.5:1 以上、大文字 3:1 以上を満たし、nav 面の active/focus `#B9D6F2`（10.41:1）、入力枠 `border-strong #7A8698`（3.26–3.69:1）、塗り上 focus `#FFFFFF`（6.76:1）が実測で確認できる
**And** 状態（上昇／下落／据え置き／未開始）は色に加えて符号・テキスト・アイコンで示され、色だけでの判断が不要
**And** `aria-sort` が実値を更新し、`aria-live="polite"` は状態変化のみ、`role="alert"`（assertive）はエラー専用の別チャンネルとして機能する
**And** チャート canvas に `tabindex="0"` + `role="img"` + `aria-label` と `<caption>` 付き代替テーブルが全画面で存在する

### Story 5.4: 性能測定の baseline 確立と軽量テスト導線の維持

As a 開発者,
I want 性能目標の現状値（未計測）を初回計測で確立し、軽量テスト導線を維持したい,
So that 改善が数値で証明でき、反復が遅くならない。

**実装する要件:** FR-14 — NFR-1〜3/10; AD-6 (30s polling); SM-C1

**Acceptance Criteria:**

**Given** PRD §7 の測定条件（Chrome 最新・50保有銘柄・1,000行・3回計測 p95）が定義済み
**When** 改革後の各画面を計測する
**Then** 初期表示3秒（SM-2）・操作200ms（SM-3）・チャート1秒（SM-4）の実測値が記録され、未達の場合は PM 承認（OQ-7）を経て緩和するか改善する
**And** 性能目標を上げるためのレスポンス項目削減（SM-C1）が行われず、画面要件（FR-1〜11）を満たす範囲で最適化される
**And** `poetry run pytest -o addopts="" tests/unit/` の軽量並列実行が維持され、`--cov` / `-n auto` 既定 addopts 下でも E2E（実 API・実 DB）が unit 実行を遅延させない
**And** マルチワーカー化・WebSocket/SSE は Deferred のまま、v1 は uvicorn 1ワーカー・リポジトリルート起動・30秒ポーリングを維持する