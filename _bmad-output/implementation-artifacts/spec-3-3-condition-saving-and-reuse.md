---
title: 'Story 3.3 条件の保存・再利用と重複通知'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: '98928c95d62d679d3527eb9da45bb3eaf73f6eab'
baseline_revision: '98928c95d62d679d3527eb9da45bb3eaf73f6eab'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
warnings: [multiple-goals, oversized]
deferred:
  - summary: >-
      保存条件チップの固定命名（短期割安 / 高ROE 等）の手入力 UI は導入しない（ユーザー選択で条件派生名に決定）
    evidence: >-
      spec Design Notes の実装前確認で「条件から自動生成」を選択。AC の「名前のチップ」は決定的生成ラベルで満たす。
  - summary: >-
      実ブラウザ E2E / スクリーンリーダーでの二重 live region 順序確認は未実施（Node DOM スタブで代替）
    evidence: >-
      tests/browser に runner 依存なし。告知は固定側 1 領域へ集約し、結果側は取得中告知のみに限定して競合を回避。
---

<intent-contract>

## Intent

**Problem:** スクリーニング条件は打ち直すたびに入力が必要で、同じ条件を再現する手掛かりがない。Story 3.1/3.2 は条件を URL とメモリだけで扱い、保存済み条件の再利用（FR-8 / UX-DR-9/12/31）は未実装。

**Approach:** 登録済み localStorage キー `sia:v1:screening:conditions` に `{version:1,payload}` envelope で条件を保存し、条件の正規化 fingerprint で重複を判定。保存済み条件はフォーム内のチップから再選択適用し、重複通知は polite live region へ一度だけ出す。「リセット」は state を既定値へ戻して通常の初期一覧を再取得する。

## Boundaries & Constraints

**Always:** 保存キーは `sia:v1:screening:conditions` のみ（AD-11 登録制、他キー追加禁止）。envelope は `{version:1,payload:Array}`。読み出しは型検証し、version 不正／payload 不正／不正条件は既定（空配列）へフォールバック。ブラウザの利用不可／QuotaExceeded は例外にせず、保存失敗時は成功告知を出さない。保存対象は `FIELDS` の7条件のみで、sort／offsetは保存しない。条件比較はフィールド順に依存しない正規 fingerprint。重複時は元の保存を保持し、上書き／保持の選択 UI は出さず、`同じ条件が保存されています。` を一度だけ polite 告知。再利用はチップの `<button type="button">` でキーボード操作可能。チップ领域は htmx 差し替え対象外に置く。URL 情報源（Story 3.2）は維持し、state→URL 同期と popstate 復元を壊さない。リセットは `defaultState()`（条件空・symbol asc・offset 0）へ戻し publish する。JWT／API 契約は変更しない。

**Never:** 新規 localStorage キー、保存条件の DB／サーバ共有、保存条件の手動命名入力ダイアログ、保存時の上書き確認ダイアログ、エラー用 `role="alert"` チャンネルへの重複通知、0件状態をリセット状態として扱うこと、フラグメント内の告知領域への保存通知。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| SAVE_NEW | 条件入力済み・未保存 | envelope が保存され、チップが1つ増え `保存しました。` を告知 | 正常 |
| SAVE_DUP | 同一条件が既存 | 保存件数は増えず `同じ条件が保存されています。` を1回だけ告知、保存自体は成功扱い | 正常 |
| SAVE_EMPTY | 条件空 | 保存せず `条件を入力してください。` | 正常 |
| STORAGE_FAIL | `setItem` が QuotaExceeded | 例外を外へ出さず成功告知しない | graceful |
| LOAD_INVALID | version 99／payload オブジェクト／不正条件値／破壊 JSON | チップ0件の初期表示、画面崩れなし | fallback |
| REUSE_CHIP | チップを Enter／クリック | 条件・input が復元され offset 0 で再取得、URL に条件が反映 | 正常 |
| RESET | 条件入力済み＋ページ 2 | 条件空・既定 sort・offset 0 で初期一覧へ戻る | 正常 |

</intent-contract>

## Code Map

