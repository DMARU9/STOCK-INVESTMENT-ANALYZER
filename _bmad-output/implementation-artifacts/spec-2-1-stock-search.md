---
title: 'Story 2.1 銘柄検索と候補選択'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: 'b9c3db16d98b9cdedfe2fff490c475c279ebaf69'
review_loop_iteration: 1
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-2-context.md'
---

<intent-contract>

## Intent

**Problem:** 銘柄詳細へ辿り着く導線がナビの `/stocks` スケルトンのみで、約4,000件の銘柄マスタをコード／名称の部分一致で検索して候補から詳細へ移動できない。

**Approach:** `StockMasterRepository.search()` にページネーションを追加し、Service 経由で JSON `GET /api/v1/stock-master/symbols?limit&offset` とフラグメント `GET /fragments/stock_detail/search` を提供する。候補一覧はテンプレートで描画し、`ArrowDown`＋`Enter` で `/stocks/{code}` へ遷移できるキーボード操作を追加する。

## Boundaries & Constraints

**Always:** SQL／`AsyncSession` は Repository のみ。API は Repository を直接呼ばず Service 経由。JSON は `response_model` 必須で envelope は `items/total/limit/offset/next_cursor`、上限100。フラグメントは router レベル JWT、`text/html`、完全失敗は共有 `partials/error.html`。既存 API 契約は非破壊（既存レスポンスの型・削除禁止）。候補は DTO のみ描画し ORM を直接渡さない。

**Never:** 検索語のワイルドカード解釈（リテラル一致）、該当なし時の候補推測・入力のクリア、検索状態の新規永続化、`app.js` への画面固有ロジック追加。既存 `/symbols` のレスポンス変更。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_QUERY | `q=7203` | JSON envelope に `7203` を含む候補、`total>=1` | なし |
| HAPPY_FRAGMENT | `q=トヨタ` のフラグメント GET | 候補 `<a href="/stocks/{code}">` 一覧、`text/html` | なし |
| NO_MATCH | `q=存在しない語` | `該当なし。銘柄コードまたは名前を確認してください。`、入力値保持 | なし（200） |
| KEYBOARD | 検索欄フォーカス→ArrowDown→Enter | 選択候補の `/stocks/{code}` へ遷移、Tab 順は DOM 順 | なし |
| WILDCARD | `q=%` | `%` をリテラルとして検索、全件一致にしない | なし |
| OVER_LIMIT | `limit=1000` | 上限100へ丸め、`items` は100件以下 | なし |
| SERVICE_ERROR | Service が例外 | JSON は既存 error envelope／flagments は共有 error flagment | 既存契約へ委ねる |

</intent-contract>

## Code Map

- `app/models/market_data/stock_master/stock_master.py:26-48` -- `StockMaster`（`stock_code` / `stock_name` / `is_active`）。
- `app/repositories/market_data/stock_master/stock_master_repository.py:31,161-189` -- `_escape_like` と既存 `search(query)`（上限なし）。ここへページネーション版を追加。
- `app/services/data_synchronization/market_data/stock_master/service.py:29+` -- 既存 Service。Repository をラップする検索メソッドを追加。
- `app/api/v1/stock_master.py:17,34,151+` -- v1 router と既存 `/symbols`。新規 `/symbols/search` を追加（既存 `/symbols` は変更しない）。router 登録は `app/api/v1/__init__.py:22` 済み。
- `app/api/dependencies/services.py:151,193` -- `get_stock_master_repository` / `get_stock_master_service` の DI provider。
- `app/schemas/core/base.py:92-140` -- `PaginationRequestSchema` / `PaginationResponseSchema`。
- `app/api/fragments/router.py:38-85` -- フラグメント router（router レベル JWT・`_render`・共有エラー）。新規 `/stock_detail/search` を追加。
- `app/templates/stock_detail.html:1-8` -- 検索フォームと結果コンテナの差分先。現在は8行スケルトンのみ。
- `app/templates/dashboard.html:44-56` / `app/static/js/dashboard.js` -- htmx 属性・`x-on:keydown`・`tabindex=-1`＋focus の参照パターン。
- `app/templates/partials/error.html` / `app/exceptions/handlers.py` -- 共有エラー契約。
- `tests/unit/api/v1/test_stock_master.py`, `tests/unit/api/fragments/test_error_contract.py`, `tests/unit/repositories/market_data/stock_master/test_stock_master_repository.py` -- テスト配置・fixture の参照。

