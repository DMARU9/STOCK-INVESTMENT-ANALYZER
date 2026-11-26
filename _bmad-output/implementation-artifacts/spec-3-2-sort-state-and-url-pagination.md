---
title: 'Story 3.2 ソート state とURLページネーションの復元'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: '84a0d4435ff23b0606aa60ae52fada4fb91f033b'
baseline_revision: '84a0d4435ff23b0606aa60ae52fada4fb91f033b'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
warnings: [multiple-goals, oversized]
deferred:
  - summary: >-
      実ブラウザでの Back／htmx 差し替え E2E は未実施（Node DOM スタブ probe とサーバ描画 HTML で代替）
    evidence: >-
      tests/browser/README.md に browser runner は依存無し。URL 往復・popstate・aria-busy は install() を DOM スタブ上で動かす probe で検証。
  - summary: >-
      エラーフラグメント差し替え時のフォーカス先は role=alert へ委ね、件数要素へのフォーカス復元は行わない
    evidence: >-
      focusScreeningCount() は [data-screening-count] が無い場合は何もしない。SWAP_FOCUS の成功系のみを契約とする。
---

<intent-contract>

## Intent

**Problem:** Story 3.1 で結果テーブル・ヘッダの aria-sort トグル・ページャは動くが、並び替えは表示トグルのみで SQL の ORDER BY は固定。htmx 差し替えでは URL が更新されず、行から銘柄詳細へ移動して戻ると条件・並び・ページ位置が失われる。行選択も Enter ではできない。

**Approach:** ソートキー／方向をホワイトリストで検証して Fragment・JSON の条件経路へ渡し、Repository の SQL ORDER BY に反映する。ブラウザの state を URL クエリ（`limit`/`offset`/条件/`sort_by`/`sort_dir`）へ `replaceState` で書き出し、初期化時に URL から復元する。列見出しボタンはサーバ描画の実 `aria-sort` 値と ▲/▼ で示し、行は `/stocks/{code}` へのリンク＋Enter 選択にする。差し替え後は件数要素へフォーカスを戻す。

## Boundaries & Constraints

**Always:** ソートは Repository の SQL 式で行い Python 後ソート禁止。ソートキー／方向はサーバ側で `SORT_KEYS`（symbol, period_end_date, price, per, pbr, roe）＋ asc/desc のホワイトリストで検証し、不正値は既定（`symbol` asc）へフォールバック。一覧 envelope は `items/total/limit/offset/next_cursor` の5項目・上限100を維持。v1 は offset 方式固定、`limit`/`offset` は必須クエリ。JSON は `response_model` 必須、ORM 直返し禁止。JSON／フラグメント双方に JWT。SQL／AsyncSession／commit は Repository のみ。URL state は条件も含めて復元し、ソート変更時は `offset=0` に戻す。行リンクは現在のクエリを保持して詳細へ遷移し、ブラウザ Back でも同じ画面が再現されるようにする。aria-sort は `ascending`/`descending`/`none` の実値＋▲/▼ テキストで示し、色だけに依存しない。差し替え後は件数要素（`tabindex="-1"`）へフォーカス復元。新規 localStorage キーは追加しない（`sia:v1:screening:conditions` は Story 3.3 で使用）。

**Never:** localStorage への状態保存、cursor 方式の導入、固定 ORDER BY のハードコード維持、ホワイトリスト外のカラム名を SQL へ渡すこと、無限スクロール、既存 `/api/v1/*` の削除／型変更、envelope 項目の削減で性能目標を緩和すること、Python 側での行並べ替え。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_SORT_ROUNDTRIP | ROE 列で desc、2ページ目（offset=100）から行選択→詳細→戻る | URL に `sort_by=roe&sort_dir=desc&offset=100` が保持され、復元時に同じ条件・並び・ページ位置が再現 | なし |
| SORT_STATUS | ヘッダボタンを押して asc/desc 切替 | `aria-sort` が実値へ更新され ▲/▼ が変化。サーバ再描画後も同じ値が維持される | なし |
| INVALID_SORT | `sort_by=drop_table` / `sort_dir=sideways` | 既定（`symbol` asc）へフォールバックし 500 にならない | 共有 validation 契約で 400 でも可 |
| ROW_ENTER | 行へフォーカスして Enter | `/stocks/{code}` へ遷移し、現在のクエリが保持される | なし |
| SWAP_FOCUS | 条件変更／ソート／ページャでフラグメント差し替え | 件数要素へフォーカスが戻り `aria-live` で再告知される | エラーフラグメント時は `role=alert` へ委ねる |
| URL_Load | `/screener?per_min=8&roe_min=8&sort_by=pbr&sort_dir=desc&offset=50` を直接読み込み | 条件・ソート・offset が state と URL に復元され、初回フラグメント取得へ反映 | 不正値は既定値へフォールバック |

