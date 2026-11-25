---
title: Adversarial Review — ARCHITECTURE-SPINE (2 Stories / 2 devs incompatibility test)
created: 2026-11-24
status: findings
target: /home/takumi/github/STOCK-INVESTMENT-ANALYZER/_bmad-output/planning-artifacts/architecture/architecture-STOCK-INVESTMENT-ANALYZER-2026-11-24/ARCHITECTURE-SPINE.md
inputs:
  - prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md
  - prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/addendum.md
  - app/main.py
  - app/api/v1/__init__.py
  - app/exceptions/handlers.py
  - app/api/v1/stock_price.py
  - app/schemas/stock_data.py
---

# Adversarial Review — 2 Stories / 2 devs が全 AD を順守しつつ非互換になるか

## Overall verdict

** spine は「AD を守れば画面間互換」を保証しない。** 8 本の AD はレイヤー依存・同期実行・a11y などの**制約**には強いが、**共有データの形・所有権・名前空間**をほぼ規定していない。下記の 2 ユニットは AD-1〜AD-8 の全条文を文字通り満たしながら、配線時点で 8 箇所が衝突する。うち 1 件 critical、6 件 high。新規 AD 4 本（AD-9〜AD-13相当）＋ Convention 3 行の追加を推奨する。

**方法:** 資料は信頼できない入力として読むのみ。コードは根拠確認のため既存ファイルのパス／行を参照しただけで変更していない。

## 2 ユニットの設定

| | Unit A（ダッシュボード担当 dev） | Unit B（スクリーニング／銘柄詳細／バックテスト担当 dev） |
| --- | --- | --- |
| 担当画面 | FR-1/2/3/3a ダッシュボード | FR-4/5/6/7/8/9/10/11 銘柄詳細・スクリーニング・バックテスト |
| 入力 | spine + PRD（binds された FR のみ） | 同一（同じ spine を別セッションで読む） |
| 成果物 | `app/api/v1/portfolio.py`, `app/services/portfolio/valuation_service.py`, `app/repositories/account/portfolio_repository.py`, `app/templates/dashboard.html`, `app/templates/partials/dashboard_*.html`, `app/static/js/app.js` | `app/api/v1/fragments.py`, `app/api/v1/backtest.py`, `app/services/screening/…`, `app/templates/partials/stock_detail_*.html`, `app/static/js/chart.js` |

**AD 順守の帳簿（両 unit とも同じ）**

| AD | Unit A の準拠方法 | Unit B の準拠方法 |
| --- | --- | --- |
| AD-1 (L24-28) | Service が Repository 経由 ORM のみ、SQL は repo 独占 | 同じ（Services は `ScreeningResultRepository`/新 repo 経由） |
| AD-2 (L39-43) | 一覧は htmx `hx-get` で HTML フラグメント、Alpine は表示状態のみ、チャート only JSON | 同じ |
| AD-3 (L45-49) | 旧 `batch_trigger.html`/`.js` を削除し dashboard テンプレートに置換、`app/static/` に留める | 旧ファイルを触らず、新規画面のみ新規テンプレート／JS を追加（置換対象外） |
| AD-4 (L51-55) | 全 endpoint に `response_model`、contract test を `tests/unit/api/` へ | 同じ |
| AD-5 (L57-61) | SQL 側で絞り込み、`limit`/`offset` 必須・既定上限、頁状態を URL クエリ保持 | 同じ（ただし cursor を選択 — 本文が「または cursor」と明記） |
| AD-6 (L63-67) | 手動トリガを同期 htmx 実行、widget 並びを localStorage | 同期 htmx 実行、スクリーニング条件を localStorage（ログイン非依存） |
| AD-7 (L69-73) | 全 partial でキーボード操作、`aria-sort`、等幅右寄せ固定小数、BOM CSV | 同じ |
| AD-8 (L75-79) | 新規 portfolio repo→service→schema→`/api/v1/portfolio`、Service が評価額算式と丸めを定義、未取得は除外＋通知 | バックテスト側も計算単価を Service で定義し Schema で固定（portfolio とは別 Service） |