## Tasks & Acceptance

**Execution:**
- `app/repositories/market_data/stock_master/stock_master_repository.py` -- 既存 `search()` を拡張し `limit`/`offset`/総件数を返すメソッドを追加 -- 部分一致と LIKE エスケープを再利用しつつ上限付き取得を実現。
- `app/services/data_synchronization/market_data/stock_master/service.py` -- 検索用 DTO を返すメソッドを追加 -- API が Repository を直接呼ばないための層。
- `app/schemas/stock_master.py`（新規） -- 候補 DTO とページネーション envelope を定義 -- `response_model` 契約を固定。
- `app/api/v1/stock_master.py` -- `GET /symbols/search` を追加 -- 既存 `/symbols` を変えずに新規契約を提供。
- `app/api/fragments/router.py` -- `GET /stock_detail/search` を追加 -- Service 経由で候補を取得し `text/html` で返す。
- `app/templates/partials/stock_detail/search.html`（新規） -- 候補リスト／該当なしメッセージを描画 -- ORM ではなく DTO のみ使用。
- `app/templates/stock_detail.html` -- 検索フォーム（htmx 属性）と結果コンテナを追加 -- Epic 1 shell の上に検索 UI を配置。
- `app/static/js/stock_detail.js`（新規） -- ArrowDown/Enter の候補選択と `/stocks/{code}` 遷移 -- キーボード完結と DOM 順 Tab を担保。
- `app/templates/base.html` -- `stock_detail.js` を読込順（htmx→Alpine→app.js→screen JS）で追加 -- 画面固有 JS を common bootstrap から分離。
- `tests/unit/...` -- Repository/JSON/fragment/JS probe のテストを追加 -- I/O Matrix の全シナリオを検証。

**Acceptance Criteria:**
- Given 約4,000件のマスタ、when `q` で部分一致検索、then 上限100件の候補と総件数が envelope で返る。
- Given 検索結果が表示された、when `ArrowDown`→`Enter`、then 選択候補の `/stocks/{code}` へ遷移し Tab 順序が DOM 順になる。
- Given 該当なし、when 検索、then 固定メッセージが表示され入力値が保持され候補が推測されない。

## Spec Change Log

## Review Triage Log

## Design Notes

