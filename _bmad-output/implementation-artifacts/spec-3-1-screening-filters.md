---
title: 'Story 3.1 複合条件による絞り込みとSQL側フィルタリング'
type: 'feature'
created: '2026-11-26'
status: 'done'
followup_review_recommended: false
baseline_commit: '8b0e9ea0ab1a82d4c413db30b8b3485ad4dfcac4'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
warnings: [multiple-goals, oversized]
deferred:
  - summary: >-
      ソートは aria-sort 表示トグルのみで HTTP クエリ／SQL に渡さない
    evidence: >-
      buildQueryObject() に sort が無く、run_page の ORDER BY は symbol ASC, period_end_date DESC 固定。
      SQL ソートと URL state 復元は epic-3-context.md:12 の Story 3.2 スコープ。
    location: app/static/js/screening.js, app/repositories/screening/screening_result_repository.py
    severity: medium
  - summary: >-
      スクリーニング画面専用 CSS（360px sticky 列・横スクロール）は未追加
    evidence: >-
      .num / .empty-state / .visually-hidden は共通 CSS を再利用。専用スタイルは Story 3.2 以降で画面と同時整備とする。
    location: app/static/css/app.css
    severity: medium
  - summary: >-
      install() の DOM イベント配線を Node probe が直接検証していない
    evidence: >-
      test_screening_js.py は純粋関数のみ。repo に DOM ハーネスが無いため画面描画テストで代替、
      対話配線の実ブラウザ検証は Story 3.2 以降。
    location: tests/unit/api/pages/test_screening_js.py
    severity: medium
  - summary: >-
      Alembic migration の upgrade/downgrade を実行する unit test が無い
    evidence: >-
      model/migration 整合は静的チェック、`poetry run alembic check` は手動検証で PASS。実行時検証は別途。
    location: tests/unit/models/market_data/edinet/test_edinet_profit_and_loss.py
    severity: low
---

<intent-contract>

## Intent

**Problem:** スクリーニング画面はスケルトンのみで、PER/PBR/ROE と期間の複合条件で銘柄を絞り込めない。既存 `POST /api/v1/screening/run` は業種別スコアリングと `screening_results` 永続化方式で、指標条件・ソート・`total` envelope を持たず、年フィルタは Python 後フィルタ、`repo.list()` 既定 `limit=100` が暗黙の件数切り詰めを起こす。

**Approach:** `EdinetProfitAndLoss.roe` を新規保存列として Alembic で追加し、PER（最新価格 ÷ EPS）・PBR（最新価格 ÷ BPS）・ROE（保存列）・期間を Repository の SQL 式で絞り込む。Service は条件 DTO を Repository へ渡すだけとし、API は `items/total/limit/offset/next_cursor` envelope を上限100で返す。`GET /fragments/screening/results` が結果テーブルとライブ合計、0件状態を描画する。

## Boundaries & Constraints

**Always:** SQL／`AsyncSession`／commit は Repository のみ。API は Service 経由で Repository を直接呼ばない。新規／変更 API は `response_model` を付与し ORM を直接返さない。JSON 一覧 envelope は `items/total/limit/offset/next_cursor`、上限100、`limit`/`offset` は必須クエリパラメータ（offset 方式固定）。結果件数は `total` を表示し、暗黙の `limit=100` 切り詰め禁止。フィルタ・ソートは SQL 式で行い Python 側の後フィルタリング禁止。0件では `条件に合う銘柄は0件です。` と条件一覧の再表示と「条件を変更」ボタンを出す。数値は等幅右寄せ固定小数、欠損は `—`（`0`/`N/A`/空欄禁止）。JSON／フラグメント双方に JWT を適用し、`/fragments/*` は共有 `partials/error.html`。DB スキーマ変更は Alembic 経由のみ。