→ 両者ともに「全 AD を順守」と判定できる。**それにもかかわらず以下が衝突する。**

---

## H-1 [High] フラグメントの URL 名前空間が 2 つに分岐する

**根拠の矛盾**: AD-2 (L43) は「JSON API は `/api/v1/*`」としか言わず、Structural Seed (L112) は `app/api/v1/ # JSON API + フラグメント用エンドポイント` と書き、Naming Convention (L85) はルーターを `app/api/v1/<resource>.py` に置くと定める。一方 Mermaid (L135) は `B -->|HTML フラグメント| F["/fragments/*"]` と**別トップレベル名前空間**を描く。Capability Map (L145-152) は JSON API のパスしか載せず、フラグメントのパスを 1 つも載せない。

- **Unit A**: `app/api/v1/portfolio.py` に `@router.get("/fragments/holdings")` を定義。`app/api/v1/__init__.py` が `prefix="/portfolio"`、`app/main.py` が `prefix="/api"` を付けるため最終 URL は **`/api/v1/portfolio/fragments/holdings`**。Structural Seed・Naming に合致。
- **Unit B**: Mermaid を採用し `app/api/v1/fragments.py` に `@router.get("/holdings")` を定義、`app.include_router(fragments.router, prefix="/fragments")` で **`/fragments/holdings`** に登録。Mermaid・Naming に合致。

**衝突**: 同じ「保有銘柄一覧」partial（L85 の `partials/<screen>_<part>.html`）に 2 URL が生まれ、htmx の `hx-get` 相対パス解決・キャッシュ-Control・`HX-Request` 判定・認証依存（`app/main.py` は `/api/v1/*` と admin router を別々に登録）が画面ごとに別れる。片方の画面から他方の partial を `hx-get` すると 404。AD-2 の「画面間で挙動が diverge することを防ぐ」という Prevents が、AD 準拠のまま破られる。

**修正**: **新規 AD-9「Fragment route namespace」** — フラグメント是一元登録先 `app/api/v1/fragments.py` にのみ置き、`/fragments/<screen>/<part>` 単一プレフィクスで `app/api/v1/__init__.py` に 1 回だけ登録する。リソースルーター内に fragment デコレータを置くことを禁止。Structural Seed (L112, L126) と Capability Map (L145-152) から矛盾する記述を削除し、全 capability 行に `GET /fragments/<screen>/<part>` を明記。あわせて **Convention 行**に「フラグメントにも既存 JWT 依存を適用する（`/api/v1/*` と同一認証）」を追加（現状 L87 は「画面はログイン済みを前提」としか言わず、fragment の auth dependency を规定しない）。

## H-2 [Critical] 「評価額」の所有者と丸めが 2 つに分裂する

**根拠の甘さ**: AD-8 (L79) は「算式と丸めは Service が定義し、Schema が型として固定する」と**誰が**定義するかを役割でしか言わず、モジュール／メソッド名、Decimal か float か、桁数・丸めモード、1 銘柄ごと丸めか合計後丸めか、除外の表現（`count` か `list` か）を一切定めない。PRD §3 (L61) も同じ抽象度。「Service が定義する」は**複数 Service がそれぞれ定義しても真**である。

- **Unit A**: `app/services/portfolio/valuation_service.py::calculate_total_valuation()` — `float` で `price*qty` を合計し `round(total, 2)`（Python の banker's rounding）、`{"total_valuation": float, "excluded_count": int}` を返す。Schema は `total_valuation: float`。
- **Unit B**: バックテスト画面に同一の評価額を表示するため `app/services/portfolio/portfolio_service.py::get_portfolio_summary()` を追加 — `Decimal(str(price))*qty` を `ROUND_HALF_UP` で**円単位（scale=0）に銘柄ごと丸めて**から合計、`{"evaluation_amount": int, "excluded_symbols": list[str]}` を返す。Schema は `evaluation_amount: int`。