</intent-contract>

## Code Map

- `app/static/js/screening.js` — `SCHEMA_VERSION`, `FIELDS`, `SORT_KEYS`(:27), `defaultState/normalizeState/createStore`(:30-66), `buildQueryObject()`(:80, 条件+limit+offset のみ), `buildQuery()`(:95), `applySortIndicator()`(:122), `toggleSort()`(:135, offset=0 リセット), `focusScreeningCount()`(:149), `install()`(:168, publish/apply/IME Enter/data-sort-key/data-pager のイベント委譲, window へ3 API公開), 自動 install(:299) — URL 読み取り・`replaceState`・`sort_by`/`sort_dir` のシリアライズを追加。`localStorage` は触らない。
- `app/templates/partials/screening/results.html` — 件数要素(:7, `tabindex="-1"`/`aria-live`), ソート見出し(:28-50, `aria-sort="none"` 固定), 行(:59, `<th scope="row">` のみ), pager include(:96) — サーバ描画の実 aria-sort/▲▼、行リンク＋Enter、クエリ引継ぎを追加。
- `app/templates/partials/pager.html` — prev/next の `data-offset`(:4-15) — ソート/条件を保持した URL をリンクに埋め込む。
- `app/templates/screening.html` — 結果コンテナ(:30-39, `hx-get`/`hx-vals=js:window.screeningQuery()`/`hx-on::after-swap`) — 既存フックを維持し必要ならクエリ同期用属性を追加。
- `app/api/fragments/router.py` — `screening_results()`(:330-375, 条件+limit/offset, `query_params` 未使用, JWT, 共有 error) — `sort_by`/`sort_dir` を受け Service へ渡し、テンプレートへ active sort を渡す。
- `app/api/v1/screening.py` — `filter_screening()`(:210-226, JWT, response_model), `_has_filter_params`/`_condition_from_params`(:161-205), 既存 `/run` — `/filter` へ sort クエリを追加（body の条件モデルは変更しない）。
- `app/services/screening/screening_query_service.py` — `run()`(:61-77) が `(condition, limit, offset)` を Repository へ転送し envelope を生成 — sort を検証して転送。
- `app/repositories/screening/screening_result_repository.py` — `run_page()`(:275-303), 固定 `ORDER BY symbol ASC, period_end_date DESC`(:297) — ホワイトリストのカラムへ asc/desc を適用し、タイブレーカー（symbol ASC）で安定ページング。
- `app/api/pages.py` — `screener_page()`(:82-84), `stock_detail_page()`(:74-77) — `/screener` のクエリ復元用コンテキストを追加する場合のみ変更。
- `tests/unit/api/pages/test_screening_js.py` — `queryObject == {...}`(:63-68), aria-sort/▲▼ のソース文字チェック(:78-86) — URL 復元・replaceState・sort シリアライズの Node probe を追加。
- `tests/unit/api/fragments/test_screening_results.py` — `run(condition, *, limit, offset)` の完全一致(:78)と6個のソートボタン(:85) — sort 引数・サーバ render の aria-sort を検証へ拡張。
- `tests/unit/api/v1/test_screening_filter.py` — `_FakeQueryService.run`(:21), kwargs(:82-83) — sort クエリの受渡と不正値フォールバックを検証。
- `tests/unit/repositories/screening/test_screening_query.py` / `test_screening_query_sqlite.py` — コンパイル SQL と実 SQLite の行順 — asc/desc・ホワイトリスト・安定並びを実 DB で検証。
- 再利用: `app/static/js/stock_detail.js`:29-70（Enter→link）, `app/static/js/comparison.js`:221-230（キーボード＋versioned envelope）。URL 復元の既存パターンは repo に無い（`replaceState`/`location.search` の利用例なし）。

## Tasks & Acceptance

