---
title: 'Story 2.4 ファンダメンタル表示と複数銘柄比較'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: 'b9c3db16d98b9cdedfe2fff490c475c279ebaf69'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-2-context.md'
---

<intent-contract>

## Intent

**Problem:** 銘柄詳細に EPS/BPS/売上/営業利益/純利益/ROE/自己資本比率 の指標が無く、複数銘柄を同じ単位で横並び比較できない。欠損値を `0`/`N/A`/空欄で埋める既存処理があり、誤った数値として読まれる危険がある。

**Approach:** 既存 EDINET モデル（profit_and_loss / balance_sheet / dividend_metrics）から Service 経由で指標を取得し、JSON `/api/v1/fundamentals/{symbol}` とフラグメント `/fragments/stock_detail/fundamentals` で提供する。比較対象は `app/static/js/comparison.js` のローカル state（localStorage envelope）で管理し、キーボードのみで追加・解除できる横並びテーブルを描画する。欠損値は常に `—` と描画し、`0` に置換する既存 Service は経由しない。

## Boundaries & Constraints

**Always:** 欠損値は `—`（`0`/`N/A`/空欄禁止）。数値は等幅右寄せ固定小数（`.num` / `tabular-nums`）。比較テーブルにも同じ規則。比較操作はキーボードで完結。表は `role="region"` + `tabindex="0"` の escape hatch を 360px/1920px の両方で確保。SQL は Repository のみ、API は Service 経由、`response_model` 必須。JSON 一覧は `items/total/limit/offset/next_cursor` envelope＋上限100。

**Never:** None→0 の変換（`FinancialQueryService.get_eps_history` 等は経由しない）、ORM 直返し、マウス操作のみの追加／解除、色のみで状態を示す、既存 EDINET 取り込み契约の変更。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_FUND | 指標あり銘柄 | 7項目が固定小数で表示、`—` は出ない | なし |
| MISSING | 純利益/ROE が未保存 | `—` 表示、`0`/`N/A`/空欄ではない | なし |
| COMPARE_ADD | キーボードで比較追加 | 横並び列が増える、フォーカス維持 | なし |
| COMPARE_REMOVE | Esc/Delete で解除 | 列が消え、フォーカスが安全な要素へ | なし |
| NARROW | 360px | 表が `role=region` + `tabindex=0` で横スクロール到達可 | なし |
| WIDE | 1920px | 主要列が等幅右寄せで並ぶ | なし |
| PERSIST | 再訪 | localStorage envelope から比較対象を復元 | 破損 envelope は破棄して既定 |
| NO_DATA | 指標なし | `ファンダメンタルデータはありません。` | なし |

</intent-contract>

## Code Map

- `app/models/market_data/edinet/edinet_dividend_metrics.py:35-40` -- `eps`, `dividend_actual`, `payout_ratio`。
- `app/models/market_data/edinet/edinet_profit_and_loss.py:36-38` -- `net_sales`, `operating_income`, `eps`。`net_income` / `roe` 列は存在しない（欠損として扱う）。
- `app/models/market_data/edinet/edinet_balance_sheet.py:36-40` -- `bps`, `equity_ratio`, `shareholders_equity`, `period_end_date`。
- `app/repositories/market_data/edinet/edinet_balance_sheet_repository.py:178-195` と `edinet_profit_and_loss_repository.py:180-197` -- `get_latest_by_sec_codes()` 一回のクエリで複数銘柄を取得（再使用）。
- `app/services/query/financial_query_service.py:108,129` -- None→0 変換を行う既存 Service。**経由しない**。
- `app/schemas/market_data/edinet/*` -- `Optional[Decimal]` の既存スキーマ、`from_attributes`。
- `app/api/fragments/router.py:38-85` -- router レベル JWT・`_render`・共有 `partials/error.html`。
- `app/templates/partials/dashboard/holdings.html:18-22` -- `data-missing="true"` + `—` の既存契約。
- `app/static/css/app.css:208-236` -- `.num` / `tabular-nums` / right-align。`:239-272,:645-672` の responsive / reduced-motion。
- `app/templates/stock_detail.html` -- 検索＋チャート追加済み。比較 UI の差分先。
- `app/static/js/dashboard.js` -- `EnvelopeStore`（`sia:v1:dashboard:widgets`）/ keyboard chord / `isValid()` パターンの参照。
- `tests/unit/api/pages/test_shell.py` -- テンプレート／SRI／a11y 静的契約。
- `tests/unit/api/pages/test_widget_customization_js.py` -- Node probe の参照パターン。

