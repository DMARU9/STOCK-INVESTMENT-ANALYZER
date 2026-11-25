# Deferred Work

Story 1.1 のレビューで、今回の変更範囲外として記録した項目。

- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: ヘッダ鮮度がレンダー時刻のプレースホルダで、実データの最終成功時刻と区別できない
  evidence: `app/api/pages.py:26` が `datetime.now()` を渡す。Story 1.1 にはデータソースがなく、実際の最終成功時刻の契約は後続ストーリー（ダッシュボード描画／手動トリガ）で導入される。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: スキップリンク（WCAG 2.4.1）が base.html に無い
  evidence: `app/templates/base.html` に `skip-to-content` が無く、キーボード利用者は `<main>` までナビ4項目を Tab する必要がある。Spec のスコープはシェル構造とトークンで、skip link の受入条件も定義されていない。実装は小さいが Story 1.1 の intent 外。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: 数値描画の共通 Jinja ヘルパーが無く、テストも inline テンプレートで右寄せ等を検証していない
  evidence: `tests/unit/api/pages/test_shell.py:137-151` がテスト内で `.num` を描画。共通マクロ／ helper はウィジェット実装後に必要になるため後続 Story で導入する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: TestClient を通さない contract test で Pydantic response_model の検証をすり抜ける可能性
  evidence: `tests/unit/api/v1/test_latest_stocks.py` は endpoint 関数を直接呼び、戻り値の identity のみ検証。ルート登録では `LatestStockResponse` を確認済みだが、完全な TestClient 契約テストには service/DB のモック整備が必要。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: `/stocks/{code}` が任意のコードを同じ内容で 200 を返す
  evidence: `app/api/pages.py:44-47` は `code` を未使用。Spec はスケルトンページのみを要求し、コード別のタイトル／データは後続 Story 2.1 の検索・詳細実装で扱う。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: CDN のみで E2E 用の vendored アセットが無い
  evidence: Architecture は E2E 用の `app/static/vendor/` を求めるが、Story 1.1 の E2E はブラウザで CDN をロードしない。Story 5.4 のパフォーマンス／テスト基盤で対応する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: DESIGN.md のコンポーネントトークンの多くが app.css に未定義
  evidence: トークンは色・タイポグラフィ・スペーシング・角丸・主要コンポーネント（widget-card 等）を含む。Story 1.1 の受入条件は基本トークンのみで、各コンポーネントは使用する Story（1.4〜4.4）で定義する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: app.js が同期ロードで Alpine の `alpine:init` に登録できない
  evidence: `app/templates/base.html:50` が `/static/js/app.js` を同期ロードし、Alpine は defer。空のプレースホルダなので現時点では作用しないが、後続 Story で init コードを入れる際に defer 属性の付与が必要。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-1-screen-shell.md`
  summary: E2E が非 200 の GET を黙って無視し、複数銘柄の検証が `>1` と弱い
  evidence: `tests/e2e/test_refresh_and_get_latest_stock_e2e.py:82-91`。setup で5銘柄投入するが、response.status_code == 200 のものだけを数える。E2E は実 API を使用し CI の unit スイートでは実行されないため、後続の E2E 安定化タスクで対応する。

## Story 1.2

- source_spec: `_bmad-output/implementation-artifacts/spec-1-2-fragment-json-error-contract.md`
  summary: htmx 2.x の 4xx/5xx responseHandling、認証ヘッダ注入、フラグメント差し替え後の focus 復元が未配線
  evidence: `app/static/js/app.js` と `app/templates/base.html` に hx-* 属性／JS hook が無い。Story 1.2 はサーバ側エラー契約のみが目的で、実際のウィジェット配線は Story 1.4 以降で行う。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-2-fragment-json-error-contract.md`
  summary: root_path 配下で `/fragments/*` 判定が壊れる／retry_url が query を落とす
  evidence: `_get_request_path()` が `request.url.path` を使用。本プロジェクトのデプロイ前提は repo-root 起動で root_path は空。query 依存のフラグメントも現状なし。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-2-fragment-json-error-contract.md`
  summary: request_id の共有が real Request 経由で未検証
  evidence: live probe で 401 に id を確認済み。handler 直接テストで helper を検証しており、追加の real-request テストの価値は低い。

## Story 1.3

- source_spec: `_bmad-output/implementation-artifacts/spec-1-3-portfolio-backend.md`
  summary: N+1 価格参照（銘柄ごとに 1 SELECT）が 3 秒目標に対して未計測
  evidence: `PortfolioRepository.list_by_account()` が行ごとに `get_latest_stock_by_symbol()` を呼ぶ。バッチ `WHERE symbol IN (...)` は新しい Repository 契約とベンチマークが必要で、Story 1.4 の描画計測後に判断する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-3-portfolio-backend.md`
  summary: `(account_id, symbol)` 重複行の除外シンボル／警告 affected に同じ銘柄が複数回入り得る
  evidence: spec Implementation Notes は重複行の合算を明記するが、警告リストの重複排除ルールは未定義。v1 の集計ルールを変えるため次ストーリーで契约化する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-3-portfolio-backend.md`
  summary: `computed_at` に注入可能なクロックがなく、JSON とフラグメントが同一時刻を共有する保証が無い
  evidence: Service は `datetime.now(timezone.utc)` を直接使用。Story 1.4 でフラグメントが `valuation` を共有する際の contractual な時刻扱いを決める。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-3-portfolio-backend.md`
  summary: 不正な価格文字列が `Decimal(str(...))` で失敗し、部分データが 500 になり得る
  evidence: `stocks_1d.close` は `nullable=False` の Numeric で、現在の ingestion 経路では不正文字列は入らない。データ整合性境界のルールは spec 外。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-3-portfolio-backend.md`
  summary: クリーン環境で spec 記載の検証コマンドが `SettingsValidationError` になる
  evidence: `tests/conftest.py` が `app.main` を import する時点で env が必要。`AGENTS.md` と過去 Story と同様にテスト実行時に env を与える運用で統一し、Story 固有の fixture は追加しない。

## Story 1.4

- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: 指数／ニュースの常時失敗がヘッダ鮮度の成功的信号を汚染する
  evidence: 決定 A で未接続ウィジェットは毎回 `mark_failure()` を呼ぶため、成功した評価額・保有があるのに「最終成功」と表示され得る。実データ接続時にウィジェット単位の成否を分ける必要がある。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: 鮮度ストアがプロセス全局で、アカウント間・ワーカー間で状態が混在する
  evidence: `_dashboard_freshness` は process singleton。真の「最後の成功時刻」は永続データ源が必要だが、spec は新規 DB／データ源を禁止している。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: ヘッダ時刻が UTC のままタイムゾーン表記なしで「現在」と表示される
  evidence: `computed_at` と `freshness` は UTC、valuation は「UTC」と明示するがヘッダはローカル表記。全体のタイムゾーン契約判断が必要。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: network error（status 0）時に共有エラーフラグメントへ差し替わらず骨格が残る
  evidence: `hx-on::before-swap` は `xhr.status >= 400` のみ。htmx `responseError` の扱いは Story 1.2 の全画面共通エラー契約に属する。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: 評価額／保有 Service の例外時に `mark_failure()` されず鮮度が更新されない
  evidence: フラグメントが共有ハンドラへ例外を投げる経路で store を更新しない。全フラグメント共通の成否ラッパーが必要。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-4-dashboard-rendering.md`
  summary: skip-to-content リンクと共通数値フォーマッタが未実装
  evidence: Story 1.1 の deferred-work に記録済み。Story 1.4 のintent外のため委ねる。