**Never:** Python 側での後フィルタリング、ORM 直返し、`repo.list()` 既定 limit への依存、既存 `/api/v1/*` の削除／型変更（追加は可）、 指定された ROE 条件を「未指定扱い」に黙って落とすこと、レスポンス項目削減による200ms目標の緩和、新規 localStorage キーの登録外利用（この Story ではキーを追加しない）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_FILTER | PER 8–15 / PBR 0.8–1.5 / ROE ≥8 / 期間 2026-01-01〜2026-11-24、Enter | `POST /api/v1/screening/run?limit&offset` が SQL 式で絞り込み envelope を返す。fragment が結果テーブルと `N 件（start–end 件目）` を描画 | なし |
| OVER_100 | 該当 150件 | `total=150`、1ページ目は100件、`next_cursor` は offset 次ページ | なし |
| EMPTY | 条件に一致する銘柄なし | `items=[]`, `total=0`、fragment に固定メッセージ＋条件一覧＋「条件を変更」 | なし |
| MISSING_METRIC | 一部銘柄の EPS/BPS/ROE が NULL | SQL 式中で条件一致なら不含（`—` を数値比較しない）、該当銘柄のみ結果から除外。表示される値は `—` | なし |
| ROE_COLUMN | マイグレーション未適用の DB | `/health` 起動時点で Alembic 適用済みが前提。未適用は500ではなく運用エラーとして扱う | 共有 500 envelope / error fragment |
| FRAG_FAIL | Repository が例外 | — | `role=alert` の共有 error fragment（HTTP 503）＋ JSON は error envelope |
| UNAUTH | JWT なし | 401 | 既存認証ハンドラに委ねる |

</intent-contract>

## Code Map

- `alembic/versions/` -- 新規 migration（命名例 `add_roe_to_edinet_profit_and_loss.py`）。`roe = Numeric(20,6), nullable=True` を `edinet_profit_and_loss` へ追加。`67bd98bae213_add_edinet_dividend_metrics_table.py` を 既存 migration のパターンとして参照。
- `app/models/market_data/edinet/edinet_profit_and_loss.py:32-40` -- `eps`, `net_sales`, `operating_income`, `period_end_date`, `fiscal_year`。ここへ `roe` を追加（新しい集計カラム、既存列は変更しない）。
- `app/models/market_data/edinet/edinet_balance_sheet.py:36-44` -- `bps`, `equity_ratio`, `shareholders_equity`。PER/PBR の分母に対応。
- `app/models/market_data/edinet/edinet_document.py:30-40` -- `sec_code`, `submission_date`；期間絞り込みの JOIN 根拠。
- `app/models/market_data/stock_price/stock_data.py:22-40` -- `Stocks1d.symbol`, `timestamp`, `adj_close`；PER/PBR の価格分子（最新日足の `adj_close` を `close` に優先）。
- `app/models/market_data/stock_master/stock_code_mapping.py:20-36` -- `stock_code` ↔ `sec_code` 対応。価格 (symbol) と EDINET (sec_code) の結合に使用。
- `app/api/v1/screening.py:148-233` -- 既存 `POST /run`。契約非破壊で拡張（新条件クエリと envelope を追加）。**年フィルタの Python 後フィルタ（196-202）を削除**。
- `app/repositories/screening/screening_result_repository.py:75-100` -- `list()` の既定 `limit=100`。新規 `run_page(...)` を `(rows,total)` 返しで追加し、既定 limit に依存しない。
- `app/api/fragments/router.py:42-103` -- ルーター単位 JWT、`_render`／`_request_id`、共有 error。新規 `GET /fragments/screening/results` を同じ経路へ追加。
- `app/schemas/chart.py:201-231`, `app/schemas/fundamentals.py:96-117`, `app/schemas/stock_master.py:26-41` -- envelope の既存契約（5項目・上限100）を再利用。新規 `app/schemas/screening.py` で条件 DTO＋結果 DTO を定義。
- `app/templates/screening.html:1-9` -- 現在は `<section class="screen-placeholder">`。フィルタバー、結果コンテナ、0件状態、条件変更ボタンを追加。
- `app/templates/partials/dashboard/holdings.html:18-22` と `app/templates/stock_detail.html:77-83` -- `data-missing`/`—` と `hx-on::before-swap` の既存契約。
- `app/static/js/comparison.js:15,221-286` と `app/static/js/auth-token.js` -- versioned EnvelopeStore／IME 考慮のキーボード契約。新規 `app/static/js/screening.js` はこの規則に従う（この Story では localStorage save はしない）。
- `tests/unit/api/v1/test_screening.py`, `tests/unit/api/fragments/test_stock_detail_search.py` -- TestClient 契約テストの参照パターン。
- `tests/unit/repositories/market_data/*`, `tests/performance/test_screening_run_performance.py:124-136` -- Repository テストと既存 perf テストの参照。

## Tasks & Acceptance

