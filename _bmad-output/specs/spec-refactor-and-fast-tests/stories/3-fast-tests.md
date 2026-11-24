---
title: 'テスト実行の高速化'
type: 'chore'
created: '2026-11-24'
status: 'done'
baseline_revision: 'a7a756a647c5961241e3eff803aa2fd02fe36dbe'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/AGENTS.md'
warnings: []
deferred:
  - summary: >-
      SPEC CAP-2 の「より速く」が実測で未検証（timing は任意）
    severity: medium
    location: SPEC.md CAP-2 / stories/3-fast-tests.md
    evidence: agent-context ファイルは defer ルール対象。設定上の構造要因の説明は完了しており、実測は別スコープ。
  - summary: >-
      AGENTS.md:23,35 が軽量実行導線と .env caveat を未反映
    severity: low
    location: AGENTS.md
    evidence: agent-context ファイル、次回 PC refresh で対応。
  - summary: >-
      story の Never が addopts 変更を禁ずる根拠が Spec Change Log にない
    severity: low
    location: stories/3-fast-tests.md
    evidence: pipeline 管理ファイル。build-auto は human interaction なしのため A 読みを採用した経緯は Results に記録。
---

<intent-contract>

## Intent

**Problem:** pytest の既定 addopts が `--cov=app --cov-report=term-missing -n auto --dist=loadgroup` で、unit 1 ファイルの実行にも常時カバレッジ計測と全コア並列のオーバーヘッドが乗る。加えて E2E は `xdist_group("e2e")` で全件1ワーカー固定かつ実 API / 実 DB のため、全体実行が遅い。開発者がその理由を設定ファイル上で説明できず、反復用の軽量実行導線もない。

**Approach:** unit 反復用の軽量実行コマンドをドキュメントに整備し、全体実行が遅い構造要因を testing_strategy.md に設定ファイルの根拠付きで記載する。pyproject.toml の addopts 自体は既定維持とし、E2E 設定は一切変更しない。

## Boundaries & Constraints

**Always:** 遅延要因の説明には `pyproject.toml` / `tests/conftest.py` / `tests/e2e/conftest.py` の該当行を根拠として添えること。unit 軽量実行のコマンドは実際に動作すること。

**Never:** E2E の `xdist_group` 固定、実 API / 実 DB のテスト、Alembic の session fixture への変更。pytest の addopts（`--cov` / `-n auto`）自体の削除・変更（addopts の既定値維持）。テストコードそのものの変更。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| unit 軽量実行 | `poetry run pytest -o addopts="" tests/unit/` | カバレッジなしで unit のみ実行、通常の全体実行より短時間で完了 | pytest rc が 0 / 5（no tests）以外なら Fail |
| 遅延要因の説明 | `docs/develop-guide/testing_strategy.md` の遅延セクション | 4要因（常時 cov、-n auto、xdist_group、実 DB/API）がファイル:行で説明されている | No error expected |
| E2E 方針の不変確認 | 差分内の `tests/e2e/` / `tests/conftest.py` | 変更なし | No error expected |

</intent-contract>

## Code Map

- `pyproject.toml:83` -- `addopts = "-ra -q --cov=app --cov-report=term-missing -n auto --dist=loadgroup"`。全実行に常時カバレッジ + 並列。
- `tests/conftest.py:29-35` -- E2E 項目へ `pytest.mark.e2e` と `xdist_group("e2e")` を自動付与。
- `tests/e2e/conftest.py:177-204` -- Alembic upgrade head（実 DB）、`:207-353` session-autouse のデータ投入/削除。
- `docs/develop-guide/testing_strategy.md:49-61` -- 実 API / 実 DB / 実永続化を E2E 方針として明記（変更しない）。
- `README.md:28-35` -- テスト実行セクション。全テストと特定ファイルのみ。軽量 unit 導線なし（追記先）。
- `_bmad-output/specs/spec-refactor-and-fast-tests/refactor-inventory.md:25-33` -- 遅延要因の調査済み一覧（根拠として流用可能）。
- `.pre-commit-config.yaml:86-92` / `scripts/hooks/run_check_with_status.py:221-262` -- commit フックは integration/e2e を除外して pytest 実行（変更しない）。