`StockMasterRepository.search()` は LIKE エスケープを既に正しく行っているため、上限・オフセット・総件数だけを足す。既存 `search()` のシグネチャは他呼び出しを壊さないよう変更せず、新規メソッドで対応する。JSON の新規パスは `/symbols/search` とし、既存 `/symbols` の `SymbolListResponse` を変更しない（契約非破壊）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/api/v1/test_stock_master.py tests/unit/api/fragments/ tests/unit/repositories/market_data/stock_master/` -- expected: all pass。
- `poetry run pytest -o addopts='' -q tests/unit/api/pages/` -- expected: all pass（テンプレート／JS 静的契約）。
- `node --check app/static/js/stock_detail.js` -- expected: exit 0。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean。

## Auto Run Result

Status: done
Blocking condition: none

## Review Triage Log

### 2026-11-26 — Review pass 1
- verdicts: 16 findings — high 1, medium 11, low 1, false 1, maybe-false 2
- findings:
  - `[high]` `[patch]` 共有エラーフラグメントが 503 で htmx 差し替えされない — `partials/error.html:5` の `hx-on::before-swap` は `refresh_failed` 時のみ。`stock_detail.html` の検索フォームに 4xx/5xx を swap するオーバーライドが無い。フォームへ `hx-on::htmx:beforeSwap` を追加して SKIP 中も描画する。
  - `[medium]` `[patch]` IME 合成中の ArrowDown が候補へフォーカスし日本語変換を破壊 — `stock_detail.js:34`。`event.isComposing`/`keyCode===229` のガード追加。
  - `[medium]` `[patch]` listbox option に `aria-selected` がなく選択状態が読み上げられない — `search.html:9` / `stock_detail.js:20`。focusAt で選択状態を更新。
  - `[medium]` `[patch]` 昇順がテストされず並び.regression を検出できない — ミューテーションで `.order_by(...asc())` 削除後も 12 passed。Repository テストに order_by アサーション追加。
  - `[medium]` `[patch]` 行クエリの LIKE エスケープがテストされない — count クエリのみアサーション。ミューテーションで rows 側 escape 削除後も 12 passed。Rows クエリも検証。
  - `[medium]` `[patch]` JSON 経路の契約が HTTP レベルで未検証 — 3 テストすべて直接 coroutine 呼び出し。経路変更・response_model 削除・ge=1 削除すべて 11 passed。TestClient 契約テスト追加。
  - `[medium]` `[patch]` Service の DTO 変換が未テスト — code/name swapping ミューテーション後も 23 passed。Service ユニットテスト追加。
  - `[medium]` `[patch]` JS のページ配線が未テスト — `screen_scripts` ブロック削除後も 35 passed。`/stocks` HTML の script src をアサーション。
  - `[medium]` `[patch]` 新規 JSON エンドポイントに認証依存がない — `epic-2-context.md:31` は JSON/fragment 双方の認証を要求。`get_current_active_user` 依存を追加し 401 をテスト。
  - `[medium]` `[defer]` 100件以降へページングできない — form に offset 入力が無く `next_cursor` が常に None。Story 2.1 AC は先頭候補とキーボード選択のみを要求し全体走査は明示されていない。後続 Story で範囲を定めて対応。
  - `[medium]` `[defer]` `search_page` が `is_active` でフィルタせず停止・除外銘柄へ遷移しうる — 既存 `/symbols` は active のみ。AC にアクティブ限定の明示が無く、v1 データ性質次第で判断が必要。判断記録は deferred-work へ。
  - `[medium]` `[patch]` フラグメントの limit クランプが未テスト — `FakeSearchService.seen` を記録するのみ。固定 `limit=3` ミューテーション後も 4 passed。アサーション追加。
  - `[low]` `[patch]` `q` に最大長がなく過大 LIKE が生成されうる — 4,000 件スケールでは軽微だが境界として境界値を追加。
  - `[false]` 巨大 offset で SQLite OverflowError になる — 実際の aiosqlite 実行で `10**30` の OFFSET も例外なく完了。500 は再現しない。
  - `[maybe-false]` `hx-sync` 不在による連続検索の応答競合 — ブラウザで連続 submit の再現確認が必要。もし真なら中程度。フロント実ブラウザ検証で settled 確認。
  - `[maybe-false]` 「JSON は `/symbols?limit&offset`」という spec 記述と実装 `/symbols/search` の食い違い — Tasks & Acceptance は `/symbols/search` を明示しており意図上は non-breaking な追加。呼び出し側の実害を確認するまで判定保留。

### 2026-11-26 — Review pass 2
- verdicts: 2 findings — medium 2
- findings:
  - `[medium]` `[patch]` `hx-on::before-swap` オーバーライドがテストされていない — ミューテーションで属性削除後も 113 passed。pass 1 の high 修正が静かに回帰しうる。テンプレートの結果コンテナ属性をアサーション。
  - `[medium]` `[patch]` `data-stock-candidate` が描画側で検証されず JS セレクタとの契約が未保護 — 属性削除後も 113 passed、キーボード選択が黙って壊れる。フラグメント描画の候補属性をアサーション。
- deferred 再確認: aria-busy/paging/is_active/hx-sync は既に `deferred-work.md` に記録済み。intent `epic-2` と 2.1 のみの実装粒度差は story 逐次実行によるもので intent gap とはしない。