- `app/static/js/screening.js` — 既存の versioned in-memory state（`SCHEMA_VERSION` 19, `FIELDS` 20-28, `defaultState` 32, `validConditionValue` 42, `normalizeState` 59, `stateFromQuery` 85, `stateToQuery` 126, `createStore` 147, `buildQueryObject` 161, `readCondition` 191, `announce` 260, `announcementTarget` 268, `setBusy` 276, `install` 282-494）。保存 helpers と install 内の save/reset/chip ハンドラを追加。Node probe 用 `module.exports` 496-513 も更新。
- `app/templates/screening.html` — form 5-27。適用ボタン 25 の並びに保存／リセット、chip 領域と固定 live region を追加（htmx 対象 31-37 の外側）。
- `app/templates/partials/screening/results.html` — 既存の `data-screening-announcement` 13 は差し替えられるため保存通知には使わない。
- `app/static/js/dashboard.js` — `readEnvelope` 200-217 / `isValid` 231-265 / `EnvelopeStore.write` 273-283 / `announceIfChanged` 118-129 が versioned envelope・型検証・保存失敗時の最後の良状態の參考。
- `tests/unit/api/pages/test_screening_js.py` — `PROBE` 13-51 / `RUNTIME_PROBE` 151-228 と DOM スタブ 154-204。localStorage スタブは `tests/unit/api/pages/test_comparison_js.py:20-40`（map + 書き込み失敗フラグ）を流用。
- `tests/unit/api/pages/test_shell.py:531-564` — スクリーニング画面のマークアップ契約テストに save/reset/chip/live region を追加。

## Tasks & Acceptance

**Execution:**
- `app/static/js/screening.js` — 保存 envelope の read/write（型検証・QuotaExceeded 捕捉）、fingerprint、deterministic ラベル、save/reset/chip の DOM 配線、既存 publish との統合、export 追加 -- URL を情報源とする既存契約を壊さずに保存機能を載せる。
- `app/templates/screening.html` — `data-screening-save` / `data-screening-reset` / `data-screening-saved` / `data-screening-saved-announcement` を配置 -- 操作と告知を htmx 差し替え外で固定する。
- `tests/unit/api/pages/test_screening_js.py` — helper probe と install() DOM スタブ probe を拡張 -- I/O Matrix の全行を固定。
- `tests/unit/api/pages/test_shell.py` — マークアップと補助技術向け属性を検証 -- サーバ描画面の約束を固定。

**Acceptance Criteria:**
- Given 条件入力済みで未保存, when 保存を押す, then 登録キーに versioned envelope が書き込まれ保存済みチップが現れる。
- Given 同一条件が保存済み, when 再度保存する, then チップ数は変わらず `同じ条件が保存されています。` が一度だけ告知される。
- Given 破壊された localStorage 値, when 画面を開く, then 型検証で既定（空チップ）へフォールバックし画面が動く。
- Given 保存済みチップ, when キーボードで押す, then 条件が復元され offset 0 で再取得され URL が同期する。
- Given 条件とページ位置がある, when リセットを押す, then 既定 sort・条件空・offset 0 の初期一覧へ戻る。

## Spec Change Log

- 2026-11-26: ドラフト作成（baseline `98928c95`）。
- 2026-11-26: 保存条件チップ名を条件から自動生成と確定（ユーザー確認）。
- 2026-11-26: review 指摘 11 件＋verify 指摘 1 件を patch、status done。

## Review Triage Log

### 2026-11-26 — Review pass 1

- verdicts: 4 レイヤー（blind 11、edge-case high 3＋低、verification-gap、intent alignment）。同一根本原因は統合し、件数の重複計上はしない（レイヤーは severity を採点しない）。
- findings:
  - `[patch]` `[blind, edge, verification-gap]` `screening.js` — `Number()` 生保持の fingerprint が `10` / `10.0` / `1e1` を別条件扱い。数値正規化＋JS 固有構文（0x 等）拒否で canonical fingerprint に統一。
  - `[patch]` `[blind]` `screening.js` — `Date.parse` が `2024-02-30` を繰り上げる。ISO 往復比較で実暦日のみ受理（verify pass 2 で検証）。
  - `[patch]` `[blind, edge]` `screening.js` — 不正項目1件で payload 全体を破棄し再保存で既存条件の永続的喪失。不正項目のみスキップし有効条件を保持。
  - `[patch]` `[blind]` `screening.js` — envelope の label 改竄がそのまま表示。label を条件から常に再生成し、チップ再描画時フォーカスも復元。
  - `[patch]` `[blind, edge]` `screening.js` — 複数タブの古い savedList が他タブ の保存を上書き。`storage` リスナーで Chips を同期。
  - `[patch]` `[blind]` `screening.js` — 同一告知文の再代入で AT が再発話しない。`announce()` で空→再設定。
  - `[patch]` `[blind]` `screening.js` / `screening.html` — payload 内重複 fingerprint が重複チップを量産。読み出し時に排除。
  - `[patch]` `[blind]` `screening.html` / `app.css` — チップ集合に role が無く読み上げ先が不明、長ラベルが 26px 固定を破壊。`role=group`＋`aria-label`、`overflow/text-overflow` を追加。
  - `[patch]` `[verification-gap]` `tests/.../test_screening_js.py` — 空保存・初期描画・storage 同期・書き込み失敗・通知 dedupe が未検証。probe を拡張。
  - `[defer]` `[low]` 固定チップ名の手入力 UI（ユーザー選択で条件派生名に確定）。
  - `[defer]` `[low]` 実ブラウザ E2E（Node/DOM スタブで代替）。
  - `[note]` `[intent]` 保存操作自体は `publish()` せず再取得しない（件数・URL 変更なし）。リセット／チップ適用のみ publish。
  - `[note]` `[intent]` `per_min > per_max` 等はサーバ DTO 検証に委ねる（Story 3.1 契约維持）。