## Tasks & Acceptance

**Execution:**
- `app/schemas/fundamentals.py`（新規） -- `FundamentalPoint`（7指標、欠損は `None`）＋ `FundamentalComparison`（envelope）を定義 -- 全表示の単一契约。
- `app/services/query/fundamental_view_service.py`（新規） -- 既存 Repository の `get_latest_by_sec_codes()` を使い、None→0 せず DTO 化 -- API が `FinancialQueryService` を経由しないようにする。
- `app/api/v1/fundamentals.py`（新規） -- `GET /api/v1/fundamentals/{symbol}` と比較用 `POST /api/v1/fundamentals/compare` を `response_model` 付きで追加 -- JSON 契约。
- `app/api/fragments/router.py` -- `GET /fragments/stock_detail/fundamentals` を追加 -- 共有エラー契約に載せる。
- `app/templates/partials/stock_detail/fundamentals.html`（新規） -- 7指標テーブル、`data-missing`/`—`、no-data メッセージを描画 -- 表＋比較表に同じ規則。
- `app/static/js/comparison.js`（新規） -- localStorage envelope による比較対象の追加／解除、キーボード操作、 表示順を実装 -- Node probe 可能にする。
- `app/templates/stock_detail.html` / `base.html` / `app/static/css/app.css` -- 比較 UI・script・360/1920px スタイルを追加 -- escape hatch を担保。
- `tests/unit/...` -- Service／JSON／fragments／Node probe／テンプレートのテスト -- I/O Matrix を検証。

**Acceptance Criteria:**
- Given 指標あり／欠損あり銘柄、when 表示、then 7指標が等幅右寄せ固定小数で出る、欠損は必ず `—`（`0`/`N/A`/空欄ではない）。
- Given 比較対象、when キーボードで追加／解除、then 横並び列が更新されフォーカスが安全に維持される。
- Given 360px と 1920px、when 表を操作、then `role=region` + `tabindex=0` で主要列に到達できる。

## Spec Change Log

## Review Triage Log

### 2026-11-26 — Review pass 1
- verdicts: 4 lenses (Blind Hunter / Edge Case Hunter / Verification Gap / Intent Alignment Audit)。high 5、medium 8、low/defer 7。
- patches applied:
  - `FundamentalPoint` の NaN/Infinity 正規化を `float` のみから `Decimal` / 文字列表現へ拡張（JSON の不正 `NaN` を実証して修正）。
  - 決算期 cell の `—` に `data-missing="true"` を付与し、日付に対する `.num` 誤用を解消。
  - `app/schemas/__init__.py` へ fundamentals schema を export。
  - `comparison.js` の localStorage 書込失敗ロールバックと他タブ削除（`newValue === null`）の同期を追加。
  - 古い決算期の EPS が新しい期を上書きしないよう period 比較を追加。
  - 360px 仕様に合わせ responsive breakpoint を `max-width: 359px` → `360px` へ統一（関連 shell test も更新）。
  - 検証ギャップを解消: 固定小数描画、503/500 エラー経路、document owner fallback、production DI provider、page htmx/Alpine wiring、NaN/Inf の文字列表現、保存失敗／他タブ削除の Node probe を追加。
- deferred: `deferred-work.md` の「Story 2.4 (review pass 1)」へ記録（単位表示、N+1、sec_code pattern、上限の扱い、複数 instance、GET /compare、常時欠損指標）。

## Design Notes

`net_income` と `roe` は DB に保存列が無いため常に欠損（`None`）として扱い `—` を表示する。Evolution で列を追加する場合は別 Story で契約を更新する。比較対象の localStorage key は `sia:v1:stock_detail:comparison` とし、Story 1.6 の `{version:1,payload:[{id,visible,order}]}` と同じ envelope 形を使う（version は共有の 1）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/schemas/test_fundamentals.py tests/unit/api/v1/test_fundamentals.py tests/unit/api/fragments/test_stock_detail_fundamentals.py tests/unit/api/pages/test_comparison_js.py` -- expected: all pass。
- `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: all pass。
- `node --check app/static/js/comparison.js` -- expected: exit 0。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean。

## Auto Run Result

Status: done
Blocking condition: none
Verification: targeted 16 passed / full unit 1092 passed / node --check exit 0 / flake8 no new violations / black clean。独立 verification agent の verdict は PASS。
