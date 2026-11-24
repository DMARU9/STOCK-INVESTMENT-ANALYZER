---
title: '不要物の削除'
type: 'chore'
created: '2026-11-24'
status: 'done'
baseline_revision: '9e97079751acf916b9b6386bc6df122273fcecda'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/AGENTS.md'
warnings: []
deferred:
  - summary: >-
      precommit_output.txt を .gitignore に追加していない
    evidence: |-
      refactor-inventory.md は「削除して gitignore 対象にするのが安全」と推奨。intent は削除のみで gitignore は言及なし。後続のドキュメント整備スコープで対応可能。
    location: .gitignore
    severity: low
  - summary: >-
      削除した EDINET プロトタイプの XBRL ロジックの app への移植確認が未実施
    evidence: |-
      app/ に DilutedEarningsPerShareSummaryOfBusinessResults tag の使用なし。削除はユーザー承認済みで実害未確認。必要なら別スコープで調査。
    location: scripts/deprecated/
    severity: medium (unverified)
  - summary: >-
      scripts/deprecated/stock_splits.csv の約100行の履歴データが DB に保全されているか未確認
    evidence: |-
      現役 importer (import_stock_splits_from_csv) は存続するが、DB 内容を確認する手段がこの diff にない。承認済み削除のため defer。
    location: scripts/deprecated/stock_splits.csv
    severity: medium (unverified)
---

<intent-contract>

## Intent

**Problem:** リポジトリには実験用スクリプト・古い pre-commit ログ・deprecated スクリプトが残り、開発者はどれが現役か判断できない。加えて古いパスを参照するドキュメントがあり、ガイドに従うと存在しないファイルへ誘導される。

**Approach:** 明示的に不要と判断したファイル・ディレクトリを削除し、削除対象を参照するドキュメントを現在の実装テストの場所へ書き換える。E2E の実 API 方針と `scripts/dataabseUtil/` は対象外。

## Boundaries & Constraints

**Always:** バージョン管理下の削除であること（`git status` で確認可能）。docs の参照先は実際に存在するファイルパスであること。E2E テストの実 API / 実 DB 方針は維持。`pyproject.toml` の `work/` 除外設定（black exclude / isort skip）は削除して整理する（ユーザー決定 2026-11-24）。

**Never:** `scripts/dataabseUtil/` と `app/` 配下のコードの削除・変更。削除対象外のファイルの削除。E2E テストのモック化。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| ドキュメント参照の更新 | `docs/tasks/nikkei225_implementation_guide.md` の `work/test_nikkei225*.py` 参照 | 対応する実装テストのパス（`tests/` 配下）を参照 | No error expected |
| 削除対象の不在確認 | `work/`, `precommit_output.txt`, `scripts/deprecated/` | `git status` に削除が表示され、`find` で存在しない | No error expected |

</intent-contract>

## Code Map

- `work/` -- 実験用スクリプト群（13 ファイル、320KB、`data.json` 242KB 含む）。コードから参照されるのは `work/edinet_temp` のみで、gitignore 済みの生成先（実体なし）。
- `precommit_output.txt` -- pre-commit の実行ダンプ（388KB）。参照元なし。
- `scripts/deprecated/` -- 旧 import / splits スクリプト + CSV（12KB）。参照元なし。
- `docs/tasks/nikkei225_implementation_guide.md:40-41,58` -- `work/test_nikkei225.py` / `work/test_nikkei225_max_period.py` を参照。
- `docs/tasks/v0.8.1_issue.md:217` -- 既に存在しない `work/yfinance_data_investigation.md` を参照（履歴ドキュメント、更新対象外）。
- `pyproject.toml:64-74` -- black の exclude / isort の skip に `work/` が残る。削除後に整理する（ユーザー決定 A、intent-contract に反映済み）。
- `app/services/data_synchronization/market_data/edinet/download_service.py:41` / `app/api/dependencies/services.py:307` -- `work_dir` 既定値 `work/edinet_temp` は動的に作られる生成先。変更しない。
- `tests/e2e/test_nikkei225_e2e.py`, `tests/unit/services/market_data/nikkei225/test_nikkei225_components_service.py` 等 -- ドキュメント参照の置換先候補（実装テスト）。