**Execution:**
- `app/static/js/screening.js` — `location.search` から state を復元し `history.replaceState` で条件・sort・offset を URL へ書き出す。`buildQueryObject()` に `sort_by`/`sort_dir` を追加 — 往復復元のブラウザ側担当。
- `app/templates/partials/screening/results.html` — `aria-sort` と ▲/▼ をサーバ state から描画し、行を `/stocks/{code}` リンク＋Enter 可能にし、クエリを引継ぐ — a11y と行選択。
- `app/templates/partials/pager.html` — prev/next リンク／ボタンに現クエリを保持 — ページ位置の復元。
- `app/api/fragments/router.py` — `sort_by`/`sort_dir` を条件として受け Service へ渡し、テンプレートへ active sort を渡す — フラグメント側のソート契約。
- `app/api/v1/screening.py` — `/filter` に sort クエリを追加（オプショナル、既定値あり）し Service へ渡す — JSON 側のソート契約。
- `app/services/screening/screening_query_service.py` — sort バリデーションして Repository へ渡す — レイヤー境界の検証。
- `app/repositories/screening/screening_result_repository.py` — `run_page()` の ORDER BY をホワイトリストのカラム/方向へ置換し、安定タイブレーカーを追加 — SQL 側ソート。
- `tests/unit/api/pages/test_screening_js.py` / `tests/unit/api/fragments/test_screening_results.py` / `tests/unit/api/v1/test_screening_filter.py` / `tests/unit/repositories/screening/` — I/O Matrix 全行のテスト — 回帰防止。
- `app/templates/base.html` / `app/api/pages.py` — 必要なら `/screener` ナビのクエリ復元と詳細画面からの戻り導線を追加 — 往復シナリオの完成。

**Acceptance Criteria:**
- Given ROE desc・2ページ目の結果、when 行を選んで詳細へ移動しスクリーニングへ戻る、then 条件・`sort_by=roe&sort_dir=desc`・`offset=100` が URL と画面の両方で復元される。
- Given 列見出しボタン、when asc/desc を切替えて結果が差し替わる、then `aria-sort` が実値＋▲/▼ で表示されサーバ再描画後も維持され、SQL の並び順が変わる。
- Given `sort_by`/`sort_dir` に不正値、when リクエスト、then 既定値へフォールバックして 500 にならず画面が崩れない。
- Given 結果行、when Enter、then `/stocks/{code}` へ現在のクエリ付きで遷移する。
- Given フラグメント差し替え、when 完了、then 件数要素へフォーカスが復元され `aria-live` で再告知される。

## Spec Change Log

## Review Triage Log

### 2026-11-26 — Review pass 1

- verdicts: 4 レイヤーが指摘を報告（blind hunter 10、edge-case 8、verification-gap 3＋dead markup 1、intent alignment は読み方列挙と divergent surface 記述）。重複は同一根本原因で纏め、起源レイヤーをタグで明記（レイヤーは severity を採点しないため総数は付与しない）。
- findings:
  - `[patch]` `[blind, edge, intent]` `results.html` / `screening.js` — `aria-sort` が `<button>` にあり ARIA 違反＋静的 `aria-label` が矢印をマスク。`<th>` へ移し button の accessible name へ ▲/▼ を含める。
  - `[patch]` `[blind, edge]` `screening.js` — 行にフォーカスして Enter でも `closest()` が祖先しか見ず子孫リンクに届かない。`[data-screening-row]` から子孫リンクを引く。
  - `[patch]` `[blind, edge]` `screening.js` — `?offset=1.5` が finite として通り 422 フラグメント化。整数チェックを追加。
  - `[patch]` `[blind, edge]` `screening.js` — `?per_min=abc` / 不正日付が状態へ載り初期 fetch が 400。数値・日付フォーマット検証を追加。
  - `[patch]` `[edge, intent]` `screening.js` — 初期 URL の不正値が状態は既定でも URL に残る。`install()` で `writeUrl()` を実行。
  - `[patch]` `[blind, verification-gap]` `pager.html` — 未使用の `data-href` と `replace('offset=' ...)` の脆弱な文字列処理。削除し URL 更新を `writeUrl()` へ集約。
  - `[patch]` `[blind]` `api/pages.py` / `stock_detail.html` — `/stocks?q=<keyword>` がスクリーニング戻り導線と衝突。`=` と `&` を含む場合のみ戻りリンクを描画。
  - `[patch]` `[blind]` `screening.js` — `announce()` が未配線で `aria-busy` が静的。publish／afterSettle／popstate へ busy トグルと告知を接続。
  - `[patch]` `[verification-gap]` `tests/unit/services/screening/test_screening_query_service.py` — 実 Service の sort 転送が未検証（fake 経由では mutation を検出できず）。実 Service＋repo fake のテストを追加。
  - `[patch]` `[verification-gap, blind]` `tests/unit/api/pages/test_screening_js.py` — `install()` の DOM 配線が未検証。DOM スタブ上で URL 復元・popstate・pager・busy・row Enter を動かす RUNTIME_PROBE を追加。
  - `[defer]` `[low]` 実ブラウザ E2E（Back／htmx swap）は browser runner が無いため Node/DOM スタブで代替（deferred 参照）。
  - `[defer]` `[low]` エラーフラグメント時のフォーカスは `role=alert` に委ねる（deferred 参照）。
  - `[note]` `[intent]` `limit` は UI で変更不能なため `MAX_PAGE_SIZE` 固定を維持。状態は URL に `limit=100` を書き出すが、deep link の他 `limit` 値は正規化で 100 に寄せる。

