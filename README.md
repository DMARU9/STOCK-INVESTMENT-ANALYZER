# STOCK-INVESTMENT-ANALYZER

このリポジトリは株価データの取得・保存・分析を行うサービスです。以下はローカルでの起動・開発・テスト手順の簡易ガイドです。

## 前提
- Python `>=3.10,<3.15` がインストールされていること（`pyproject.toml` の python 要件に準拠）
- Poetry がインストールされていること（依存管理は Poetry を前提としています）

## 開発環境の準備（Poetry）
```bash
poetry install
```

## サーバー起動（ローカル）
デフォルトでは `app.main:app` を uvicorn で起動します。

```bash
# 開発モード (ホットリロード有効)
poetry run uvicorn app.main:app --reload --port 8000
```

起動後に以下のURLで自動生成ドキュメントを確認できます:

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

## テスト実行
```bash
# 全テスト
poetry run pytest

# 特定テストファイルを実行
poetry run pytest tests/unit/api/admin/test_batch.py -q

# Unit のみを軽量実行（カバレッジ・並列なし）
poetry run pytest -o addopts="" tests/unit/
# 同様に軽量だが出力を抑えたい場合（-ra -q だけ残す）
poetry run pytest -o addopts="-ra -q" tests/unit/
```

**前提**: クリーンチェックアウト直後は pytest を実行する前に `.env.example` を `.env` にコピーし、`APP_NAME`・`APP_VERSION`・`DATABASE_URL` を設定してください。未設定の場合、コレクション時に `SettingsValidationError` で失敗します。なお `-o addopts=""` は `pyproject.toml:83` の既定 addopts に含まれる `-ra -q` も消去するため、約905件の unit が verbose 出力になります。出力を抑えたい場合は上の `-o addopts="-ra -q"` 版を使用してください。

遅延要因と軽量実行の使い分けは [テスト戦略](docs/develop-guide/testing_strategy.md) を参照してください。

## 注意点
- 実際の外部API (Yahoo Finance 等) を使う統合テストはネットワークや認証情報が必要です。CI環境ではスキップされる場合があります。
- 実際に大量データを取得するバッチ処理はローカルでの実行負荷が高くなるため、テストではモックや小規模なパラメータで動作確認してください。
- データベースの初期化・マイグレーション手順は `docs/setup/SETUP.md`、スクリプトの詳細は `scripts/databaseSetup/README.md` を参照してください。

## 参考
詳しい開発フローや設計は `docs/` 以下を参照してください。