## Story 1.5

- source_spec: `_bmad-output/implementation-artifacts/spec-1-5-manual-trigger.md`
  summary: JS 状態機械の実 DOM 実行テスト（Node/jsdom）が未導入
  evidence: 文字列アサーション＋`node --check`＋手動ブラウザ確認のみ。CI に Node/jsdom を追加すると新規ツール依存が増えるため、最終検証 agent の Node プローブで代替。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-5-manual-trigger.md`
  summary: 成功時の widget 再取得が htmx.ajax と load trigger の両方から走り得る
  evidence: 観測上の二重取得は CLS 0／Story 1.4 の計測を壊さないが、正式な排他制御は未設計。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-5-manual-trigger.md`
  summary: 360px ヘッダの実寸レイアウト検証が自動化されていない
  evidence: CSS に media query を追加済みだが、実ブラウザでの寸法計測は Story 1.4 の手動計測に委ねる。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-5-manual-trigger.md`
  summary: `refreshWidgets()` の完了で `settled` が増加するだけで再描画時に `aria-busy` が再設定されない
  evidence: 初期4 widget の解除契約は維持。複数回の同期に伴う再 busy 表示は未対応。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-6-widget-customization.md`
  summary: htmx フラグメント差し替えと実 DOM 移動が同時に走った場合のノード割り当ては未検証
  evidence: `dashboard.js` の `applyDomOrder()` は `[data-widget-container]` 配下の `[data-widget-id]` ノードを `appendChild()` で並べ替える（CSS order 不使用）。Node プローブは静的 DOM スタブで `hx-get` 属性とフォーカス維持を検証済みだが、`htmx:afterSwap` が widget 本体を差し替える瞬間に `applyDomOrder()` が走ると、古いノード参照を掴む可能性がある。実ブラウザ／jsdom での swap 競合シナリオの再現テストは未導入。

## Story 1.6 (追加)

- source_spec: `_bmad-output/implementation-artifacts/spec-1-6-widget-customization.md`
  summary: htmx のフラグメント swap と実 DOM 移動の同時発生シナリオが未検証
  evidence: Node プローブは静的スタブで `hx-get` 属性とノード同一性のみを検証。`htmx:afterSwap` が widget 本体を差し替える瞬間のノード解決は実ブラウザ／jsdom で要検証。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-6-widget-customization.md`
  summary: 360px 実寸レイアウトと prefers-reduced-motion の実適用確認が自動化されていない
  evidence: CSS は存在するがcomputed style の自動化テストは未導入。Story 1.4/1.5 と同じく実ブラウザ手動確認に委ねる。
- source_spec: `_bmad-output/implementation-artifacts/spec-1-6-widget-customization.md`
  summary: 他画面ヘッダの trigger 非表示が full page reload を跨いでいない場合の即時反映は未検証
  evidence: `alpine:init` で `readEnvelope()` を読むため新規ページ遷移では復元されるが、SPA ルーティングは v1 外のため50x 画面内遷移は対象外。