### 2026-11-26 — Verify pass 1

- verdict: FAIL → 3 finding（件数要素が告知文で上書きされる／新規テストの F401／fragments router の isort 追加違反）を patch、verify pass 2 で PASS。
- evidence: 件数 `<p>` から `role="status"`/`aria-live` を外し、専用 `data-screening-announcement` live region を追加。JS の `announce()` は `announcementTarget()` 経由でそちらへ書き、件数テキスト維持を DOM probe と HTML テストで固定。F401 削除、schemas import ブロックをservices より前に移動して isort diff を baseline 悪化なしに戻す。
- 最終: full suite 1158 passed／node --check OK／flake8-tests clean／isort diff baseline 相当／black 14 files unchanged／alembic check clean。

## Design Notes

`history.replaceState` は「ブラウザ履歴を増やさず現在の URL だけ更新する」ために使う。詳細画面への行リンクには現在のクエリを付与し、ブラウザ Back でも `/screener?…` が再現されるようにする。URL と in-memory state の間で競合した場合、初期化時は URL を優先し、操作時は state → URL の順で更新する。Story 3.1 の `screeningFocusPending` フラグは htmx `after-swap` フックと組み合わせて既存のまま利用する。条件の保存・再利用（localStorage）は Story 3.3 のスコープで、本 Story ではキーを追加しない。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/api/pages/test_screening_js.py tests/unit/api/fragments/test_screening_results.py tests/unit/api/v1/test_screening_filter.py tests/unit/repositories/screening/ tests/unit/api/pages/test_shell.py` -- expected: all pass。
- `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: all pass。
- `node --check app/static/js/screening.js` -- expected: exit 0。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean。

## Auto Run Result

Status: done
Baseline: `84a0d4435ff23b0606aa60ae52fada4fb91f033b`
Blocking conditions: none

### Summary of implemented change

`normalize_sort()` を共有ホワイトリストとして JSON／Fragment の両方から Service へ渡し、Repository の SQL `ORDER BY` を主ソート＋タイブレーカーへ置換。ブラウザ側は `location.search` を情報源として in-memory versioned state を復元し、`history.replaceState()` で条件・sort・offset を URL へ書き出す。`popstate` で再復元して htmx フィルタを再発行し、行リンク＋Enter、サーバ描画の実 `aria-sort`／▲▼、`aria-busy` トグル、件数独立の live region を接続した。localStorage 新規キーは追加していない。

### Files changed

- `app/schemas/screening.py` — `SORT_KEYS`／既定値／`normalize_sort()`。
- `app/repositories/screening/screening_result_repository.py` — ホワイトリスト `ORDER BY` と安定タイブレーカー。
- `app/services/screening/screening_query_service.py` — sort 正規化と Repository 転送。
- `app/api/v1/screening.py` — `/filter` の sort クエリ。
- `app/api/fragments/router.py` — フラグメント sort 引数、`screening_query` コンテキスト。
- `app/templates/partials/screening/results.html` — `<th>` の実 `aria-sort`＋▲▼、行リンク、専用 live region。
- `app/templates/partials/pager.html` — `data-offset` 常設化（`data-href` 削除）。
- `app/templates/screening.html`, `app/templates/stock_detail.html`, `app/api/pages.py` — 条件変更後のフォーカス／戻り導線の衝突回避。
- `app/static/js/screening.js` — URL state 同期、popstate、busy、row Enter、告知チャネル分離。
- `tests/unit/**`（schemas / api/v1 / fragments / pages / repositories / services）— I/O Matrix の Node probe と実 Service テスト。

### Review findings breakdown

- patch: 11 件（review pass 1 10 件＋verify pass 1 3 件のうち重複を統合）。
- deferred: 2 件（実ブラウザ E2E 未実施、エラーフラグメントのフォーカス委譲）。
- reject: `limit` の可変化（UI が存在せず `MAX_PAGE_SIZE` 契約を崩すため）。
- false: なし。

Follow-up review: false。verify pass 1 の FAIL 3 件をすべて patch し verify pass 2 で PASS に収束。未検証の高リスクは残っていない。

### Verification performed

- `poetry run pytest -o addopts='' -q -n auto tests/unit/` — 1158 passed。
- 対象テスト 23 passed／関連 56 passed／JS probe 12 passed。
- `node --check app/static/js/screening.js` — exit 0。
- `poetry run flake8 --config=.flake8-tests tests/unit/` / `black --check` — clean／14 files unchanged。
- `poetry run isort --diff` — baseline の既存違反のみ（新規悪化なし）。
- `poetry run alembic check` — No new upgrade operations detected。
- 独立 verifier: verify pass 1 FAIL → verify pass 2 PASS（件数表示維持の DOM probe を含む）。