**衝突**: 同一ダッシュボードの「サマリーの評価額」と「保有銘柄一覧フッターの合計」が 1 円〜数円違い、片方は小数、片方は整数。字段名も別。両者は AD-4 の contract test で**個別に固定**されるため、差分が是正ではなく「契約」として固定される。さらに AD-8 の「未取得銘柄は除外しその旨を含める」も、A は一覧行から削除、B は `null` 行＋フラグで残す、と解釈が割れる（AD-7 の「数値は固定小数」と null の扱いも未規定）。

**修正**: **新規 AD-10「Portfolio valuation single owner」** — 唯一の実装先を `app/services/portfolio/valuation_service.py::PortfolioValuationService.calculate()` と指名し、他 Service・fragment・API からの再計算を禁止。`Decimal` + `ROUND_HALF_UP` + scale 0（円）、未取得銘柄は集計前に除外、戻り値は単一 Schema `PortfolioValuation {total_valuation: int, excluded_symbols: list[str], excluded_count: int, computed_at: datetime}` に固定（A と B は同じインスタンスを共有）。JSON API と fragment の両方が**同一の呼び出し结果**を描画することを contract test で検証。Convention「Data & formats」行に「通貨は円・整数、`Decimal`/`ROUND_HALF_UP`、部分失敗は 200 + 警告フィールド（エラー envelope にしない）」と明記。

## H-3 [High] localStorage キーおよびスキーマが衝突する

**根拠の甘さ**: AD-6 (L67) は「localStorage に保存」と媒体だけを決め、キー・値スキーマ・バージョン・画面間の名前空間を定めない。Naming/State Convention (L87) も「永続化は localStorage（FR-3a/8）」と並べるだけで、L148 は FR-3a の実装先を **`app/static/js/app.js`（Alpine `x-data`）、localStorage** と単一ファイルに固定する。FR-8（スクリーニング条件）の保存先ファイルは Capability Map のどの行にも載っていない。

- **Unit A**: `app/static/js/app.js` に `localStorage.setItem("dashboard.widgets", JSON.stringify({order: [...], hidden: []}))`。
- **Unit B**: 同じ `app/static/js/app.js`（FR-3a の「対象ファイル」を共有したため）に `localStorage.setItem("dashboard.widgets", JSON.stringify({period: "1y", conditions: [...]}))` を追加。スクリーニング画面は「widgets/条件パネル」を同じダッシュボード用キーに保存したつもり。

**衝突**: 相互に上書きし、画面遷移後に widget 順が消えたり条件が失われたり、`JSON.parse(...).order` が `undefined` で Alpine 初期化が落ちる。キーが偶然一致しなくても、2 画面が 1 ファイル `app.js` を共有するためマージ競合と長期的な所有権不在が残る。保存値は外部入力（ユーザーが devtools で書換可能）だがバリデーション規約もない。

**修正**: **新規 AD-11 / Convention「Client persistence namespace」** — キーは `sia:v1:<screen>:<purpose>` で登録制（`sia:v1:dashboard:widgets`, `sia:v1:screening:conditions`, `sia:v1:backtest:conditions` の 3 つを明列）、値は必ず `{version: 1, payload: ...}` の versioned envelope、読み出し時は信頼できない入力として型検証＋既定値へフォールバック。JS は画面ごと `app/static/js/<screen>.js`、`app/static/js/app.js` は共通ブートストラップのみ（AD-3 の `app/static/` 制約は維持）。旧キーのマイグレーション方針も 1 行で決める。

## H-4 [High] フラグメントのエラーが JSON envelope のまま `hx-target` に挿入される

