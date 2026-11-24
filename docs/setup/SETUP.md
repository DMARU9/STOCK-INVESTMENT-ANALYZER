---
category: setup
ai_context: low
last_updated: 2026-11-24
related_docs:
  - ../architecture/layers/data_storage_layer.md
  - ../README.md
  - ../develop-guide/development-workflow.md
  - ../../scripts/databaseSetup/README.md
---

# SQLite データベースセットアップ

## 目次
- [1. 概要](#1-概要)
- [2. 対象ファイル・スクリプト](#2-対象ファイルスクリプト)
- [3. `.env` の設定例](#3-env-の設定例)
- [4. セットアップ手順](#4-セットアップ手順)
- [5. 参考](#5-参考)

---

## 1. 概要

このドキュメントは、ローカル開発用の SQLite データベースを準備する最小限の手順を示します。スクリプトの詳細な振る舞い・オプション・トラブルシューティングは `scripts/databaseSetup/README.md` を参照してください。DB スキーマの変更は Alembic マイグレーションで管理し、手動の SQL は書きません。

## 2. 対象ファイル・スクリプト

`scripts/databaseSetup/` 配下の Python スクリプトを使用します（プラットフォーム別のラッパーは削除済みです）。

- `scripts/databaseSetup/setup_sqlite.py` — DB の作成、Alembic マイグレーションの適用、`ensure_sqlite_tables.py` によるテーブル補完まで行う統合スクリプト。
- `scripts/databaseSetup/teardown_sqlite.py` — 指定した DB ファイルを削除するスクリプト（ダウングレードではなくファイル削除）。共有環境・本番では自動実行せず、実行前に人の承認を取ってください。
- `scripts/databaseSetup/ensure_sqlite_tables.py` — `Base.metadata` を参照し、不足しているテーブルを `create_all()` で作成する補助スクリプト（単体でも実行可能）。
- `scripts/databaseSetup/README.md` — スクリプトの仕様・全オプション・注意点を記載した正しい情報源。

DB の指定の優先順位は CLI 引数 > `SQLITE_DB_FILE`（`.env`）> `DATABASE_URL`（`.env`）> 既定値（`<repo_root>/data/sqlite.db`）です。`ensure_sqlite_tables.py` を単体実行する場合は `DATABASE_URL` が `SQLITE_DB_FILE` より優先される点に注意してください。

## 3. `.env` の設定例

プロジェクトルートに `.env` を置き、`.env.example` を参考に SQLite 用の設定を記述します（パスワード等の機密情報は git にコミットしないでください）。

```env
SQLITE_DB_FILE=data/sqlite.db
SQLITE_JOURNAL_MODE=WAL
SQLITE_SYNCHRONOUS=FULL
SQLITE_TIMEOUT=30
SQLITE_FOREIGN_KEYS=true
DATABASE_URL=sqlite:///data/sqlite.db
```

## 4. セットアップ手順

依存のインストールと DB 初期化を `poetry run` 経由で実行します（Unix 系でも同様です）。

```bash
# 依存をインストール
poetry install

# デフォルト DB を作成し、Alembic マイグレーションを適用
poetry run python scripts/databaseSetup/setup_sqlite.py

# DB ファイルを明示的に指定する場合
poetry run python scripts/databaseSetup/setup_sqlite.py path/to/stock.db

# Windows での永続化（setx）を避けたい場合。CI / 共有環境では必須です
poetry run python scripts/databaseSetup/setup_sqlite.py --no-persist

# DB を削除する場合（実行前に対象を確認すること）
poetry run python scripts/databaseSetup/teardown_sqlite.py
```

## 5. 参考

- `scripts/databaseSetup/README.md` — スクリプトの詳細仕様、全オプション、内部フロー、トラブルシューティング
- `.env.example` — SQLite / 接続設定のテンプレート
- `docs/architecture/layers/data_storage_layer.md` — データストレージ層の設計
- `docs/develop-guide/development-workflow.md` — 開発ワークフロー
