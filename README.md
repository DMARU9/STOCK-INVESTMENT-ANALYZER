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
```

## 注意点
- 実際の外部API (Yahoo Finance 等) を使う統合テストはネットワークや認証情報が必要です。CI環境ではスキップされる場合があります。
- 実際に大量データを取得するバッチ処理はローカルでの実行負荷が高くなるため、テストではモックや小規模なパラメータで動作確認してください。
- データベースの初期化・マイグレーション手順は `docs/setup/SETUP.md`、スクリプトの詳細は `scripts/databaseSetup/README.md` を参照してください。

## 参考
詳しい開発フローや設計は `docs/` 以下を参照してください。