**根拠の矛盾**: Convention「Data & formats」(L86) は「エラーは既存 `AppException` / `validation_exception_handler` の envelope に統一し、**フラグメント側も同じエラー表示コンポーネントを使う**」。だが既存ハンドラ (`app/exceptions/handlers.py:60-115, 118-178, 184-238`) は常に `JSONResponse` を返し、`create_error_response` (L30-57) は `{"error": {...}, "meta": {...}}` を固定する。Request の `HX-Request` / `Accept` を見ない。「同じコンポーネント」が**視覚的な Jinja 部品**なのか**レスポンス envelope**なのかが未定義。さらに Testing Convention (L88) は「フラグメントの描画テストはテンプレートに任せ、契約テストと E2E スモークで担保」、AD-4 は `/api/v1/*` の Pydantic 契約のみを対象とし、フラグメントのエラー形状を検証する手段が存在しない。

- **Unit A**: fragment 内で `AppException` を catch し、共通 Jinja macro で `<div class="alert alert-danger" role="alert">…</div>` を `HTMLResponse`（status 502）として返す。AD-2 の「フラグメントは HTML」に合致。
- **Unit B**: 何も catch せず `BusinessError` を投げ、グローバルハンドラに任せる → `Content-Type: application/json` の `{"error": …}` が `hx-target` の div に挿入され、AD-7 の「状態は色だけでなく文字／アイコン」「キーボード到達」も満たさない。Convention (L86) の「envelope に統一」には合致。

**衝突**: 利用者には片方だけエラーが見える。E2E スモークが片方の画面を通らない限り検知不能。

**修正**: **新規 AD-12「Fragment error contract」** — フラグメントは `AppException` / `HTTPException` を捕捉し、共有 `app/templates/partials/error.html`（code, message, request_id, `role="alert"`, アイコン付き）を `HTMLResponse` で適切な status と共に返す。JSON envelope ハンドラは `/api/v1/*` 専用と明記。`tests/unit/api/` に `HX-Request: true` を付けた fragment エラーの contract test（`text/html` かつ 4xx/5xx かつ code/message 含有）を必須化し、L86/L88 を対応する文言に置換。

## H-5 [High] 一覧のページネーション envelope と repo メソッド名が不一致

**根拠の甘さ**: AD-5 (L61) は "`limit` / `offset`（**または cursor**）を必須クエリパラメータとし、既定上限を設ける" と 2 方式を許容。envelope のフィールド名（`items` か `data` か）、`total` の有無と COUNT クエリ、上限値の数値、既定ソートのタイブレーカーは未規定。Naming Convention (L85) は repo のファイル名のみを決めメソッド名は自由。

- **Unit A**: `PortfolioRepository.list_holdings(limit=50, offset=0) -> (rows, total)`、API は `/api/v1/portfolio/holdings?limit=50&offset=0` → `{"items": [...], "total": 37, "limit": 50, "offset": 0}`。fragment の次页リンクは `?offset=50`。
- **Unit B**: `ScreeningResultRepository.search(conditions, cursor=None, limit=100)`、API は `/api/v1/screening/run?limit=100&cursor=…` → `{"data": [...], "next_cursor": "…", "has_more": true}`。fragment の次页リンクは `?cursor=…`。

**衝突**: 両者とも AD-5 を満たす（双方が「または cursor」の許容範囲）が、共通のページャ partial（`partials/<screen>_<part>.html` は画面別だが AD-2 は画面間共通挙動を要求）が作れない。SM-2/3 の「操作 200ms」を一覧全体で 1 つの検証式で書けず、`total`（FR-7 の「結果件数のライブ表示」）がスクリーニング側に存在しない。contract test が 2 形状を固定する点も H-2 と同じ。

**修正**: **Convention「Pagination envelope」行を新設** — 外部 shape は常に `{"items": T[], "total": int | None, "limit": int, "offset": int | None, "next_cursor": str | None}`（cursor は内部実装の自由、envelope は不変）、上限は `get_settings().MAX_PAGE_SIZE = 100` に一本化、repo メソッドは `*_page(...)` で `(rows, total)` を返す、共通 `partials/pager.html` を使用。あるいは v1 を offset 方式に固定し cursor を Deferred へ移す（ simpler ）。AD-5 の本文も「または cursor」を残すなら envelope 不変を明記する。