## Tasks & Acceptance

**Execution:**
- `work/` -- ディレクトリ全体を削除 -- ユーザー承認済みの不要物。
- `precommit_output.txt` -- ファイルを削除 -- 古いツール実行ログ。
- `scripts/deprecated/` -- ディレクトリ全体を削除 -- ユーザー承認済みの旧スクリプト。
- `docs/tasks/nikkei225_implementation_guide.md` -- `work/` 参照を実装テストの場所へ置換 -- 削除後のリンク切れを防ぐ。
- `pyproject.toml` -- `work/` の black exclude / isort skip を整理 -- ユーザー決定 A（intent-contract に反映済み）。

**Acceptance Criteria:**
- Given 削除前のツリー状態, when 指定ファイルを削除した後 `git status --short` を実行, then `work/`, `precommit_output.txt`, `scripts/deprecated/` の削除が表示される。
- Given 削除後, when `docs/tasks/nikkei225_implementation_guide.md` の `work/` 文字列を grep, then 参照が残っていない。
- Given 置換後のドキュメント, when 記載されたパスを `find` で確認, then 実在するテストファイルを指している。
- Given E2E テスト設定, when 差分を確認, then 実 API / 実 DB に関する記述・設定に変更がない。

## Spec Change Log

## Review Triage Log

### 2026-11-24 — Review pass
- verdicts: 13 findings — high 0, medium 1, low 5, false 7, maybe-false 0 (grouped from 4 layers: blind-hunter 10, edge-case 1, verification-gap 0, intent-alignment descriptive 2)
- findings:
  - `[low]` `[patch]` `.gitignore:61-64` に削除済み `work/edinet_api_test/*` と `work/db/*.db` の ignore ルールが残存（Edge Case + Blind #3 を同根因でグループ化） — 確認済み、直接将我行で削除（`work/edinet_temp` は実行時生成先のため維持）。
  - `[low]` `[patch]` `docs/tasks/nikkei225_implementation_guide.md:40-41` の2箇条が同一の `test_fetcher.py` を指し冗長 — 確認済み、異なるアスぺクトを区別する説明に直接修正。
  - `[medium]` `[patch]` 同ガイド:52 の `max_period=None → yf.download("^N225")` という記述が、`test_fetcher.py:99` が `period=="max"` を assert する実装と矛盾 — 確認済み、1行を正しい記述へ修正。
  - `[low]` `[defer]` `precommit_output.txt` が `.gitignore` に追加されていない — 確認済みだが intent は「削除」のみで gitignore は言及なし、後続のドキュメント整備スコープで対応。
  - `[low]` `[false]` 補足セクションのパスがインデントされたコードブロックになっている — 元ファイルでも同じ形式で、scoped intent は `work/` 参照の置換であり書式変更ではない。
  - `[low]` `[false]` 置換が markdown link でない（R3）— intent の「リンクに置換」はパス参照の意味であり、hyperlink を必須とする root cause なし。
  - `[low]` `[false]` 仕様の Verification `find tests -name '*nikkei225*'` が置換先を直接検証しない — 実際には verifier が `test -f` で両ファイルを存在確認しており、hole は実在しない。
  - `[low]` `[false]` 仕様 Code Map の置換先候補と実パスが不一致 / checkbox 削除 / `<intent-contract>` への書き換え — build-auto pipeline が spec frontmatter と contract を管理する動作であり、実装の defect ではない（agent-context ファイルへの修正は defer ルールにも該当）。
  - `[maybe-false]` `[defer]` 削除した EDINET プロトタイプの XBRL ロジック（`DilutedEarningsPerShareSummaryOfBusinessResults`）が app に移植済みか — app に当該 tag なし。削除はユーザー承認済みで data loss の実害は確認されず、必要なら別スコープで調査。
  - `[maybe-false]` `[defer]` `scripts/deprecated/stock_splits.csv` の 100 行履歴データが DB に保全されているか — importer は現存、DB 内容を確認する手段がこの diff になく、未確認。承認済み削除のため defer。
  - `[false]` `[reject]` 仕様 success surface が updated されている（Verification 文言変更）— build-auto が spec を管理するPipeline動作であり、code defect ではない。

