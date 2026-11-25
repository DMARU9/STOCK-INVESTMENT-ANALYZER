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