## H-6 [High] チャート JSON（OHLCV）の型・時刻・調整後終値の扱いが未定義

**根拠の甘さ**: AD-2 (L43) は「チャート描画のみ Lightweight Charts が API から JSON を取得する例外」、Mermaid (L138) は `OHLCV JSON` とラベルするだけ。Capability Map (L150) は `stock_price.py` + Lightweight Charts を挙げるが shape を書かない。既存コードにも 2 つの流儀がある: `app/api/v1/stock_price.py:24-61` の `StockPriceData` は `open/high/low/close/adj_close/timestamp/symbol`（`timestamp` は `datetime`、JST）、`app/schemas/stock_data.py:29-36` の `StockPriceBase` は `open_price` という別名を使う。Lightweight Charts 5 は `time` に `YYYY-MM-DD` 文字列または昇順 UNIX 秒を要求し、タイムゾーン付き ISO 文字列はそのままでは受け付けない。スパインはこの些細だが致命的な差に触れていない。

- **Unit A**: 既存 `/api/v1/stock-price/...` の `StockPriceListResponse` をそのまま使い、`app/static/js/app.js` で `time: d.timestamp.slice(0, 10)`、`value: d.close`（未調整）の line series として描画。ツールチップをホバー＋フォーカス両対応で実装（AD-7）。
- **Unit B**: バックテストの equity curve を重ねるため `/api/v1/backtest/series` を追加し `{"data": [{"time": <unix_seconds>, "value": n}], "count": n}` を返す。`app/static/js/chart.js`（新規）で `time` を UNIX 秒 UTC と仮定し別インスタンスを初期化。銘柄詳細の OHLCV も `adj_close` を優先。

**衝突**: 同じページ上で X 軸の単位が違い series が意図せず位置ずれする。raw close と adj_close が混在し、複数タイムフレーム切替（FR-5）で比較結果が変わる。ツールチップ／キーボード操作は A にしかなく、B の重ね合わせチャートは AD-7 を満たさない（B 自身は「チャートは例外」と解釈して準拠と主張しうる）。

**修正**: **新規 AD-13「Chart data contract」** — `app/schemas/chart.py::OHLCVPoint` を唯一の契約 とし、`time: date`（`YYYY-MM-DD` に serialization、UTC/JST 変換ルール明記）＋ `open/high/low/close/volume`、rise/fall dataset は `adj_close` を `close` に正規化するか生データかを 1 つに決定、昇順・重複なしを必須化。Lightweight Charts の初期化は `app/static/js/chart.js` の 1 アダプタに集約し、画面固有 JS からの直接生成を禁止。点在する既存 2 スキーマとのマッピングを Capability Map に記載し、contract test にフィールド完全一致と昇順を追加。Convention「Data & formats」行へ「chart JSON」を明記。

## H-7 [High] 手動トリガのエンドポイントが 2 つ残る（AD-3 の置換範囲が TEMPLATE だけ）

**根拠の甘さ**: AD-3 (L45-49) は旧 `app/templates/admin/batch_trigger.html` と `app/static/js/batch_trigger.js` の**削除**だけを命じ、既存 APIルーター `app/api/admin/batch.py` の去就を書かない。実際 `app/main.py:163-169` は admin router を `/api/v1` とは別にトップレベル登録しており、Capability Map FR-3 (L147) は「既存 `POST /views/refresh-latest-stocks` + dashboard.html」を正として載せる。AD-2 は手動トリガを htmx 部分更新と定めるが、宛先を決めない。

- **Unit A**: AD-8 にならって `app/api/v1/batch.py` に `POST /api/v1/batch/trigger`（同期・HTML fragment 応答）を新設し dashboard の `hx-post` をここへ向ける。旧テンプレート/JS は削除済み → AD-3 準拠。
- **Unit B**: Capability Map を信じて既存 `POST /views/refresh-latest-stocks` を dashboard fragment へ差し替えて再利用（`app/api/admin/batch.py` は残置）。旧テンプレート/JS は触らない → AD-3 準拠（B の担当画面は置換対象外）。

