# Epic 1 Context: ダッシュボードと画面基盤

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

最初の画面で評価額・保有・主要指数・最新ニュースを3秒以内に把握し、ウィジェットを並べ替え、データ同期の開始と完了を確認できるようにする。併せて左固定ナビ・画面内ヘッダ・デザイントークンと、全画面が従う通信／エラー／a11y 規約を確立し、以降の Epic の土台とする。

## Stories

- Story 1.1: 画面シェルとデザイントークンの確立
- Story 1.2: フラグメント／JSON の二経路と共通エラー contract
- Story 1.3: ポートフォリオ backend（評価額の単一オーナー）
- Story 1.4: ダッシュボード描画と3秒目標
- Story 1.5: 手動データ取得とクライアント側ジョブ状態
- Story 1.6: ウィジェット表示・並びのカスタマイズ

## Requirements & Constraints

- 主要パーツ初期描画3秒以内（Chrome 最新・保有50件・価格1,000行・3回計測 p95）。現状未計測、初回実装で baseline 確立、緩和には承認が必要。
- 保有0件は空状態を明示し `0円` で埋めない。指数／ニュース失敗は失敗ウィジェットのみ差し替え、他は通常描画（部分失敗耐性）。ヘッダ鮮度は `15:42 現在`、失敗中は最終成功時刻。
- WCAG 2.1 AA（本文4.5:1／大文字3:1）・360〜1920px・キーボード完結。
- API 契約非破壊（追加可・削除／型変更不可）、新規エンドポイントは Pydantic `response_model` 必須、ORM 直接返却禁止。一覧は `{"items","total","limit","offset","next_cursor"}` と `MAX_PAGE_SIZE=100` に統一。
- 日時 ISO-8601、通貨は円・整数（`Decimal`/`ROUND_HALF_UP`）、数値は等幅右寄せ固定小数、欠損は `—`。
- localStorage は登録制キー `sia:v1:<screen>:<purpose>` ＋ `{version:1,payload}`。型検証し不正値は既定値へフォールバック。
- 既存 JWT/bcrypt は変更せず JSON／フラグメント双方に適用。認証・設定画面は対象外。
- 軽量 unit 並列維持、API 契約テストとフラグメントエラー契約テストを unit に含む。E2E は実 API・実 DB。スキーマ変更は Alembic 経由のみ。
- 対象外: データ取得効率化、クライアントログ、全体一括是正、converter/fetcher/saver/parser の共通化。

## Technical Decisions

- サーバ描画 Jinja2 ＋ htmx 2.0.11 ＋ Alpine.js 3.17.5 ＋ Bootstrap 5.3.9。SPA・別オリジン禁止。CDN はバージョン固定＋SRI、E2E は `app/static/vendor/` に vendoring。
- 依存は Presentation→API→Schemas→Services→Repositories→Models の一方向。SQL/`AsyncSession`/commit は Repository のみ、Service は直接触れず API は Repository を直接呼ばない。是正は対象ファイルに限定。
- 通信は `/fragments/<screen>/<part>`（専用ルーター集約、`text/html`、JWT 適用、response_model 対象外）と `/api/v1/*`（response_model 必須）の2経路のみ。旧 `/views/*`・admin batch のルート／テンプレート／JS は削除し 404。
- 評価額は `PortfolioValuationService.calculate()` が唯一のオーナー: `Decimal(str(price))*qty` を銘柄ごと `ROUND_HALF_UP` scale=0 で丸めて合計し `PortfolioValuation` スキーマで共有。価格未取得は HTTP 200 ＋ 構造化警告（code/message/affected）で通知し除外。既存 `AccountPortfolios` ORM をデータ源に Repository→Service→Schema→`/api/v1/portfolio` を新規追加。
- 契約ガードは Pydantic ＋ contract test（TestClient ＋ service mock）。欠落・型変更 fail、余分なキー permit。OpenAPI スナップショット単独に依存しない。
- フラグメントエラーは共有 `partials/error.html`（`role="alert"`、code/message/request_id、再試行1つ）。JSON envelope は `/api/v1/*` 専用、ジョブスキーマ残骸は削除。
- 手動トリガはクライアント側状態機械: `hx-indicator` で即「取得中…」、結果フラグメントで完了／失敗、`hx-trigger="every 30s"` 固定（WS/SSE なし、完了で停止、サーバ永続化なし）。
- ウィジェット状態は Alpine ＋ `sia:v1:dashboard:widgets`。JS は画面別配置、共通ファイルはブートストラップのみ。起動は uvicorn 1 ワーカー・ルートから（cwd 相対）。

## UX & Interaction Patterns

- 216px 左固定ナビ（4画面常時表示、現在地は細線＋太字で色だけに依存しない、focus `#B9D6F2`）＋56px 画面内ヘッダ。ライト単一テーマ、Bootstrap 既定を継承し差分のみ上書き。
- 読み込み中は想定行数分の高さ固定ノーシフト骨格（`aria-busy="true"`、静止／ゆっくり点滅）。
- 状態は色に加えテキスト／記号を併記（未開始→取得中…→取得完了 HH:MM／取得失敗、上下も符号）。数値は等幅右寄せ固定小数、欠損 `—`。
- キーボード主経路（Tab/Shift+Tab/Enter/Space/矢印/Esc）、Tab 順は DOM 順。差し替え後は権限者1つへ復元（`tabindex="-1"` ＋ `htmx:afterSwap` で `.focus()`）: トリガ完了→ステータスバッジ、部分失敗→失敗ウィジェットのエラーバナー。hover 情報は focus でも同等。
- 並び替えは Space で掴み矢印で移動、Enter 確定、Esc 取消。完了時「評価額を2番目に移動しました」を `aria-live="polite"` で1回告知。polite は状態変化のみ、tick 毎に使わない。エラーは `role="alert"` の別チャンネル。
- 文言は日本語短文で数値・時刻を主語近くに、助言・感嘆禁止。360–767px はナビ横並び、768–1199px は2カラム、1200–1920px は3カラム。保存値は viewport 非依存。表は横スクロール＋固定列と折り返し領域に `role="region"`＋`tabindex="0"`。
- 中核フロー「朝の確認」: 開く→3秒で骨格のまま揃う→ニュースのみ失敗→取得ボタン Enter→即「取得中…」→30秒ポーリング→「取得完了 HH:MM」と差し替え→フォーカス復元。失敗なら同所に「再試行」が残り入力・並び順を保持。

## Cross-Story Dependencies

- 1.1 のシェル／トークンが 1.4/1.5/1.6 と Epic 2/3/4 の基盤。1.2 の二経路・エラー契約を 1.4 の部分失敗、1.5 の `refresh-status`、他 Epic のフラグメントが利用。
- 1.3 の backend／評価額スキーマが 1.4 へ供給。1.5 は 1.2・1.1 に、1.6 は 1.1 の localStorage 規約に依存。
- 指数／ニュースと状態表示は30秒ポーリング固定（リアルタイムは v2）。取得効率化は対象外のため3秒目標は既存処理上で達成。
- Epic 5 が a11y・契約非破壊・性能 baseline・軽量 unit の最終ゲートを担う。