## Verification

**Commands:**
- `git status --short` -- 期待: 3 対象の削除とドキュメント・設定変更が表示される。
- `grep -rn 'work/' docs/tasks/nikkei225_implementation_guide.md` -- 期待: マッチなし。
- `find tests -type f -name '*nikkei225*'` -- 期待: ドキュメントの置換先パスが存在する。

**Manual checks (if no CLI):**
- 差分レビューで `scripts/dataabseUtil/` と `app/` が含まれていないことを確認する。


## Auto Run Result

### Summary

不要物 3 対象（`work/`、`precommit_output.txt`、`scripts/deprecated/`）を削除し、参照切れしたドキュメントとツール設定を整理した。レビューで3件の軽微な不整合（.gitignore 残骸、docs の冗長箇条書き、`max_period=None` の記述）を検出し、パッチ修正した。E2E の実 API / 実 DB 方針と `scripts/dataabseUtil/` は変更していない。

### Files changed

- `work/` (13 files) -- 実験用スクリプト群と 242KB の JSON、削除。
- `precommit_output.txt` -- 古い pre-commit ログ、削除。
- `scripts/deprecated/` (2 files) -- 旧 import/splits スクリプトと CSV、削除。
- `docs/tasks/nikkei225_implementation_guide.md` -- `work/` 参照を実在する unit テストへ置換、`max_period` 説明を実装に合わせて修正。
- `pyproject.toml` -- black exclude と isort skip から `work/` を削除。
- `.gitignore` -- 削除済み `work/` ツリーの ignore ルール4行を削除（レビュー patch）。
- 本 spec -- status/baseline/triage/deferred/結果を記録。

### Review findings breakdown

- patches applied: 3（.gitignore 残骸 [low]、docs 2箇条の冗長 [low]、max_period=None 記述の矛盾 [medium]）。
- deferred: 3（precommit_output.txt の gitignore 追加、EDINET ロジック移植確認、stock_splits.csv 保全確認）。
- rejected: false 7（hyperlink 必須ではない、Verification find は補完済み、spec 形式変更はパイプライン動作 など）。
- follow-up review recommended: false（この pass の patched は high 0 / medium 1 のみで、2件以上の medium に達しない）。

### Verification performed

- `git status --short`: 3 対象の削除と docs / pyproject / .gitignore の変更を確認。
- `grep 'work/' docs/tasks/nikkei225_implementation_guide.md`: マッチ 0。
- `test -f` で置換先 2 ファイルの存在を確認。
- Python `tomllib` で pyproject.toml の parse を確認（`black: line-length only`, `isort skip: [".git/", ".venv/"]`）。
- `git diff --cached --name-only` で `app/` と `scripts/dataabseUtil/` が無変更であることを確認。
- レビュー patch 後: `test_fetcher.py` の unit テスト 10件すべてパス（環境変数設定が必要だったがリポジトリ変更なし）。
- 再検証: `.gitignore` の古い4行が削除済み、docs の2箇条が別アスペクトを記述、`max_period=None` が `period="max"` に修正済みを確認。

### Residual risks

- 削除した `scripts/deprecated/stock_splits.csv` の履歴データが DB に保全されているかは未確認（deferred）。
- 削除した EDINET プロトタイプの XBRL ロジックが app に移植済みかは未確認（deferred）。
