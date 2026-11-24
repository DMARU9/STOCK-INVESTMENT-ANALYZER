<!-- bmad:context -->
<!-- Verified 2026-11-24 against 106a8ec59a19758905d2d536f3756f2e23f700ca. Managed by bmad-project-context; edits inside this block are replaced on refresh. Keep anything you want preserved outside the markers. -->

## STOCK-INVESTMENT-ANALYZER

株価データの取得・保存・分析を行う FastAPI サービス。SQLAlchemy（aiosqlite）と Pandas を使用する。設計・運用ドキュメントは `docs/`、BMad の planning / implementation 成果物は `_bmad-output/` に置く。テストは unit / integration / e2e の3階層（詳細は `docs/develop-guide/testing_strategy.md`）。

## Policy

- `main` には直接 push しない。変更は PR 経由で承認1件以上を得る（文書上の規定、`.github/` は空で機械的 enforcement なし）。
- DB スキーマ変更は Alembic マイグレーションで行い、手動 SQL は書かない。
- `teardown_sqlite.py` は共有環境・本番で自動実行せず、実行前に人の承認を取る。

## Where things are

- アプリの entry point は `app/main.py`。レイヤー依存順は `docs/architecture/architecture_overview.md`。
- DB セットアップ手順は `scripts/databaseSetup/README.md`。

## Running and verifying

- Python は `>=3.10,<3.15`。依存導入は `poetry install` を使う（README の pip  alternatives は使わない）。
- テスト・サーバーは `poetry run` 経由で実行する。素の `pytest` / `uvicorn` は PATH にない。
- 反復中は `poetry run pytest tests/unit/` を使う。全体実行は常時 `--cov` と `-n auto` が付き、E2E は1ワーカー固定のため遅い。
- DB セットアップスクリプトを CI で呼ぶ場合は `--no-persist` を付ける。
- pre-commit の pytest フックは integration / e2e を除外して実行する。

## Conventions that differ from defaults

- Unit では外部 API をモックするが、E2E は実 API（Yahoo Finance / EDINET）と実 DB を使う（例外は `docs/develop-guide/testing_strategy.md:49-61`）。
- Services 層から DB へ直接アクセスせず、SQL は Repositories が所有する。

## Known pitfalls

- README の Python 3.9+ と `requirements.txt` の記述は古い。信じず `pyproject.toml` を見る（`requirements.txt` は存在しない）。
- 既定の addopts に `--cov` / `-n auto` が入るため単一テストにもオーバーヘッドが乗る。不要なら `poetry run pytest -o addopts=""` を使う。

<!-- /bmad:context -->
