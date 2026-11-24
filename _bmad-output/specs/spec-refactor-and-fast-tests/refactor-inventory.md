# リファクタリング候補インベントリ

各項目の根拠はファイルパスと行番号（2026-11-24、commit 106a8ec5 基準）。削除・変更はユーザー承認後に実施する。

## 削除候補（確認待ち）

| 項目 | 根拠 | リスク / 判断 |
|---|---|---|
| `precommit_output.txt` (396KB) | pre-commit 実行ログのダンプ。ルートに置かれた生成物で参照元なし | 削除して gitignore 対象にするのが安全。承認待ち |
| `work/` (13 ファイル、edinet data.json 242KB) | 実験用スクリプト群（diagnose.py, test_*.py, fetch 比較）。black/isort は既に除外設定 | 開発メモとして残すか削除かはユーザー判断 |
| `scripts/deprecated/` | 旧 import/split スクリプト + CSV。名称が deprecated | 参照元を grep してから削除判断 |
| `scripts/dataabseUtil/` | ディレクトリ名の typo（dataabse）。中身は copy/export スクリプト | 名称修正は参照URL/batch スクリプトへの影響を確認 |
| `tests/fixtures/` | 空ディレクトリ | 削除しても誰も読まない |

## ドキュメント不整合（更新推奨）

| 項目 | 根拠 | 正しい内容 |
|---|---|---|
| README.md:6 | Python 3.9+ と記載 | `pyproject.toml:13` は `>=3.10,<3.15` |
| README.md:19 | `pip install -r requirements.txt` | `requirements.txt` は存在しない。`poetry install` を使う |
| README.md:41 | 素の `pytest` / `python -m uvicorn` 例 | PATH にない。`poetry run` 経由を使う |
| docs/setup/SETUP.md:30-67 | PostgreSQL セットアップ（setup_db.sh/.bat, .sql） | ファイル群は削除済み。SQLite + Alembic 手順は `scripts/databaseSetup/README.md` を参照 |
| docs/develop-guide/*.md | `docs/standards/`, `COMMIT-REGULATION.md`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md` を参照 | いずれも存在しない（`.github/` は空） |

## テスト遅延の構造要因

| 項目 | 根拠 | 影響 |
|---|---|---|
| `pyproject.toml:83` addopts に `--cov=app --cov-report=term-missing -n auto --dist=loadgroup` | 全 pytest 実行で常時カバレッジ + 全コア並列 | 単一テストファイルにもオーバーヘッド |
| `tests/conftest.py:29-35` | 全 E2E 項目へ `xdist_group("e2e")` を自動付与 | E2E 全件が1ワーカーに固定（意図的な設計） |
| `tests/e2e/conftest.py:177-204, 207-353, 387-506` | 実 DB への Alembic upgrade、session-autouse の実データ投入・削除、CSV ロード | E2E は minutos 単位になり得る |
| `docs/develop-guide/testing_strategy.md:49-61` | 実 API + 実 DB + 実永続化を E2E 方針として明記 | 高速化のための全面モック化は非ゴール |
| `.pre-commit-config.yaml:86-92` | commit フックで `pytest tests` を実行 | ただし wrapper (`run_check_with_status.py:229-237`) が integration/e2e を除外 |

## コード・テストの重複候補（共通化の可否は未判断）

- `converter.py` 6 ファイル、`saver.py` 6 ファイル、`fetcher.py` 3 ファイル、`parser.py` 4 ファイル — ドメインごとの同一命名。処理 skeletons が似ていれば基底クラス/common helper 候補（要調査）。
- `tests/e2e/utils.py` 1065 行、`tests/e2e/conftest.py` 506 行 — 肥大利ヘルパー。共通フィクスチャの抽出候補。
- 同名テスト（test_base.py 6 箇所、test_converter.py 6 箇所 等）は app のツリーをミラーしたものであり、命名規約上は正当（削除対象ではない）。

## 判断済み（現状維持）

- E2E の実 API / 実 DB 方針: 維持（testing_strategy.md の明示方針）。
- unit テストの app ツリー・ミラー命名: 維持（check_unit_test_coverage.py で強制）。

## 重複整理の判断（Story 4）

同名 converter / fetcher / saver / parser 23 ファイルと E2E DB 検証ヘルパーの
共通化可否・判断理由は `docs/develop-guide/refactor-decisions.md` に記録済み。
本 inventory の「重複候補」は調査済みであり、app 側は現状維持、E2E の 3 ヘルバーのみ
生命周期を共通化した。
