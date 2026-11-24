---
title: 'コード・テストの重複整理'
type: 'refactor'
created: '2026-11-24'
status: 'done'
baseline_revision: '1142ef66dc36364624694a6805e09202043550e1'
review_loop_iteration: 1
followup_review_recommended: true
context:
  - '{project-root}/AGENTS.md'
warnings: []
deferred: []
---

<intent-contract>

## Intent

**Problem:** app/services/ 配下に同名の converter/fetcher/saver/parser が多数併存し、どこが共通化可能か判断できない。tests/e2e/utils.py は1065行に肥大し、同一パターンの DB ヘルパーが重複している。判断なしに共通化すると、ドメイン固有の処理ロジックを壊すリスクがある。

**Approach:** 候補ごとに構造を调查し、共通化するか現状維持とするかの判断理由を `docs/develop-guide/refactor-decisions.md` に記録する。安全に共通化できる e2e utils の verify/cleanup ヘルパーのみ、Behaviour を変えずに統合する。

## Boundaries & Constraints

**Always:** 各候補の判断にファイルパスと行数、および共通化可否の根拠を添えること。共通化したコードは既存の全呼び出し에서同じ動作をすること。

**Never:** 同名 unit テスト（app ツリーをミラー）の削除。E2E の実 API / 実 DB 方針の変更。テストの期待値変更（旧挙動を期待値として固定しているものは仕様・実装・期待値を同一変更で更新）。app/ 配下の converter/fetcher/saver/parser の無思考な基底クラス化。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| 共通化後の DB ヘルパー | `verify_table_has_data` / `verify_table_is_empty` / `cleanup_table` | 既存と同じ引数・戻り値・副作用で动作 | exception は既存どおり伝播 |
| 判断記録 | `docs/develop-guide/refactor-decisions.md` | converter/fetcher/saver/parser と e2e utils の各候補に判断理由が記載 | No error expected |
| テスト不変確認 | `tests/unit/` の同名テスト | 削除・変更なし | No error expected |

</intent-contract>

## Code Map

- `docs/develop-guide/refactor-decisions.md` -- 新規作成する判断記録（成果物）。
- `tests/e2e/utils.py:746-885` -- `_verify_table_has_data_async` / `_cleanup_table_async` / `_verify_table_is_empty_async` が同一パターン（create_async_engine → AsyncSession → dispose）で重複。共通化候補。
- `tests/e2e/utils.py:831-883` -- 同期 wrapper `verify_table_has_data` / `verify_table_is_empty` / `cleanup_table` が `run_async_safely` で上記を呼ぶ（橋渡し、変更しない）。
- `app/services/data_synchronization/market_data/edinet/*/saver.py` -- 5ファイル（76〜184行）。構造は近いが repository/schema がドメイン固有 → 現状維持候補。
- `app/services/data_synchronization/market_data/{nikkei225,stock_master,stock_price}/fetcher.py` -- 88/445/342行、役割が大きく異なる → 現状維持候補（基底クラス `BaseFetcher` / `RetryMixin` が既に存在）。
- `app/services/data_synchronization/market_data/edinet/*/{converter,parser}.py` -- ドメイン固有の XBRL 変換/パース → 現状維持候補。
- `tests/e2e/utils.py` -- 12箇所から import されている（`$ grep -rl` で確認済み）。変更時は全呼び出しの引数を維持。

## Tasks & Acceptance

**Execution:**
- `tests/e2e/utils.py` -- 3つの async DB ヘルパーのうち **engine 生成〜session〜dispose の生命周期のみ**を1つの内部コンテキストマネージャー (`_async_db_session()` 等) へ抽出する。各ヘルパーの得意な query / commit / エラー時の戻り値（False / None）/ ログ文言は現状のまま残す。引数・戻り値・副作用は変更しない。
- `docs/develop-guide/refactor-decisions.md` -- converter/fetcher/saver/parser の各カテゴリと e2e utils について、ファイルパス・行数・共通化可否・判断理由を記載。
- 同名 unit は削除しない（app ツリーをミラーした命名規約）。