### 2026-11-26 — Verify pass 1 / pass 2

- pass 1 FAIL: 暦不正日付（`2024-02-30`）が JS 側で通りサーバ 422 になる。pass 2 で ISO 往復比較を追加し PASS。
- 独立 verifier 最終: full suite 1165 passed／targeted 18／node check／black・flake8 clean／alembic check clean／adversarial probe（破壊 envelope・重複・foreign key storage・quota）すべて PASS。

## Design Notes

保存条件の名前はユーザー入力させず、条件から決定的に生成する（例 `PER 8以下 / ROE 8以上`）。mockups の `短期割安` / `高ROE` はチップの見え方の例であり、命名 UI は story / EXPERIENCE.md に定義がないため、追加 UI を導入せず AC の「名前のチップ」を満たす（実装前の確認で「条件から自動生成」を選択）。generated 名は保存 envelope にも保持し、再読込で同じ表示になる。

## Auto Run Result

Status: done
Baseline: `98928c95d62d679d3527eb9da45bb3eaf73f6eab`
Blocking conditions: none

### Summary of implemented change

登録済み `sia:v1:screening:conditions` に versioned envelope で条件を保存し、条件派生名のチップから再利用可能にした。fingerprint は数値正規化と実暦日検証でサーバ DTO 契約と整合させ、破壊された payload は項目単位でスキップ。重複は告知のみで保存を成功扱いとし、`storage` イベントで他タブ更新を同期。リセットは `defaultState()` を publish して初期一覧へ戻す。localStorage 新規キーなし、URL 情報源契約を維持。

### Files changed

- `app/static/js/screening.js` — 保存 helper（read/write/validate/fingerprint/label）と install 内 save/reset/chip/storage 配線、告知 dedupe。
- `app/templates/screening.html`, `app/static/css/app.css` — 保存／リセット／チップ／固定 live region、a11y group と overflow ガード。
- `tests/unit/api/pages/test_screening_js.py`, `test_shell.py` — helper probe／install() DOM probe／描画契约。
- `_bmad-output/implementation-artifacts/spec-3-3-*.md`, `sprint-status.yaml` — spec Finalize。

### Review findings breakdown

- patch: 11 件（review pass 1）＋ 1 件（verify pass 1 の暦日付）＝12 件。
- defer: 2 件（手入力命名 UI、実ブラウザ E2E）。
- reject: なし（命名はユーザー選択で条件派生に確定）。
- false: なし。

Follow-up review: false。verify pass 1 の FAIL を patch し pass 2 で PASS。

### Verification performed

- `poetry run pytest -o addopts='' -q -n auto tests/unit/` — 1165 passed。
- targeted 18／shell 28、node --check、black --check、flake8 clean、alembic check clean。
- 独立 verifier: verify pass 1 FAIL → pass 2 PASS（adversarial probe 含む）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/api/pages/test_screening_js.py tests/unit/api/pages/test_shell.py` -- expected: 全テスト green。
- `poetry run pytest tests/unit/` -- expected: 全 unit green（既存 1158 件＋追加分）。
- `node --check app/static/js/screening.js` -- expected: exit 0。
- `poetry run flake8 --config=.flake8-tests tests/unit/api/pages/` / `black --check` -- expected: clean。