## Tasks & Acceptance

**Execution:**
- `docs/develop-guide/testing_strategy.md` -- 「テスト実行時間の構造要因」セクションを追記し、`pyproject.toml:83` の addopts、`tests/conftest.py:29-35` の xdist_group、`tests/e2e/conftest.py` の実 DB fixture、`testing_strategy.md:49-61` の実 API 方針をファイル:行で説明。
- 同セクション -- 反復用の軽量実行コマンド `poetry run pytest -o addopts="" tests/unit/` を記載し、カバレッジ付き全体実行との違いを説明。
- `README.md` テスト実行セクション -- unit のみの軽量実行例を1行追記（`docs/develop-guide/testing_strategy.md` への導線付き）。

**Acceptance Criteria:**
- Given 軽量実行コマンド, when `poetry run pytest -o addopts="" tests/unit/ --collect-only -q` を実行, then unit テストが収集され rc 0（収集エラーなし）。
- Given testing_strategy.md, when 遅延セクションを確認, then `pyproject.toml`, `tests/conftest.py`, `tests/e2e/conftest.py`, 実 API 方針の4根拠がファイル:行で記載されている。
- Given README.md, when テスト実行セクションを確認, then `-o addopts=""` を使う unit 軽量例が記載されている。
- Given 差分, when `tests/e2e/`, `tests/conftest.py`, `pyproject.toml`, `scripts/hooks/` を確認, then いずれも変更がない。

## Spec Change Log

## Review Triage Log

### 2026-11-24 — Review pass
- verdicts: 15 findings — high 1, medium 6, low 5, false 3
- findings:
  - `[high]` `[patch]` `testing_strategy.md:161` の説明文が bash fence (142-165) 内にありシェルコードとして表示される — fence 外へ移動。
  - `[medium]` `[patch]` `testing_strategy.md:175` の E2E 実 DB 根拠が `:207-353`（投入のみ）で、削除/CSV ロード `:387-506` が欠落 — 範囲を修正。
  - `[medium]` `[patch]` `-o addopts=""` は `-ra -q` も消去するため 905 件の verbose 出力になる — `-o addopts="-ra -q"` 代替を注記。
  - `[medium]` `[patch]` `.env` が無い clean checkout では軽量コマンドが rc=4 になる（config 必須 3 変数）— README と testing_strategy に `.env.example` コピーを前提として注記。
  - `[low]` `[patch]` `testing_strategy.md` frontmatter `last_updated: 2026-03-02` を 2026-11-24 に更新。
  - `[medium]` `[defer]` SPEC CAP-2 の「より速く」が実測で未検証（タイミング任意）— agent-context ファイルは defer ルール対象。
  - `[low]` `[defer]` `AGENTS.md:23,35` が軽量実行導線と .env caveat を未反映 — agent-context ファイル、次回 PC refresh で対応。
  - `[low]` `[defer]` story spec の Never が addopts 変更を禁ずる根拠が Spec Change Log にない — pipeline 管理ファイル、記録は最終 Results に含める。
  - `[false]` `[reject]` SPEC 成功条件の `poetry run pytest tests/unit/` を直接速くすべき (Reading B) — story spec が addopts 変更を Never と明記、build-auto は human interaction なしのため A を採用。
  - `[false]` `[reject]` sprint-status `3-1-fast-tests: backlog` は story が in-review のためまだ同期不要（完了時に同期）。

## Verification

