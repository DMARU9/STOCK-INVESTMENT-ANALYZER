---
name: 'STOCK-INVESTMENT-ANALYZER 大幅改革'
type: architecture-spine
purpose: build-substrate
altitude: feature
paradigm: 'Layered Architecture + Hypermedia-driven UI (htmx fragments)'
scope: '4画面フロント（ダッシュボード／銘柄詳細／スクリーニング／バックテスト結果）と、それを支える API・Services・Repositories の改革'
status: final
created: '2026-11-24'
updated: '2026-11-24'
binds: ['FR-1', 'FR-2', 'FR-3', 'FR-3a', 'FR-3b', 'FR-4', 'FR-5', 'FR-6', 'FR-7', 'FR-8', 'FR-9', 'FR-10', 'FR-11', 'FR-12', 'FR-13', 'FR-14', 'OQ-1', 'OQ-2', 'OQ-3', 'OQ-5', 'OQ-6', 'OQ-7', 'OQ-8', 'SM-2', 'SM-3', 'SM-4']
sources: ['_bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md', '_bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/addendum.md']
companions: []
---

# Architecture Spine — STOCK-INVESTMENT-ANALYZER 大幅改革

## Design Paradigm

**Layered Architecture + Hypermedia-driven UI.** 既存のレイヤー依存順（Presentation → API → Schemas → Services → Repositories → Models）を不変条件として維持し、UI は FastAPI が直接配信する HTML に htmx 2.0.11 と Alpine.js 3.17.5 を載せる「サーバ描画 + フラグメント部分更新」方式を採る。SPA や別オリジンは使わない（CORS 既存設定は変更しない）。チャートは Lightweight Charts 5.3.0 をブラウザ側で使い、データは自前 API から JSON で受け取る。

## Invariants & Rules

### AD-1 — 依存方向は一方向、Repository が SQL を独占する [ADOPTED]

