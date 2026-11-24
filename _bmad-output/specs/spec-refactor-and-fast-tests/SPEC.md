---
id: SPEC-refactor-and-fast-tests
companions:
  - refactor-inventory.md
sources: []
---

> **Canonical contract.** This SPEC and the files in `companions:` are the complete, preservation-validated contract for what to build, test, and validate. Source documents listed in frontmatter are for traceability — consult them only if you need narrative rationale or prose color this contract intentionally omits.

# リファクタリングとテスト高速化

## Why

リポジトリには実験スクリプト、古いログ、陳腐化したセットアップ手順が残り、「無駄が多い」という感覚が共有され、クリーンアップの判断が属人的になっている。同時にテスト全体実行はカバレッジ常時計測、E2E の単一ワーカー固定、実 API/実 DB 呼び出しのため遅い。開発者が日々の反復で素早くフィードバックを得られない状態が続いている。

## Capabilities

- **CAP-1**
  - **intent:** 開発者は不要物を root ごとに根拠付きで洗い出し、承認後に削除・修正できる。
  - **success:** 各項目にパスと根拠が添えられ、承認済み項目の削除・修正が git status に反映されている。
- **CAP-2**
  - **intent:** 開発者は反復作業で unit テストのみを高速に実行し、全体実行が遅い理由を説明できる。
  - **success:** unit のみの実行がカバレッジ付き全体実行より速く、遅延要因が設定ファイルの根拠とともに示される。
- **CAP-3**
  - **intent:** 開発者はドキュメントと実設定の不整合を検出し、現在の構成に合わせて修正できる。
  - **success:** README と SETUP.md の古い記述（Python 3.9+、requirements.txt、PostgreSQL 手順）が修正され、古い参照が残っていない。
- **CAP-4**
  - **intent:** 開発者はコードとテストの重複・肥大を洗い出し、共通化の優先順位を判断できる。
  - **success:** 対象一覧が構造的・命名上の重複（converter / fetcher / saver 等）とサイズの根拠（例: `tests/e2e/utils.py` 1065 行）を伴って提示され、各項目に共通化または現状維持の判断理由が添えられている。

## Constraints

- E2E は実 API と実 DB を使う方針を維持する。全面モック化による高速化は行わない。
- DB スキーマ変更は Alembic マイグレーションのみで行い、手動 SQL を書かない。
- 破壊的な削除は事前にユーザー承認を得る。
- 仕様上の Open Question を解消する際は、旧挙動を期待値として固定しているテストを影響リストに含め、仕様・実装・テスト期待値を同一変更で更新する。

## Non-goals

- アーキテクチャの全面的な再設計、およびドメインモデルの変更。
- E2E テストの実 API / 実 DB 活用方針の撤廃。
- プロダクション機能の新規追加。

## Success signal

- ユーザーが承認した不要物が削除され、`git status` とインベントリが一致する。
- `poetry run pytest tests/unit/` がカバレッジ付き全体実行より明らかに速く実行され、遅延要因を設定ファイル上で説明できる。

## Assumptions

- テスト全体実行の遅延主因は常時 `--cov` / `-n auto`、E2E の `xdist_group` 固定、実 API/実 DB 呼び出しの組み合わせである。

## Decisions

- 削除対象（ユーザー承認済み）: `work/`、`precommit_output.txt`、`scripts/deprecated/`。`scripts/dataabseUtil/` は typo のまま残すか名称統一するかは実装時に判断する。
- リファクタリング範囲はドキュメント・テスト・実ソース（`app/` 含む）すべて。`converter` / `fetcher` / `saver` / `parser` の共通化を対象に含める。