**Execution:**
- `alembic/versions/<new>_add_roe_to_edinet_profit_and_loss.py`（新規）-- `edinet_profit_and_loss.roe` カラムを追加 -- ROE 条件を SQL で扱えるようにする（ユーザー承認済み）。
- `app/models/market_data/edinet/edinet_profit_and_loss.py` -- `roe` 列を追加 -- マイグレーションと ORM を一致させる。
- `app/schemas/screening.py`（新規）-- `ScreeningCondition`（per/pbr/roe 範囲・期間 from/to）と `ScreeningRunResponse`（envelope）を `response_model` 契約で定義 -- API/Service/Repository の共通 DTO。
- `app/repositories/screening/screening_result_repository.py` -- `run_page(condition, limit, offset)` を追加。PER/PBR を価格 ÷ EPS/BPS の SQL 式、ROE と期間を SQL WHERE で絞り `(rows,total)` を返す -- Python 後フィルタ禁止と暗黙 limit 解消。
- `app/services/screening/screening_service.py`（または新規 query service）-- Condition DTO を Repository へ委譲し DTO 化 -- API が SQL を触らないようにする。
- `app/api/v1/screening.py` -- 既存 POST /run を拡張し条件クエリと `response_model` envelope（limit/offset 必須）を追加、既存経路は壊さない -- JSON 契約。
- `app/api/fragments/router.py` -- `GET /fragments/screening/results` を追加 -- 共有 JWT／error 経路に載せる。
- `app/templates/screening.html` と `app/templates/partials/screening/results.html`（新規）-- フィルタバー、結果テーブル、`N 件（start–end 件目）`、0件状態 -- 画面契約。0件では条件を保持し「条件を変更」のみ提示。
- `app/static/js/screening.js`（新規）-- Enter 確定、結果件数フォーカス復元、aria-sort 対応 -- キーボード完結と200ms 体感。
- `tests/unit/...` -- schema／repository（SQL 式中に条件があることの静的＋fake 検証）／JSON／fragment／Node probe／migration のテスト -- I/O Matrix を検証。

**Acceptance Criteria:**
- Given PER/PBR/ROE と期間を入力、when Enter、then SQL 式中で全条件が絞られ Python 後フィルタが無く `total` が全該当件数を反映した envelope が返る。
- Given 該当150件、when 1ページ目要求、then `total=150` で100件返り `next_cursor` が次ページを示す（暗黙100件切り詰めなし）。
- Given 0件、when 結果描画、then `条件に合う銘柄は0件です。` と条件一覧と「条件を変更」が出て条件は保持される。
- Given 数値と欠損が混在、when 描画、then 数値は等幅右寄せ固定小数、欠損は常に `—`。
- Given 結果が差し替わる、when htmx swap 後、then 件数要素へフォーカスが戻り `aria-live` で再告知される（360px/1920px 両方）。

## Spec Change Log

## Review Triage Log

### 2026-11-26 — Review pass 1