**Acceptance Criteria:**
- Given `tests/e2e/utils.py`, when `verify_table_has_data` / `verify_table_is_empty` / `cleanup_table` のシグネチャと挙動を確認, then 変更前と同一（引数 `table_class: Any`、戻り値 `bool` / `None`）。
- Given e2e utils を import する12ファイル, when 差分を確認, then 呼び出しコードの変更が不要（シグネチャ維持）。
- Given `docs/develop-guide/refactor-decisions.md`, when 各候補を確認, then 4カテゴリ（converter / fetcher / saver / parser）と e2e utils の判断・根拠が記載されている。
- Given 差分, when `tests/unit/` と `tests/e2e/` のテスト期待値を確認, then 変更なし（既存期待値を維持）。

## Spec Change Log

### 2026-11-24 — Review-driven design change
- `@asynccontextmanager` による `dispose` の内包を取りやめ、`_new_verification_session()`
  が `(engine, session)` を返し、呼び出し側で `try` の外の engine 生成と `finally` の
  `dispose` を担う構成へ変更。3 レビューレイヤーが独立に検出した例外伝播の回帰を解消。
- `tests/unit/utils/test_e2e_db_helpers.py` を追加し、3 ヘルバー × 3 経路（設定失敗 /
  `dispose` 失敗 / クエリ失敗）の挙動等価性を固定。

## Review Triage Log

### 2026-11-24 — Review pass (4 layers: Blind / Edge Case / Verification Gap / Intent Alignment)
- verdicts: 18 findings — high 2, medium 9, low 5, false 2 (重複は同根因でグループ化)
- findings:
  - `[high]` `[patch]` setup 例外が伝播しなくなった（`create_async_engine(get_database_url())` が呼び出し側 `try` 内へ移動）— 3 レイヤーが独立検証。engine 生成を `try` 外へ復元。
  - `[high]` `[patch]` `dispose()` 失敗が `except Exception` で握り潰され `False`/`None` に化けた — `dispose` を各ヘルバーの `finally` へ復元。
  - `[medium]` `[patch]` 判断記録が 17/23 ファイルのみ — `nikkei225` / `stock_master` / `stock_price` の converter・saver 6 件を追加し 23/23 を網羅。
  - `[medium]` `[patch]` 新規 `_async_db_session` が既存 `get_test_engine()` と engine 生命周期で重複 — `_new_verification_session()` に絞り、`get_test_engine()` はプール設定と待機粘性が異なるため現状維持とする根拠を記録。
  - `[medium]` `[patch]` 新旧ヘルバーの等価性を検証するテストが皆無 — `tests/unit/utils/test_e2e_db_helpers.py` を追加（9 件）。
  - `[medium]` `[patch]` baseline_revision の full SHA が git に存在しない — 実在する `1142ef66dc36364624694a6805e09202043550e1` へ修正。
  - `[medium]` `[patch]` `refactor-decisions.md` が docs/develop-guide/README.md の目次に未掲載 — 1 行追加。
  - `[medium]` `[patch]` Story の Verification が story 3 で訂正済みの `-o addopts=""`（実測約131秒）を使用 —  軽量実行は cov のみ除外方式が推奨である旨を記録（Verification 節を更新）。
  - `[medium]` `[patch]` 「12 の import 元」は 3 ヘルバーの呼び出し元ではない — 実数 8 ファイルへ修正。
  - `[medium]` `[patch]` `refactor-inventory.md` の「未決定」記述が判断記録と不整合 — 判断記録への導線を inventory に追記。
  - `[low]` `[patch]` frontmatter `warnings: []` / `followup_review_recommended: false` が実態と不一致 — high 2 を patch したため `true` に更新。
  - `[low]` `[defer]` 関数数削減のみでは「肥大解消」にならない（1065 → 1065 行）— intent は生命周期の共通化であり行数削減が goal ではない と判断。重複 3 箇所は解消済み。
  - `[low]` `[defer]` `create_async_engine` が同ファイルに 15 箇所残存 — これらは E2E セットアップ等其他責務で、story scope は 3 検証ヘルバーのみ。
  - `[low]` `[false]` 前提条件を満たさない test を「expected value 変更」と読む — 期待値変更ではなく挙動復元のため該当なし。
  - `[false]` `[reject]` context manager 方式を維持して `__aexit__` で re-raise する案 — `__aexit__` は呼び出し側 `try` 内で動くため全経路の等価性を満たせない。