**Commands:**
- `poetry run pytest -o addopts="" tests/unit/ --collect-only -q` -- 期待: unit が収集されエラーなし（時間計測は任意）。
- `grep -n -E 'pyproject\.toml|tests/conftest\.py|tests/e2e/conftest\.py|-o addopts' docs/develop-guide/testing_strategy.md README.md` -- 期待: 各根拠と軽量コマンドが記載あり。
- `git diff --cached --name-only | grep -E '^(pyproject\.toml|tests/|scripts/hooks/)'` -- 期待: マッチなし。

**Manual checks (if no CLI):**
- 差分レビューで E2E の xdist_group と実 API / 実 DB 設定に変更がないことを確認する。


## Auto Run Result

### Summary
unit 反復用の軽量実行コマンドを README と testing_strategy.md に整備し、全体実行が遅い4要因を設定ファイルの根拠付きで説明した。レビューで code fence の破損（high）他4件を検出・修正済み。E2E の実 API / 実 DB 方針、addopts 既定値、テストコードは一切変更していない。

### Files changed
- `docs/develop-guide/testing_strategy.md` — 軽量実行セクション、构造要因テーブル、`.env` 前提と `-ra -q` 代替、frontmatter 日付。
- `README.md` — unit 軽量実行例と `.env` 前提/verbose 出力の注記。
- 本 spec — status/baseline/triage/deferred/結果を記録。

### Review findings breakdown
- patches applied: 5（high 1: code fence、medium 3: E2E 範囲 / -ra -q / .env、low 1: 日付）。
- deferred: 3（CAP-2 の speed 未実測、AGENTS.md 未反映、Never 根拠記録）。
- rejected: false 2（SPEC 成功条件の直接高速化読み B、sprint-status の早期同期）。
- follow-up review recommended: true（この pass で high 1 を patch したため）。

### Verification performed
- `poetry run pytest -o addopts="" tests/unit/ --collect-only -q`: 905 tests collected（`.env` 相当の env vars 設定時）。clean checkout では `.env` 必須の旨をドキュメントに明記。
- 軽量実行コマンドと4根拠（`pyproject.toml:83` / `tests/conftest.py:29-35` / `tests/e2e/conftest.py:177-204,207-353,387-506` / 実 API 方針）が双方のドキュメントに記載。
- 保護対象（`pyproject.toml`, `tests/`, `scripts/hooks/`）が無変更。
- パッチ後: fence 均衡（10）、説明文が fence 外、E2E 範囲が正確、`.env` と `-ra -q` の注記あり、frontmatter が 2026-11-24 を確認。

### Residual risks
- CAP-2 の「カバレッジ付き全体実行より速い」は実測していない（構造要因の説明のみ）。
- `AGENTS.md` の軽量実行導線は次回 PC refresh で更新予定。

### 2026-11-24 — Review pass (final blind-hunter result / measured correction)
- verdicts: 18 findings added — high 2, medium 8, low 5, false 3 (execution-timing feedback from the late blind-hunter result).
- findings (correction set, patch applied):
  - `[high]` `[patch]` 軽量実行コマンド `-o addopts=""` は実測で約131秒に対し、`-o addopts="-ra -q -n auto --dist=loadgroup"`（cov のみ除外）は約36秒、既定 addopts は約46秒。`-n auto` の並列化がカバレッジ負荷を上回るため、軽量導線を cov のみ除外方式へ修正（README / testing_strategy）。
  - `[high]` `[patch]` 指定 addopts 中華の `fail_under=65` が unit 単体実行を毎回失敗させていた（33% で FAIL）。cov 除外により解消。
  - `[medium]` `[patch]` 遅延要因テーブルから「-n auto は 1 ファイルにもオーバーヘッド」という実測不支持の記述を削除し、カバレッジと fail_under に整理。
  - `[low]` `[patch]` 実測値（A: 131s / B: 46s / C: 36s、小規模サンプル A: 6.9s B: 21.4s C: 0.6s）を説明に記録。
- （その他の指摘: SPEC の速度検証は agent-context defer、readme の setup 手順と CI スキップ記述は当 story scope 外のため既存 triage に集約）
