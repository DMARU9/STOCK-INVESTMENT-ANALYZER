---
title: '不要物の削除'
type: 'chore'
created: '2026-11-24'
status: 'draft'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/AGENTS.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** リポジトリには実験用スクリプト・古い pre-commit ログ・deprecated スクリプトが残り、開発者はどれが現役か判断できない。加えて古いパスを参照するドキュメントがあり、ガイドに従うと存在しないファイルへ誘導される。

**Approach:** 明示的に不要と判断したファイル・ディレクトリを削除し、削除対象を参照するドキュメントを現在の実装テストの場所へ書き換える。E2E の実 API 方針と `scripts/dataabseUtil/` は対象外。

## Boundaries & Constraints

**Always:** バージョン管理下の削除であること（`git status` で確認可能）。docs の参照先は実際に存在するファイルパスであること。E2E テストの実 API / 実 DB 方針は維持。`pyproject.toml` の `work/` 除外設定（black exclude / isort skip）は削除して整理する（ユーザー決定 2026-11-24）。

**Never:** `scripts/dataabseUtil/` と `app/` 配下のコードの削除・変更。削除対象外のファイルの削除。E2E テストのモック化。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| ドキュメント参照の更新 | `docs/tasks/nikkei225_implementation_guide.md` の `work/test_nikkei225*.py` 参照 | 対応する実装テストのパス（`tests/` 配下）を参照 | N/A |
| 削除対象の不在確認 | `work/`, `precommit_output.txt`, `scripts/deprecated/` | `git status` に削除が表示され、`find` で存在しない | N/A |

</frozen-after-approval>

## Code Map

- `work/` -- 実験用スクリプト群（13 ファイル、320KB、`data.json` 242KB 含む）。コードから参照されるのは `work/edinet_temp` のみで、gitignore 済みの生成先（実体なし）。
- `precommit_output.txt` -- pre-commit の実行ダンプ（388KB）。参照元なし。
- `scripts/deprecated/` -- 旧 import / splits スクリプト + CSV（12KB）。参照元なし。
- `docs/tasks/nikkei225_implementation_guide.md:40-41,58` -- `work/test_nikkei225.py` / `work/test_nikkei225_max_period.py` を参照。
- `docs/tasks/v0.8.1_issue.md:217` -- 既に存在しない `work/yfinance_data_investigation.md` を参照（履歴ドキュメント、更新対象外）。
- `pyproject.toml:64-74` -- black の exclude / isort の skip に `work/` が残る。削除後に整理する（ユーザー決定 A、frozen block に反映済み）。
- `app/services/data_synchronization/market_data/edinet/download_service.py:41` / `app/api/dependencies/services.py:307` -- `work_dir` 既定値 `work/edinet_temp` は動的に作られる生成先。変更しない。
- `tests/e2e/test_nikkei225_e2e.py`, `tests/unit/services/market_data/nikkei225/test_nikkei225_components_service.py` 等 -- ドキュメント参照の置換先候補（実装テスト）。

## Tasks & Acceptance

**Execution:**
- [ ] `work/` -- ディレクトリ全体を削除 -- ユーザー承認済みの不要物。
- [ ] `precommit_output.txt` -- ファイルを削除 -- 古いツール実行ログ。
- [ ] `scripts/deprecated/` -- ディレクトリ全体を削除 -- ユーザー承認済みの旧スクリプト。
- [ ] `docs/tasks/nikkei225_implementation_guide.md` -- `work/` 参照を実装テストの場所へ置換 -- 削除後のリンク切れを防ぐ。
- [ ] `pyproject.toml` -- `work/` の black exclude / isort skip を整理 -- ユーザー決定 A（frozen block に反映済み）。

**Acceptance Criteria:**
- Given 削除前のツリー状態, when 指定ファイルを削除した後 `git status --short` を実行, then `work/`, `precommit_output.txt`, `scripts/deprecated/` の削除が表示される。
- Given 削除後, when `docs/tasks/nikkei225_implementation_guide.md` の `work/` 文字列を grep, then 参照が残っていない。
- Given 置換後のドキュメント, when 記載されたパスを `find` で確認, then 実在するテストファイルを指している。
- Given E2E テスト設定, when 差分を確認, then 実 API / 実 DB に関する記述・設定に変更がない。

## Implementation Notes

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `git status --short` -- 期待: 3 対象の削除とドキュメント変更が表示される。
- `grep -rn 'work/' docs/tasks/nikkei225_implementation_guide.md` -- 期待: マッチなし。
- `find tests -type f -name '*nikkei225*'` -- 期待: ドキュメントの置換先パスが存在する。

**Manual checks (if no CLI):**
- 差分レビューで `scripts/dataabseUtil/` と `app/` が含まれていないことを確認する。