- **Binds:** all; FR-12
- **Prevents:** Service が AsyncSession / ORM `select()` を直接触る、API が Repository を直接呼ぶ、という現在の逸脱（`app/services/screening/screening_service.py:19-32`、`app/api/v1/auth.py:23-24` 等）が新規コードでも再生産されること。
- **Rule:** Presentation(templates/*.html + static/*.js) → API(v1 ルーター) → Schemas(Pydantic) → Services → Repositories → Models の順にのみ依存する。SQL / `AsyncSession` / `session.commit()` は Repositories にのみ置く。Services は Repository インターフェース経由でデータを扱い、API は Schema と Services 経由で応答を組み立てる。ORM モデルをレスポンスで直接返さない。是正対象は UJ 直結の修正ファイルに限定し、全コードベースの一括改修はしない。

```mermaid
graph LR
  P[Presentation<br/>templates + static] --> A[API<br/>v1 routers]
  A --> S[Schemas<br/>Pydantic]
  S --> SV[Services]
  SV --> R[Repositories<br/>SQL/AsyncSession]
  R --> M[Models]
```

### AD-2 — UI はサーバ描画 + htmx フラグメント、Alpine は状態のみ [ADOPTED]

- **Binds:** FR-1〜FR-11, FR-3a, FR-3b, OQ-1
- **Prevents:** 4画面がそれぞれ別の状態管理／通信方式を持ち、画面間で挙動が diverge すること。SPA 用の新規ビルドパイプラインや別オリジン展開が持ち込まれること。
- **Rule:** 画面は Jinja2 テンプレートが初期 HTML を描画し、一覧・フィルタ・タブ切替・手動トリガの部分更新は htmx がサーバの HTML フラグメントを `hx-get`/`hx-swap` で差し替える。Alpine.js はウィジェットの表示／並び（FR-3a）やモーダル開閉など DOM ローカル状態に限定し、API 呼び出しには使わない（通信は htmx に集約）。通信経路は二つだけ: HTML フラグメントは `/fragments/<screen>/<part>`（専用ルーター、`text/html`、AD-1 の Services チェーンを経由）、JSON は `/api/v1/*`。フラグメントは HTML を返すため `response_model` の対象外とし、JSON を `<script>` 等で埋め込まない。チャートデータは Lightweight Charts が `/api/v1/stock_price` の JSON（response_model 付き）のみから取得する。既存 `POST /views/refresh-latest-stocks` は段階移行で `/fragments/dashboard/refresh-status` に統一し、旧パスは廃止する。

### AD-3 — 画面は「完全モダナイズ」、テンプレートは置換する [ADOPTED]

- **Binds:** FR-3a, FR-3b, OQ-5
- **Prevents:** 旧 `app/templates/admin/batch_trigger.html` と新ダッシュボードが並存し、手動トリガの実装が二重化してどちらが正か分からなくなること。
- **Rule:** `app/templates/admin/batch_trigger.html` と `app/static/js/batch_trigger.js` は新ダッシュボードのテンプレート／スクリプトに置換し、旧ファイルは削除する（機能は新しい手動トリガ UI が FR-3 として継承）。`GET /admin/batch`（`app/api/admin/batch.py`）とその `app/main.py` 登録も削除し、旧ルートを残さない（テンプレート削除後の runtime 500 を防ぐ）。静的アセットは `app/static/` 配下に留め、現在の cwd 相対マウント（`app/main.py:124`）を維持する。サーバーはリポジトリルートから起動すること（静的・テンプレート双方が cwd 相対）。

### AD-4 — API 契約は contract test でガードする [ADOPTED]

- **Binds:** FR-13, FR-14, OQ-6
- **Prevents:** 「レスポンス項目追加は可・削除／型変更は不可」という PRD §4.7 の判定が口約束になり、New画面のために既存クライアントが壊れること。
- **Rule:** 既存 `/api/v1/*` レスポンス形状を Pydantic スキーマで固定し、pytest の contract test（**TestClient + service mock** で HTTP レスポンスを検証するテスト）を追加して unit スイートに含める。判定は golden schema に対して「欠落・型変更は fail、余分なキーは permit」（追加は許可）、完全一致テストで過剰禁止しない。OpenAPI JSON スナップショットだけに依存しない。新規エンドポイントも response_model を必須とし、ORM から直接組み立てない。既存 E2E の緩い検証（`"status" in result or ...`）や `SimpleNamespace` スタブによる直接呼び出しは契約テストの代替とみなさない。

### AD-5 — 一覧と集計は SQL 側で絞り、ページネーションを必須化する [ADOPTED]

- **Binds:** FR-7, FR-14
- **Prevents:** 現在の screening（repo.list() の既定 limit=100 で取得後に Python で年フィルタ）による暗黙の件数切り詰めが、新しいスクリーニング画面でも再生産されること。10,000 行の価格レスポンスのような無制限返却が 200ms 目標を潰すこと。
- **Rule:** 年フィルタ・条件絞り・ソートは Repository のクエリ（SQL / ORM 式）側で行い、Python 側の後フィルタリングを禁止する。v1 は offset 方式に固定し、`limit` / `offset` を一覧 API の必須クエリパラメータとする（cursor は Deferred）。外部 envelope は Convention「Pagination envelope」に従う。価格時系列にも上限を設ける。HTMX の部分更新ではページネーション状態を URL クエリに保持し、画面リロードで復元できるようにする。

### AD-6 — バックテストは同期実行、条件は localStorage [ADOPTED]

- **Binds:** FR-8, FR-10, FR-11, OQ-2, OQ-3, OQ-8
- **Prevents:** 内部ツール用にジョブキュー／DB 設定テーブルという新規インフラを持ち込み、実装コストが PRD の主眼（画面とバックエンド処理）を逸脱すること。未決定のせいで Stories が停止すること。
- **Rule:** バックテストは htmx リクエストで同期実行し、完了レスポンスを結果フラグメントとして描画する（非同期ジョブは v2 Deferred）。結果はレスポンスと画面のみで扱い、DB への永続化は行わない（Model / Repository / migration を追加しない。必要になった時点で v2 の新規 AD として設計する）。スクリーニング条件下はブラウザの localStorage（AD-11 のキー）に保存し、ログイン状態に依存させない（DB 保存は v2 Deferred）。両方式が OQ-8 の停止条件を解除する確定値である。

### AD-7 — 横断的品質は全フラグメントに適用する [ADOPTED]

- **Binds:** FR-3b, FR-5, FR-9, SM-7〜9
- **Prevents:** a11y / レスポンシブが「初期 HTML だけ確認すればよい」と解釈され、htmx で差し替えた部分がキーボード操作不能・低コントラストのままになること。canvas のチャートが HTML 規約の対象外としてキーボード等価を欠くこと。
- **Rule:** 全 HTML フラグメントで、インタラクティブ要素はキーボードで到達・操作可能、状態は色だけでなく文字／アイコンでも表現、ソート見出しは `aria-sort` を付与、データ表の数値は等幅右寄せ固定小数、フォーカス順序は DOM 順。htmx 差し替え後もフォーカスが消えないように `hx-swap-oob` または明示的 focus 復元を使う。チャート（canvas）はキーボード移動できるクロスヘア／ツールチップと、系列値のテキスト代替（`<table>` または同等の DOM）を提供する（AD-13）。CSV は UTF-8 BOM 付き、絞り込み条件を同一にした**全結果**を bounded な別エンドポイントでストリーム出力し、現在ページとは切り離す（FR-9 の「列と行数が一致」は全件で担保、契約テストで確認）。一部更新でも 360px / 1920px のレイアウトを満たす。

### AD-8 — ポートフォリオは新規 backend スタックを v1 で追加する

- **Binds:** FR-1, FR-13
- **Prevents:** 既存 ORM（`AccountPortfolios`）だけを画面から直接読み、AD-1 のレイヤー規約を最初から破くこと。
- **Rule:** `app/models/account/` の既存 ORM をデータ源として、`app/repositories/account/portfolio_repository.py` → `app/services/portfolio/` → `app/schemas/portfolio.py` → `/api/v1/portfolio` を v1 で新規追加する。評価額の計算は AD-10 の単一オーナーに従う。現在値未取得銘柄は AD-10 の警告契約で通知する。

### AD-9 — フラグメントの単一ルート名前空間 [ADOPTED]

- **Binds:** FR-1〜FR-11, FR-12, FR-14
- **Prevents:** 2 つの dev が `/api/v1/<resource>/fragments/*` と `/fragments/*` を別々に作り、同じ partial に 2 URL が生まれて相互に `hx-get` が 404 になること。fragment 側だけ認証が外れること。
- **Rule:** フラグメントは `app/api/fragments/` の専用ルーターにのみ置き、`/fragments/<screen>/<part>` 単一プレフィクスで `app/main.py` に 1 回だけ登録する（JSON API の `/api/v1/*` とは別名前空間）。リソースルーター（`/api/v1/*`）の中に fragment エンドポイントを定義することを禁止する。全フラグメントに既存 JWT 認証依存を適用し、`text/html` を返す（AD-2）。既存 `POST /views/refresh-latest-stocks` は `/fragments/dashboard/refresh-status` に統一し、旧 admin router（`app/api/admin/batch.py`）の登録を `app/main.py` から削除して二重所有を解消する。

### AD-10 — 評価額は単一オーナーが計算する

- **Binds:** FR-1, FR-13, FR-14
- **Prevents:** ダッシュボードのサマリーと保有銘柄一覧フッターで金額が 1 円違う／float と int が混ざり、contract test がその差を「正」として固定してしまうこと。
- **Rule:** 領域唯一の実装先を `app/services/portfolio/valuation_service.py::PortfolioValuationService.calculate()` と指名する。他 Service・fragment・API は再計算せず、この結果を共有する。型は `Decimal(str(price)) * qty`、丸めは各銘柄を `ROUND_HALF_UP` の scale=0（円）に丸めてから合計する。単一スキーマ `PortfolioValuation {total_valuation: int, excluded_symbols: list[str], excluded_count: int, computed_at: datetime}` を `app/schemas/portfolio.py` に定義し、JSON API とフラグメントの両方が同じインスタンスを描画する。部分失敗（価格未取得）は HTTP 200 + 構造化警告（code, message, affected）とし、全体失敗時のみ AD-12 のエラー fragment とする。

### AD-11 — クライアント永続化は名前空間と versioned envelope を強制する [ADOPTED]

- **Binds:** FR-3a, FR-8
- **Prevents:** widget 順と screening 条件が同じ localStorage キーを書いて相互上書きし、Alpine 初期化が落ちること。1 ファイル `app.js` への集中によるマージ競合。
- **Rule:** localStorage キーは `sia:v1:<screen>:<purpose>` の登録制とし、v1 で使う 3 キーのみ明記: `sia:v1:dashboard:widgets`、`sia:v1:screening:conditions`、`sia:v1:backtest:conditions`。値は `{version: 1, payload: ...}` の versioned envelope 固定。読み出しは信頼できない入力として型検証し、不正時は既定値へフォールバックする。JS は画面ごと `app/static/js/<screen>.js` に置き、`app.js` は共通ブートストラップのみ（旧キーのマイグレーションは v1 では不要、キー新規のため）。

### AD-12 — フラグメントのエラーは共有 HTML テンプレートで返す

- **Binds:** FR-2, FR-3, FR-11, FR-13
- **Prevents:** グローバル例外ハンドラの JSON envelope（`{"error": ..., "meta": ...}`）が `hx-target` の div にそのまま挿入され、利用者にエラーが見えないこと。
- **Rule:** フラグメントは `AppException` / `HTTPException` を捕捉し、共有 `app/templates/partials/error.html`（code, message, request_id、`role="alert"`、アイコン付き）を `HTMLResponse` で適切な status と共に返す。JSON envelope ハンドラ（`app/exceptions/handlers.py`）は `/api/v1/*` 専用と明記する。`tests/unit/api/` に `HX-Request: true` を付けた fragment エラーの contract test（`text/html`・4xx/5xx・code/message 含有）を必須化する。ステータス管理: 既存 `/refresh-latest-stocks` は同期で `{"status":"completed"}` のみを返すため、v1 のジョブステータスは htmx の `hx-indicator`（送信中）＋完了/失敗フラグメント（結果）のクライアント側状態機械とし、Server 側の job 永続化はしない（AD-6 の同期実行を維持）。廃止済みジョブ機構の残骸 `app/schemas/batch.py` の `BatchJobStatusResponse` / `JobStatus` は削除し、新規コードからの参照を禁止する。

### AD-13 — チャート JSON は単一スキーマと単一アダプタに集約する

- **Binds:** FR-5, FR-6, FR-11
- **Prevents:** 既存の 2 つの価格スキーマ（`timestamp` vs `time`、`close` vs `adj_close`、JST datetime vs UNIX 秒）が画面ごとに解釈され、複数タイムフレーム切替で X 軸が位置ずれしたり未調整／調整後終値が混ざること。
- **Rule:** `app/schemas/chart.py::OHLCVPoint` を唯一のチャート契約とする。`time` は `date`（`YYYY-MM-DD` に serialization、UTC/JST 変換ルールは既存 price API の JST を維持）、`open/high/low/close/volume`、配列は昇順・重複なしを必須化。`adj_close` は `close` に正規化して単一系列とし、スキーマに生値を混在させない。Lightweight Charts の初期化は `app/static/js/chart.js` の 1 アダプタに集約し、画面固有 JS からの直接 `createChart` を禁止する。ツールチップはホバーとフォーカスの双方で表示し、キーボード操作を満たす（AD-7）。contract test にフィールド完全一致・昇順を追加する。

## Consistency Conventions

| Concern | Convention |
| --- | --- |
| Naming (entities, files, interfaces, events) | JSON ルーターは `app/api/v1/<resource>.py`、フラグメントは `app/api/fragments/<screen>.py`（AD-9）、リポジトリは `app/repositories/<domain>/<resource>_repository.py`、サービスは `app/services/<domain>/`、スキーマは `app/schemas/<resource>.py`。フラグメント用テンプレートは `app/templates/partials/<screen>_<part>.html`、エラーは `partials/error.html`、ページャは `partials/pager.html`。 |
| Data & formats (ids, dates, error shapes, envelopes) | API はすべて Pydantic response_model（フラグメントは HTML のため対象外、AD-2）。日時は ISO-8601。通貨は円・整数（`Decimal`/`ROUND_HALF_UP`、AD-10）。数値は固定小数・右寄せ。部分失敗は HTTP 200 + 構造化警告、完全失敗は JSON は envelope／fragment は `partials/error.html`（AD-12）。チャート JSON は `OHLCVPoint` のみ（AD-13）。 |
| Pagination envelope | 一覧の外部 shape は常に `{"items": T[], "total": int \| None, "limit": int, "offset": int \| None, "next_cursor": str \| None}`（内部は offset、cursor は Deferred）。上限は `get_settings().MAX_PAGE_SIZE = 100` に一本化。リポジトリのページングメソッド名は `*_page(...)` で `(rows, total)` を返す。結果件数（FR-7）は `total` を表示する。共通 `partials/pager.html` を使う。 |
| Client persistence namespace | localStorage キーと envelope は AD-11 に従う（3 キーのみ登録制・version 1）。 |
| State & cross-cutting (mutation, errors, logging, config, auth) | 状態変更は Repository 経由のみ（AD-1）。画面ローカル状態は Alpine（`x-data`）、通信状態は htmx 属性、永続化は AD-11。設定は既存 `get_settings()` を延長。**JSON API とフラグメントの双方に既存 JWT 認証依存を適用する**。ログは既存構成を延長し、新しいログ基盤を作らない（クライアントログは v1 外）。 |
| Testing | API 契約テストとフラグメントのエラー契約テストは `tests/unit/api/` に追加し、unit 軽量実行（`tests/unit/` の並列実行）に含める。E2E は実 API・実 DB の既存制約を維持。性能は PRD §7 の測定条件（未計測 baseline・p95・3回計測）で初回計測し、SM-2/3/4 を検証する。 |
| UX patterns (from PRD A.6) | 結果件数をライブ表示し、読込中はレイアウトシフトしないスケルトン（形同じ・静止）、データ freshness タイムスタンプ、状態は色＋文字/アイコン、aria-sort、`aria-live="polite"` は状態変化のみ通知（毎 tick は通知しない）。 |
| Accessibility acceptance | WCAG 2.1 AA、コントラスト 4.5:1（Large 3:1）、キーボードのみで UJ 完了、360px/1920px で主要操作到達（FR-3b、SM-7〜9）。チャートのツールチップもフォーカスで表示（AD-13）。 |

## Stack

Web 確認済み（2026-11-24）。PHP / Node のビルドパイプラインは導入しない。下表は `pyproject.toml` の宣言制約を基本とし、括号内に `poetry.lock` の解決バージョンを併記する（caret は下限であって pin ではない）。JS ライブラリは CDN をバージョン固定＋SRI で読み込む（下記「Frontend asset pinning」）。

| Name | Version / constraint |
| --- | --- |
| Python | `>=3.10,<3.15`（pyproject.toml 準拠） |
| FastAPI | 0.123.0（exact） |
| SQLAlchemy | 2.0.44（exact, asyncio extra） |
| aiosqlite | `^0.22.1`（locked 0.22.1） |
| Alembic | `^1.17.0`（locked 1.17.2、dev-group のみ／スキーマ変更は Alembic 経由） |
| Pydantic | `^2.9.0`（locked 2.12.4） |
| pydantic-settings | `^2.5.0`（locked 2.12.0） |
| Jinja2 | 3.1.6（exact） |
| htmx.org | 2.0.11（安定トラック、CDN） |
| Alpine.js | 3.17.5（CDN） |
| Bootstrap | 5.3.9（CDN） |
| Lightweight Charts | 5.3.0（CDN） |

### Frontend asset pinning

ベーステンプレートで次の順に読み込む。SRI ハッシュを取得できない CDN 配信は使わず、バージョン固定の CDN URL と `integrity` をセットで指定する（htmx の SRI 値は htmx 公式クイックスタートの 2.0.11 用ハッシュを使用）。

1. Bootstrap CSS 5.3.9 → 自前 `app.css`（上書きのためこの順）
2. htmx 2.0.11（`defer`）→ Alpine.js 3.17.5（`defer`）→ 自前 `app.js`（両ライブラリ初期化後に読み込む）
3. Lightweight Charts 5.3.0 は銘柄詳細テンプレートでのみ読み込み、`createChart` を利用

E2E は実 API を使うが、CDN 到達性が CI 環境に依存しないよう、テスト実行時は JS を `app/static/vendor/` に vendoring して `url_for('static', ...)` で参照する切替を用意する（本番は CDN のまま）。

## Structural Seed

```text
app/
  main.py                 # 既存 entry point（テンプレート／静的マウント／CORS 維持）
  api/v1/                 # JSON API（/api/v1/*、response_model 必須）
    portfolio.py          # AD-8/10（新規）
    market_summary.py     # FR-2（新規）
    screening.py          # 既存、AD-5 の是正対象
    stock_price.py        # 既存、AD-13 のスキーマ adapted
    backtest.py           # AD-6（新規、同期）
  api/fragments/          # 単一フラグメントルーター（/fragments/<screen>/<part>、AD-9）
    dashboard.py, stock_detail.py, screening.py, backtest.py
  schemas/                # Pydantic response_model（AD-4）
    portfolio.py, chart.py, screening.py, backtest.py
  services/
    portfolio/            # AD-8/10（valuation_service.py が評価額の単一オーナー）
    screening/            # 既存、AD-1 の是正対象
    backtest/             # AD-6（新規）
  repositories/
    account/portfolio_repository.py   # AD-8（新規）
  templates/
    dashboard.html, stock_detail.html, screening.html, backtest.html
    partials/             # htmx フラグメント（AD-2/7/9/12）
      error.html, pager.html
  static/
    css/app.css
    js/app.js             # 共通ブートストラップのみ（AD-11）
    js/<screen>.js        # 画面固有（dashboard/screening/backtest）
    js/chart.js           # Lightweight Charts の単一アダプタ（AD-13）
    vendor/               # E2E 用 vendored JS（Frontend asset pinning）
  models/                 # 既存 ORM（変更は Alembic 経由のみ）
```

```mermaid
graph LR
  B[ブラウザ<br/>テンプレート + htmx + Alpine] -->|JSON| API["/api/v1/*"]
  B -->|HTML| F["/fragments/&lt;screen&gt;/&lt;part&gt;"]
  F --> FA["Fragments Router"] --> SV[Services]
  API --> SV --> R[Repositories] --> DB[(SQLite / aiosqlite)]
  LC[Lightweight Charts] -->|"OHLCV JSON via /api/v1/stock_price"| API
```

## Capability → Architecture Map

| Capability / Area | Lives in | Governed by |
| --- | --- | --- |
| FR-1 ポートフォリオサマリー / 評価額 | `GET /api/v1/portfolio`, `GET /fragments/dashboard/portfolio`, `valuation_service.py`, `portfolio_repository.py` | AD-8, AD-10, AD-1, AD-4, AD-9 |
| FR-2 インデックスとニュース（失敗時部分エラー） | `GET /api/v1/market_summary`, `GET /fragments/dashboard/market`, `templates/dashboard.html` | AD-2, AD-1, AD-12, AD-5 |
| FR-3 手動トリガ / ジョブステータス | `POST /fragments/dashboard/refresh-status`（旧 `/views/*` と admin router は廃止） | AD-3, AD-9, AD-12（クライアント側状態機械） |
| FR-3a ウィジェットカスタマイズ | `app/static/js/dashboard.js`（Alpine `x-data`）、`sia:v1:dashboard:widgets` | AD-2, AD-11, AD-7 |
| FR-3b a11y / レスポンシブ | 全テンプレート + partials、`aria-sort` / `role="alert"` | AD-7, AD-12, AD-13 |
| FR-4 銘柄検索 | `GET /api/v1/stock-master/symbols?limit&offset`（既存改修）, `GET /fragments/stock_detail/search` | AD-5, AD-1 |
| FR-5 チャート（8TF） / FR-6 ファンダメンタル | `GET /api/v1/stock-price/*`, `app/schemas/chart.py`, `app/static/js/chart.js`, `templates/stock_detail.html` | AD-13, AD-2, AD-1 |
| FR-7 スクリーニング / FR-8 条件保存 / FR-9 CSV | `POST /api/v1/screening/run?limit&offset`, `GET /fragments/screening/results`, `sia:v1:screening:conditions`, `GET /api/v1/screening/export` | AD-5, AD-6, AD-11, AD-4, AD-9 |
| FR-10 / FR-11 バックテスト | `POST /api/v1/backtest/run`（同期）, `POST /fragments/backtest/result`, `app/services/backtest/` | AD-6, AD-1, AD-12, AD-13 |
| FR-12 レイヤー整合 / FR-13 backend 新規 / FR-14 レスポンス改善 | 全レイヤー、contract tests、pagination envelope | AD-1, AD-4, AD-5 |

## Deployment & Operations

内部ツールとしての運用前提を固定する（rubric H-3 の指摘を反映）。

- **実行形態**: v1 は uvicorn **1 ワーカー**、リポジトリルートから起動（`app/main.py:124` の StaticFiles / `app/templates_config.py:9` の Jinja2Templates が cwd 相対）。`poetry run uvicorn app.main:app` を公式起動コマンドとし、他ディレクトリからの起動はサポートしない。
- **DB / スキーマ**: aiosqlite の既存 DB ファイルを継続利用。スキーマ変更はすべて Alembic マイグレーション経由（dev-group の `alembic` を使用）、手動 SQL は禁止。`teardown_sqlite.py` は自動実行せず、実行前に承認を取る（AGENTS.md の規定を継承）。
- **環境 / 設定**: 既存 `pydantic-settings` の `get_settings()` を延長し、`MAX_PAGE_SIZE = 100` を追加する。環境変数ファイルの扱いは既存 README/SETUP に従う。new な設定機構やシークレット管理は導入しない。
- **ログ / 監視**: 既存の FastAPI / uvicorn ログとアプリ例外ハンドラを延長する。クライアント側イベントログは v1 外（PRD 判断）。E2E は実 API（Yahoo Finance / EDINET）と実 DB を使う既存制約を維持し、CDN 到達性に依存しないよう vendored JS 切替を用意する（Frontend asset pinning）。
- **マルチワーカー化**: 現在の in-memory キャッシュと SQLite 前提のため Deferred。複数ワーカー化が必要になった時点でキャッシュの共有方法と DB ロックを再設計する。

## Deferred

- **htmx 4.x / Bootstrap 6**: 2026-11 時点で並行／alpha トラック（htmx 4.0.2、Bootstrap 6.0.0-alpha.2）。安定トラックを採用し、v2 で再評価。
- **バックテストの非同期ジョブ化**: v1 は同期実行。データ量増大や実行時間が目標（200ms は操作応答、同期実行自体は別途計測）を超えた場合にキュー導入を再検討（再評価トリガ: 実行が 10 秒超）。
- **スクリーニング条件の DB 保存 / 端末間共有**: v1 は localStorage。複数端末共有の要望が出た時点で account_settings 拡張を検討。
- **クライアント側イベントログ / 稼働監視（PRD §4.4）**: v1 外（PRD 判断を継承）。サーバ側ログと手上確認を維持。
- **認証・ユーザー設定画面 / データ取得効率化 / 銘柄詳細ニュース / 期間比較**: PRD v1 外を継承。
- **WebSocket / SSE によるリアルタイム更新**: v1 は**手動トリガと 30 秒ごとの `hx-trigger="every 30s"` ポーリングに固定**（ダッシュボードのニュース／インデックスおよび手動トリガ後の状態表示に共通適用）。WebSocket / SSE は必要になった時点で htmx `hx-ws` / `hx-sse` を検討（4.x トラックの変更点に注意）。
- **全コードベースのレイヤー逸脱一括修正**: 既存判断（docs/develop-guide/refactor-decisions.md）を尊重し、UJ 直結ファイルのみ是正。