**衝突**: 同一ボタンに対して 2 つの POST 先、2 つの反応状態（job status の描画）が存在。片方は JWT 依存なし（`app/main.py` の admin 登録には認証 dependency が無い）、片方は `/api/v1` 配下で別 policy。FR-3 のジョブステータス状態機械が二重管理になり、FR-2 の外部取得が 2 回走る。

**修正**: AD-3 を「手動トリガの唯一のエンドポイントは `/api/v1/batch/trigger`」と明記し、既存 `POST /views/refresh-latest-stocks` の廃止（または `/api/v1/*` への統一リダイレクト）と `app/main.py` からの admin router 登録削除を必須化。Capability Map FR-3 行を更新。

## M-1 [Medium] 部分失敗（未取得銘柄・外部 API 失敗）の HTTP 意味が未定義

AD-8 (L79) は「未取得銘柄は評価額から除外し、その旨をレスポンスに含める」、PRD FR-2 (L90) は「外部データ取得が失敗してもダッシュボード全体は描画され、失敗部分のみがエラー状態」と求めるが、ステータスコード・警告フィールド名・fragment 側の表示を定めない。H-2 の A は 200 + `excluded_count`、H-4 の B は `BusinessError` → グローバル JSON 400。同じ「失敗」が 200 になったり 400 になったりし、H-4 の fragment では利用者に何も見えない。

**修正**: AD-10 / AD-12 に「部分失敗は 200 + 構造化警告（code, message, affected）、外部 API の完全失敗は FR-2 のエラー fragment」と 1 行で明記（SM-1 の「3 秒以内に並ぶ」との整合も担保）。

---

## Hole → required decision（まとめ）

| ID | 穴 | 必要な成果物 | 深刻度 |
| --- | --- | --- | --- |
| H-1 | fragment route namespace `/fragments/*` vs `/api/v1/<resource>/fragments/*`、fragment の auth | 新規 AD-9 + Convention 行 + Seed/Capability Map 修正 | High |
| H-2 | 評価額の所有者・丸め・除外表現 | 新規 AD-10（単一 Service 指名・Decimal/HALF_UP/円・単一 Schema） | **Critical** |
| H-3 | localStorage キー／スキーマ衝突・`app.js` 単一所有 | 新規 AD-11 + Convention「Client persistence namespace」 | High |
| H-4 | fragment error が JSON envelope のまま挿入される | 新規 AD-12 + fragment error contract test | High |
| H-5 | pagination envelope / repo メソッド / 上限値 | Convention「Pagination envelope」＋ AD-5 文言補強 | High |
| H-6 | chart JSON の `time` 型・close/adj_close・adapter | 新規 AD-13 + `app/schemas/chart.py` + 共通 chart.js | High |
| H-7 | 手動トリガ API の二重所有 | AD-3 の置換範囲を API ルーターまで拡張 | High |
| M-1 | 部分失敗の HTTP 意味 | AD-10 / AD-12 への 1 行追加 | Medium |

## 推奨の進め方

1. **H-2 を最優先で先に解く。** 金額が 2 種類になった瞬間、FR-1 の SM も AD-4 の契約テストも「正しい」と判定してしまう。"Service が定義する" を "Service **only one, named below** が定義する" に書き換えるだけで防げる。
2. H-1 / H-7 は同じ「配線の所有権」問題。Structural Seed、Mermaid、Capability Map の 3 箇所を 1 つのルーティング表に統合し、AD-9 から参照する。
3. H-3 / H-4 / H-6 は「共有クライアント資産の契約」問題。いずれも Convention 1 行＋ contract test で検証可能で、Stories 着手前に追加すれば E2E の手戻りを避けられる。
4. いずれも PRD の FR を変えずに spine 側で吸収できる（OQ 再開放不要）。`binds:` に汚れを出さず、 companions として「Frontend contracts addendum」を 1 枚持たせる運用も可。