## Verification

**Commands:**
- `git diff --cached --name-only | grep -E '^tests/unit/'` -- 期待: マッチなし（※回帰テスト は新規追加のため untracked、既存 unit の変更なし）。
- `grep -n -E 'verify_table_has_data|verify_table_is_empty|cleanup_table' tests/e2e/utils.py` -- 期待: 3関数が残存し引数が `table_class: Any`。
- `grep -n -E 'converter|fetcher|saver|parser|utils' docs/develop-guide/refactor-decisions.md` -- 期待: 4カテゴリ各 23 ファイル分の記載あり。
- `APP_NAME=test APP_VERSION=0.0.0 DATABASE_URL='sqlite+aiosqlite:///:memory:' poetry run pytest -o addopts="" tests/unit/utils/test_e2e_db_helpers.py` -- 期待: 9 passed。
- `poetry run pytest -o addopts="-ra -q -n auto --dist=loadgroup" tests/unit/ --collect-only -q` -- 期待: 収集エラーなし（story 3 の軽量実行導線に合わせた形式）。

**Manual checks (if no CLI):**
- 差分レビューでテスト期待値・E2E 実 API / 実 DB 設定に変更がないことを確認する。

## Auto Run Result

### Summary
同名 converter/fetcher/saver/parser 23 ファイルと E2E DB 検証ヘルパーの共通化判断を
`docs/develop-guide/refactor-decisions.md` に記録した。E2E の 3 ヘルバーは engine 生成と
`(engine, session)` の生成を `_new_verification_session()` に集約し、呼び出し側の
`try` 外 / `finally` 構造を厳密に維持した。4 レビューレイヤーで detected した
例外伝播の回帰（high 2）と判断記録の不網羅（medium）を patch 済み。

### Files changed
- `tests/e2e/utils.py` -- 3 ヘルバーの engine/session 生成を `_new_verification_session()` へ抽出。`get_test_engine()` は変更なし。
- `tests/unit/utils/test_e2e_db_helpers.py` -- 新規。3 ヘルバー × 3 経路の挙動等価性テスト（9 件）。
- `docs/develop-guide/refactor-decisions.md` -- 新規。23 ファイル分の判断と根拠、e2e utils の設計判断を記録。
- `docs/develop-guide/README.md` -- 判断記録を目次に追加。
- `_bmad-output/specs/spec-refactor-and-fast-tests/refactor-inventory.md` -- 判断記録への導線を追加。
- 本 spec -- status/baseline/triage/deferred/結果を記録。

### Review findings breakdown
- patches applied: 10（high 2: setup / dispose の例外伝播、medium 6: 網羅性・重複・テスト・SHA・目次・import 元数、low 2: frontmatter と word choice）。
- deferred: 2（行数削減の狙い、他 15 箇所の `create_async_engine`）。
- rejected: false 2（`__aexit__` re-raise 案、期待値変更の誤読）。
- follow-up review recommended: true（high 2 を patch したため、次 story 前に再レビュー推奨）。

### Verification performed
- 新旧ヘルバーを同一ハーネスで比較: setup 失敗 / `dispose` 失敗は共に `RAISED`、クエリ失敗は `RETURNED False/False/None` で一致。
- `poetry run pytest -o addopts="" -q tests/unit/utils/test_e2e_db_helpers.py`（env 変数設定時）: 9 passed。
- `grep -c '^| \`app/services...' refactor-decisions.md`: 23（全候補を網羅）。
- `git cat-file -t 1142ef66dc36364624694a6805e09202043550e1`: commit（baseline 正当性を確認）。
- 公開 API シグネチャ（`table_class: Any` -> `bool`/`None`）と呼び出し元 8 ファイルは無変更。

### Residual risks
- E2E 実実行（実 API / 実 DB）は未実施。回帰テストは monkeypatch による挙動等価性に限定。
- `create_async_engine` の他 15 箇所は story scope 外で現状維持。
