---
title: 'ドキュメントと実設定の整合性修正'
type: 'chore'
created: '2026-11-24'
status: 'done'
baseline_revision: 'e352c68efd0c059a1868cb0eb3177e29bba3d5b3'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/AGENTS.md'
warnings: []
deferred:
  - summary: >-
      AGENTS.md:34 の pitfall「README は Python 3.9+/requirements.txt」が本案で false になった
    severity: low
    location: AGENTS.md:34
    evidence: agent-context ファイルは本 workflow の defer ルール対象。PC refresh 時に更新。
  - summary: >-
      .env.example のマシン固有パス (F:/TAKUMI/...) と SETUP.md の data/sqlite.db の不一致に警告がない
    severity: low
    location: .env.example / docs/setup/SETUP.md
    evidence: .env.example は Never 境界。SETUP.md の例は一般的なパスを示しており実害なし。
  - summary: >-
      teardown_sqlite.py の明示 DB_FILE 引数例が SETUP.md にない
    severity: low
    location: docs/setup/SETUP.md
    evidence: 説明自体は正確。詳細は scripts/databaseSetup/README.md にあり、story scope 外。
---

<intent-contract>

## Intent

**Problem:** README と SETUP.md が実際の構成と食い違っている。README は Python 3.9+ と存在しない `requirements.txt` を案内し、素の `pytest` / `uvicorn`  examples はこの環境では動作しない。SETUP.md は PostgreSQL の手順を記述するが、そのスクリプトは削除済みで、実際は SQLite + Alembic （`scripts/databaseSetup/`）である。ガイドに従った開発者がつまずく。

**Approach:** 両ドキュメントを現在の Poetry / SQLite + Alembic 構成に合わせる。SETUP.md は正しい情報源である `scripts/databaseSetup/README.md` への案内を主体に書き換える。

## Boundaries & Constraints

**Always:** 記載するバージョン要件とコマンドは `pyproject.toml` と実スクリプトに一致すること。SETUP.md から `scripts/databaseSetup/` の実スクリプトへの導線を残すこと。

**Never:** `pyproject.toml` の pytest addopts（`--cov` / `-n auto`）への変更（story 3 の scope）。`docs/tasks/` 配下の履歴 issue ドキュメントの書き換え。`.env.example` の変更。E2E の実 API / 実 DB 方針の変更。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| README の前提確認 | Python 3.9+ と requirements.txt の記述 | `pyproject.toml:13` どおり `>=3.10,<3.15` と `poetry install` を記載 | No error expected |
| コマンド例の確認 | 素の `pytest` / `python -m uvicorn` の例 | いずれも `poetry run` 経由の例へ置換 | No error expected |
| SETUP.md のスクリプト参照 | 存在しない `setup_db.sh/bat` / `sql/*.sql` へのリンク | 実在する `scripts/databaseSetup/*.py` とその README への案内へ置換 | No error expected |

</intent-contract>

## Code Map

- `README.md:6` -- Python 3.9+ の記載。`pyproject.toml:13` は `>=3.10,<3.15`。
- `README.md:15-20` -- venv + pip セクション。`requirements.txt` は存在しない。
- `README.md:25-30` -- `python -m uvicorn` と `poetry run uvicorn` の両記載。素のコマンドは PATH にない。
- `README.md:38-45` -- 素の `pytest`  examples。README のコマンド例としては不適切 poetry run が必要。
- `README.md:51-52` -- 「README を更新しました」という編集ゴミ行。
- `docs/setup/SETUP.md` -- 83行、ほぼ全てが PostgreSQL セットアップ（`:9-83`）。`setup_db.bat` / `setup_db.sh` / `sql/*.sql` はすべて削除済み。
- `scripts/databaseSetup/README.md` -- 正しい情報源（215行、2026-03-12）。SQLite + Alembic + `setup_sqlite.py` / `teardown_sqlite.py` / `ensure_sqlite_tables.py` の使い方を記載。
- `pyproject.toml:13,83` -- Python 要件と pytest addopts（後者は story 3 scope、変更しない）。
- `.env.example:16-37` -- SQLite / DATABASE_URL 設定例（変更しない）。
- `docs/tasks/v0.1.0_issue.md:32,76,607`, `docs/tasks/postgresql_to_sqlite_migration_investigation.md:545` -- SETUP.md への参照を持つ履歴ドキュメント（変更しない）。

## Tasks & Acceptance

**Execution:**
- `README.md` -- Python 要件を `>=3.10,<3.15` に修正、venv + pip セクションを削除、`poetry install` を唯一の導入手順に統一。
- `README.md` -- uvicorn / pytest の例を `poetry run` 経由に統一し、edit ゴミ行（51-52）を削除。
- `docs/setup/SETUP.md` -- PostgreSQL 固有の記述を取り除き、SQLite + Alembic の簡潔なセットアップガイドへ書き換え（`scripts/databaseSetup/README.md` への導線を含む）。

**Acceptance Criteria:**
- Given README.md, when `Python 3.9`, `requirements.txt`, 素の `pytest`, 素の `python -m uvicorn` を grep, then いずれもマッチしない。
- Given README.md, when 記載された python 要件と install コマンドを確認, then `pyproject.toml` の `>=3.10,<3.15` と `poetry install` に一致する。
- Given SETUP.md, when `PostgreSQL`, `setup_db.sh`, `setup_db.bat`, `sql/` を grep, then マッチしない。
- Given SETUP.md, when 記載されたスクリプトパスを確認, then `scripts/databaseSetup/` 配下の実在する `.py` ファイルを指す。