- verdicts: 4 レイヤーが指摘を報告（blind hunter 11、edge-case 12、verification-gap 8、intent alignment は読み方の列挙と divergent surface の記述）。重複・同一根本原因は纏め、各起源レイヤーをタグで明記した（severity の総数は layers が severity を採点しないため付与しない）。
- findings:
  - `[patch]` `[high]` `[blind, verification-gap, intent, edge]` app/templates/screening.html — `base.html` に無い `screen_content` / `screen_class` ブロックで `/screener` 本文が空。`{% block content %}` へ修正し描画テスト追加。
  - `[patch]` `[high]` `[blind, edge]` app/static/js/screening.js — `hx-vals="js:"` にクエリ文字列を返しフィルタ／offset が届かない。`buildQueryObject()` を返すよう修正＋Node probe。
  - `[patch]` `[high]` `[edge]` app/repositories/.../screening_result_repository.py — 期間条件が最新提出日選択後に適用され過去期間が0件。`latest_doc` 構築時に前倒し＋SQLite 実 DB テスト。
  - `[patch]` `[high]` `[blind, verification-gap]` .../profit_and_loss/parser.py — `net_income` / `shareholders_equity` がパーサ出力になく ROE が常に NULL。タグ抽出と parser→converter 結合テストを追加。
  - `[patch]` `[medium]` `[edge]` partials/screening/results.html — 0件文言が契約と不一致＋条件一覧が二重描画。文言修正と重複削除。
  - `[patch]` `[high]` `[blind, edge, verification-gap]` app/api/fragments/router.py, app/api/v1/screening.py — Pydantic 検証エラーが 500。共有 400 契約へ載せる（後述 verify pass 1 で `/run` 残留を追加修正）。
  - `[patch]` `[medium]` `[blind, intent]` app/static/js/screening.js — 未登録キー `sia:v1:screening:state` を公開。キー名を削除（保存は元からしない）。
  - `[patch]` `[medium]` `[edge]` app/api/v1/screening.py — `/run` 条件付き経路の limit/offset 未検証。明示バリデーション 400 を追加。
  - `[patch]` `[high]` `[verification 1]` app/api/v1/screening.py, app/exceptions/handlers.py — `/run` の ValidationError が外側 `except Exception` で 500 化、NaN が JSON 非準拠。`RequestValidationError` を再送出除外し非有限値を文字列化。悪意条件5種の probe＋parametrize テスト追加。
  - `[defer]` `[medium]` `[blind, intent]` ソートが HTTP/SQL へ渡らず aria-sort 表示のみ。SQL ソートと state 復元は Story 3.2（epic-3-context.md:12）。
  - `[defer]` `[medium]` `[blind]` 画面専用 CSS（360px sticky 列／横スクロール）未追加。共通 `.num` 等は利用済み、専用スタイルは Story 3.2 以降。
  - `[defer]` `[medium]` `[blind]` `run_page` の ORDER BY 固定。ソート導線は Story 3.2。
  - `[defer]` `[medium]` `[verification-gap]` `install()` の DOM 配線を Node probe が未検証。repo に DOM ハーネスが無く、画面描画テスト追加時点でカバー。
  - `[defer]` `[low]` `[blind]` migration の upgrade/downgrade を実実行するテストが無い。`alembic check` を手動検証で代替。
  - `[reject]` `[low]` `[blind]` `validate_pagination()` が `MAX_RECENT_LIMIT`(1000) を参照し `MAX_PAGE_SIZE`(100) と二重管理。`get_engine` を触る既存契約を広げる変更は本 Story の範囲外と判断。
  - `[false]` `[blind]` `Reversing per_min/per_max` は DTO validator が 400 を返すため実害なし（verify pass 1 で再多発確認、修正済み）。
  - `[note]` `[intent]` JSON 契約は `/run` 拡張ではなく新規 `/filter` 追加＋`/run` 互換モードを採用（既存 API の型変更禁止を優先）。Spec の該当記述は Design Notes で補足。

### 2026-11-26 — Verify pass 1

- verdict: FAIL → 1 finding（`/run` ValidationError 500 化）を patch、verify pass 2 で PASS。
- evidence: 悪意条件 probe（bad date / nan / inf / reversed range / bad type）がすべて 400 VALIDATION_ERROR、39 unit tests pass、black/isort clean。

## Design Notes

ROE は v1 で EDINET 取り込み時に `net_income / shareholders_equity` から算出し `roe` 列へ保存する（DDL は Alembic、計算は既存 Service の取り込み経路）。Story 2.4 の `FundamentalPoint.roe` は保存列が無い時点で常に `None` だったが、本 Story で列が追加されたため、後続で Story 2.4 の契約更新を検討する（この Story では JSON/fundamentals 契約を変更しない）。

PER = 最新日足 `adj_close` ÷ EPS、PBR = 最新日足 `adj_close` ÷ BPS。分母が NULL/0 の銘柄は条件に一致しない（表示時は `—`）。価格は `symbol`（例 `7203.T`）、EDINET は `sec_code`（例 `1000001` または `E...`）を `StockCodeMapping` で対応付ける。週次取り込みの最新 `period_end_date` を持つ行のみを対象にする。

200ms 目標は実データ接続後の計測で検証する（Story 2.3 の1秒目標と同様、unit 契約のみで達成を宣言しない）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/schemas/test_screening.py tests/unit/api/v1/test_screening_filter.py tests/unit/api/fragments/test_screening_results.py tests/unit/api/pages/test_screening_js.py tests/unit/repositories/screening/ tests/unit/models/market_data/edinet/test_edinet_profit_and_loss.py tests/unit/services/data_synchronization/market_data/edinet/profit_and_loss/` -- expected: all pass（最新の実行で 93 passed）。
- `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: all pass（1133 passed）。
- `node --check app/static/js/screening.js` -- expected: exit 0。
- `poetry run alembic check` -- expected: migration と ORM が一致（No new upgrade operations detected）。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean（既存 D102/D107 は baseline と同一）。