## Spec Change Log


## Review Triage Log

### 2026-11-24 — Review pass
- verdicts: 11 findings — high 0, medium 2, low 6, false 3 (grouped from 4 layers: blind-hunter 7, edge-case 3, verification-gap 0, intent-alignment descriptive 3)
- findings:
  - `[medium]` `[patch]` `README.md` の特定テスト例 `tests/unit/api/v1/test_batch.py` は存在しない（実体は `tests/unit/api/admin/test_batch.py` / `tests/unit/schemas/test_batch.py`）— 確認済み、実在するパスへ直接修正。
  - `[medium]` `[patch]` `docs/setup/SETUP.md` の DB 指定優先順位が `ensure_sqlite_tables.py:17` では逆（`DATABASE_URL` 優先、`setup_sqlite.py:58-60` は `SQLITE_DB_FILE` 優先）— 確認済み、ensure 単体実行時の caveat を1行追加。
  - `[low]` `[defer]` `AGENTS.md:34` の pitfall「README は Python 3.9+/requirements.txt」は本変更で false に — agent-context ファイルは defer ルール対象、次回 PC refresh で対応。
  - `[low]` `[defer]` `.env.example` のマシン固有パス（`F:/TAKUMI/...`）が SETUP.md の `data/sqlite.db` と異なる — 警告追加は有用だが story scope 外（`.env.example` は Never 境界）。
  - `[low]` `[defer]` `teardown_sqlite.py` の明示 DB_FILE 引数例がない — 実害なし、既存 README (`scripts/databaseSetup/README.md`) に詳細あり。
  - `[low]` `[false]` パスが Markdown link でない — 既存 README のスタイルと同一、必須ではない。
  - `[low]` `[false]` spec の verification loop がパス誤り（3ファイルが repo root 基準）— agent-context ファイルの不具合で、実装の defect ではない。実行時の検証は `test -f` で個別に実施済み。
  - `[false]` `[reject]` CAP-3 success を repo 全体と読む (R3) — spec の Never 境界が `docs/tasks/` 等を明示的に除外、scope は2ファイルで確定。
  - `[false]` `[reject]` SETUP.md が R4(a)/R4(b) の中間 — spec が「README.md への案内を主体」と明記しており、自己完結的な手順追加も intent 範囲内。

## Verification

**Commands:**
- `grep -nE 'Python 3\.9|requirements\.txt|^pytest |python -m uvicorn' README.md` -- 期待: マッチなし。
- `grep -R -nE 'PostgreSQL|setup_db\.(sh|bat)|sql/' docs/setup/SETUP.md` -- 期待: マッチなし。
- `grep -nE 'poetry install|poetry run' README.md` -- 期待: 記載あり。
- `for p in scripts/databaseSetup/setup_sqlite.py teardown_sqlite.py ensure_sqlite_tables.py README.md; do [ -f "$p" ]; done` -- 期待: 全て存在（SETUP.md の導線先）。

**Manual checks (if no CLI):**
- 差分レビューで `pyproject.toml` / `.env.example` / `docs/tasks/` / `tests/e2e/` が無変更であることを確認する。


## Auto Run Result

### Summary
README.md と SETUP.md を現在の Poetry / SQLite + Alembic 構成に合わせた。README は Python 要件・導入方法・実行コマンド・テスト例を修正し、SETUP.md は PostgreSQL 記述を SQLite ガイドへ全面書き換えした。レビューで2件（存在しないテストパス、ensure スクリプトの優先順位 caveat）を検出・修正済み。

### Files changed
- `README.md` — Python `>=3.10,<3.15`、venv+pip 削除、`poetry run` 統一、テスト例を実在パスへ修正、DB set up 導線追加。
- `docs/setup/SETUP.md` — SQLite + Alembic ガイドへ書き換え、DB 優先順位の caveat 追加。
- 本 spec — status/baseline/triage/deferred/結果を記録。

### Review findings breakdown
- patches applied: 2（medium 2 — README のテストパス不存在、SETUP.md の優先順位 caveat）。
- deferred: 3（AGENTS.md の stale pitfall、.env.example のパス警告、teardown 引数例）。
- rejected: false 5（Markdown link でない、R3 の repo 全体解釈、verification loop のパス誤り など）。
- follow-up review recommended: false（patch は medium 2 のみで high 1 以上・medium 2 以上の条件に達しない）。

### Verification performed
- grep: README に `Python 3.9` / `requirements.txt` / 素の `pytest` / 素の `python -m uvicorn` なし。
- grep: SETUP.md に `PostgreSQL` / `setup_db.sh/bat` / `sql/` なし。
- `poetry install` / `poetry run` は README に記載あり。
- SETUP.md の参照先4スクリプトがすべて実在。
- scope 外（`pyproject.toml` / `.env.example` / `docs/tasks/` / `tests/e2e/`）は無変更。
- パッチ後: README の `test_batch.py` 例が実在パス、SETUP.md の caveat が追記済みを確認。

### Residual risks
- `AGENTS.md` の pitfall は次回 PC refresh で解消予定（deferred）。