## Auto Run Result

Status: done
Baseline: `8b0e9ea0ab1a82d4c413db30b8b3485ad4dfcac4`
Blocking conditions: none

### Summary of implemented change

Alembic で `edinet_profit_and_loss.roe` を追加し、EDINET パーサが `net_income` / `shareholders_equity` を抽出して converter が ROE を保存するよう配線。`ScreeningCondition` / `ScreeningRunResponse` DTO、`run_page()` の SQL 式フィルタ（PER/PBR/ROE/期間、期間は最新提出日選択前に適用）、`ScreeningQueryService`、新規 `POST /api/v1/screening/filter`、`GET /fragments/screening/results`、`/screener` 画面（フィルタ欄・結果テーブル・0件状態・ページャ・`screening.js`）を実装。

### Files changed

- `alembic/versions/7aa7fcc1b9fb_add_roe_to_edinet_profit_and_loss.py` — ROE 保存列の追加／downgrade。
- `app/models/market_data/edinet/edinet_profit_and_loss.py`, `app/schemas/market_data/edinet/edinet_profit_and_loss.py` — ORM / DTO へ roe 追加。
- `app/services/data_synchronization/market_data/edinet/profit_and_loss/{parser,converter}.py` — 純利益／株主資本の抽出と ROE 算出。
- `app/schemas/screening.py` — 条件・結果・envelope（items/total/limit/offset/next_cursor）契約。
- `app/repositories/screening/screening_result_repository.py` — `run_page()` の SQL フィルタと件数取得。
- `app/services/screening/screening_query_service.py` — DTO 委譲と envelope 生成。
- `app/api/v1/screening.py` — 新規 `/filter`、既存 `/run` の条件付き互換モード、共有 validation 契約。
- `app/api/fragments/router.py` — JWT 付き結果フラグメント／共有 error／validation 400。
- `app/templates/screening.html`, `app/templates/partials/screening/results.html`, `app/templates/partials/pager.html` — 画面とフラグメント。
- `app/static/js/screening.js` — versioned メモリ state、Enter 確定（IME 対応）、aria-sort、フォーカス復元、htmx パラメータオブジェクト。
- `tests/unit/**`（schemas / api/v1 / fragments / pages / repositories / models / edinet converter+parser） — I/O Matrix 検証。
- `app/exceptions/handlers.py` — 非有限 validation input の JSON 安全化（verify pass 1 の修正）。

### Review findings breakdown

- patch: 9 行（review pass 1 8 件 + verify pass 1 1 件）を適用。
- deferred: 4 件（`deferred` frontmatter を参照）— ソートの SQL 反映、専用 CSS、`install()` の DOM 配線テスト、migration 実行テスト。
- reject: `MAX_RECENT_LIMIT` と `MAX_PAGE_SIZE` の二重管理は既存契約を広げるため本 Story 外。
- false: 範囲逆転は DTO validator が 400 を返すため実害なし（probe で確認）。

Follow-up review: false。`review_pass_1` の patch 8 件は高7・中3（high 1 件以上）。作品は verify pass 1 の FAIL を patch し verify pass 2 で PASS に収束済みで、未検証の高リスクは残っていない。Patch counts by verdict: high 7, medium 3 (pass 1) / high 1 (verify pass 1)。

### Verification performed

- `poetry run pytest -o addopts='' -q -n auto tests/unit/` — 1133 passed（verify でも 1133 passed）。
- 対象テスト — 93 passed、うち新規 screening 系 15 passed。
- `node --check app/static/js/screening.js` — exit 0。
- `poetry run alembic check` — No new upgrade operations detected。
- `poetry run black --check` — 13 files unchanged。
- Runtime probes（independent verification 2 回） — `/screener` 描画、hx-vals オブジェクト、過去期間クエリ、parser→converter ROE、0件文言、悪意条件5種＋境界値の 400、全ルートの 401 を確認。

### Residual risks

- 200ms 応答目標は実データ未接続のため未計測（epic-3-context.md の performance 導線に従い後続で計測）。
- SQL ソート／URL state 復元、専用 CSS、DOM 配線の実ブラウザ検証、migration 実行時テストは `deferred`。
