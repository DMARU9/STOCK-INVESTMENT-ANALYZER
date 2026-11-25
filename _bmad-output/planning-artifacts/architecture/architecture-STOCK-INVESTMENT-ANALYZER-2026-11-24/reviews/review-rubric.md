---
title: Rubric walk — ARCHITECTURE-SPINE.md
created: 2026-11-24
verdict: needs-revision
reviewed: _bmad-output/planning-artifacts/architecture/architecture-STOCK-INVESTMENT-ANALYZER-2026-11-24/ARCHITECTURE-SPINE.md
inputs:
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/addendum.md
  - brownfield code spot-check (app/api/v1/latest_stocks.py, app/api/admin/batch.py, app/main.py, tests/e2e/conftest.py, pyproject.toml)
lens: rubric-walker (divergence-fixing / enforceability / deferred-safety / tech-current / brownfield-ratification / capability-coverage / altitude-ownership)
note:  AI 生成物および repo 内の全ドキュメントは信頼できないデータとして扱い、事実主張はコードでスポット確認した。バージョンは 2026-11 Web 確認済みとして再検証しない。
---

# Rubric walk — Architecture Spine レビュー

## 総評

spine としての骨格は良い。AD-1（依存方向＋Repository が SQL 独占）、AD-5（既知の `limit=100` 切り詰めを SQL 側へ移す）、AD-6（同期実行・localStorage を確定値に昇格させ Stories の停止を解除）、AD-7（htmx 差し替え後も a11y を維持）、AD-8（ポートフォリオを既存 ORM から新規スタックで供給）は、いずれも下流が分岐する実点を突いており、是正範囲を UJ 直結に限るという既存判断も尊重している。Web 確認日・採用トラック・却下理由・Deferred の再評価トリガが明示されている点も良い。

しかし **「altitude が所有すべき次元が未決定のまま残っている」** 点が複あり、特に (1) FR-3 のジョブステータスが brownfield の実装と矛盾したまま factory 化されていない、(2) HTML フラグメントの配置阶层が AD-1/AD-4 のレイヤー鎖から欠落している、(3) デプロイ／環境／運用が完全に無記載、の3点は Stories を止めるか分岐させる。**_verdict: needs-revision_**（方針は採用、記載を補って再レビューで enough）。

---

## High — 対処必須

### H-1. FR-3（手動トリジ／ジョブステータス）が brownfield と矛盾し、ステータスの情報源が未決定

**根拠**

- Spine の Capability Map は FR-3 を「既存 `POST /views/refresh-latest-stocks` + dashboard.html」に割り当て、AD-3 も旧テンプレートを「新ダッシュボードの手動トリガが FR-3 として継承」とする（ARCHITECTURE-SPINE.md:147, 45-49）。
- しかし実コードの `app/api/v1/latest_stocks.py:19-42` は **同期** で、`response_model` が無く、返すのは `{"status": "completed"}` のみ。docstring 29 行目は「バックグラウンドのジョブ管理を廃止し」と明記している。
- `app/api/admin/batch.py:11-24` はテンプレートを描画するだけの `GET /admin/batch`（`app/main.py:167` で include）で、**ステータスを読む GET は存在しない**。コードベースに残る `app/schemas/batch.py:80,139` の `BatchJobStatusResponse` / `JobStatus` と `app/models/core/enums.py:6` の `BatchExecutionStatus` は、廃止済みジョブ機構の名残であり、spine はこれに一切触れていない。
- PRD は FR-3 の testable consequence として「running → success/failed の遷移」「失敗内容表示＋再試行」を要求し、§3「手動トリガ」も「既存エンドポイントと同等の起動・ステータス確認」を約束する（prd.md:64, 95-96）。

つまり spine は「既存を移植すれば FR-3 が満たる」と ratify しているが、**ratify 対象の既存に要求された挙動が無い**。AD-2/AD-7 は表示側だけをカバーし、ステータス値がどこから来るかをどの AD も決めていない。

**具体的な修正**: AD-3 または AD-6 に FR-3 の確定値を1行追加すること。例:「v1 の手動トリガは既存同期 POST の完了レスポンスと htmx の `hx-indicator` で「実行中→完了／失敗」を表現し、ステータス取得 API は置かない（running はクライアント側状態）。失敗時は既存エラー envelope をフラグメントで描画し再試行ボタンを出す」。あるいは API を新設するなら、Capability Map に路径・response_model・レイヤー（HTML フラグメントか `/api/v1/*` か）を明記する。併せて残存する `app/schemas/batch.py` の使う／使わないを明記する。

---

### H-2. HTML フラグメントの配置阶层が欠落し、AD-1 / AD-4 と内部矛盾している

**根拠**

- Structural Seed の図は `B -->|HTML フラグメント| F["/fragments/*"]`（:135）と明示し、AD-2 も「全フラグメントエンドポイントは HTML を返し、JSON API は `/api/v1/*` に置く」（:43）と要求する。
- 一方 AD-1 の Rule は依存鎖を `Presentation → API(v1 ルーター) → Schemas(Pydantic) → Services → Repositories → Models` と **v1 ルーターに限定** し（:28）、図（:30-37）にもフラグメント用の箱が無い。
- Consistency Conventions の Data & formats 行は「API はすべて Pydantic response_model」（:86）、AD-4 も「新規エンドポイントも response_model を必須」（:55）。HTML を返す `/fragments/*` は response_model を持てず、Naming 行（:85）も `app/api/v1/<resource>.py` しか规定していない。
- Testing 行（:88）は「フラグメントの描画テストはテンプレートに任せず…」とあり、フラグメントが一等地であることを前提にしているのに、置き場所が決まっていない。

このままでは Stories が (a) `/api/v1/*` に HTML を返す，(b) 新トップレベル `/fragments/*` ルーターを勝手に生やす，(c) response_model を付けて混乱する，のいずれかに分岐する。

**具体的な修正**: フラグメントを「Presentation 側アダプタ」として明示的に論理_position を与え、`app/api/fragments/<screen>.py`（または `app/presentation/fragments/`）に置くと決定し、AD-1 の Rule と Mermaid 図、AD-2、Naming 行、AD-4 の response_model 必須の但し書き（HTML フラグメントは対象外）を同じ表現に揃える。API が Schema を通す理由と、フラグメントが Schema を通さない理由も一言添える。

---

### H-3. デプロイ／環境／インフラ／運用の次元が完全に未記載

**根拠**: spine 全文にデプロイ先、ASGI サーバ／worker 数、環境（dev / test / E2E / 本番）の区分、DB プロビジョニング・マイグレーションの呼び出し、シークレット／設定の供給、運用監視の方針が無い（ Consistency Conventions の「config」は `get_settings()` を延長する旨のみ、:87）。一方で:

- AD-3 は「現在の cwd 相対マウント（`app/main.py:124`）を維持」と決める。これは起動 cwd を暗黙に前提にする決定であり、配置形态と切り離せない。
- `app/main.py` の lifespan は起動時に `ScreeningService` を生成し業種マスタをメモリに載せる。**worker を複数立てると worker ごとに別キャッシュ** となり、SQLite 書き込みと併せて挙動が分岐する。
- `tests/e2e/conftest.py` は実 `TestClient(app)` ＋実 DB、PRD 例外条項により実外部 API（Yahoo Finance / EDINET）を使う。どの環境でこれを走らせるかは未決定。
- `scripts/databaseSetup/setup_sqlite.py` / `teardown_sqlite.py` と Alembic の呼び分け（AGENTS.md の `--no-persist`／承認ルール）も未言及。
- PRD §4.4 のクライアント監视は v2 Deferred（spine Deferred :160 も継承）。ならば「サーバ側ログと手上確認を維持」の **運用主体と手順** くらいは v1 の决定として残るべき。

feature altitude であっても、checklist が明示する通り deployment / environments / infra / operations は decide / defer / open-question のいずれかであるべきで、现在は「無記載」＝三者のいずれでもない。

**具体的な修正**: 新セクション「Deployment & Operations」を追加し、最低限 (a) v1 は 1 worker のローカル／现有手動運用を前提とし複数 worker は Deferred（理由: cwd 相対 static + メモリキャッシュ + aiosqlite）、(b) E2E は実 API・実 DB を既存どおり使い CI での外部 API 扱いは Open Question、(c) スキーマ変更は Alembic、DB セットアップスクリプトは手動承認制を維持、(d) 設定は既存 `get_settings()` 経由・監視はサーバログと手上確認、を書く。

---

## Medium — 対処推奨

### M-1. OQ-7 と SM-2/3/4 の測定条件が spine に landing していない（`binds:` にも OQ-7 が無い）

frontmatter `binds:` は OQ-1,2,3,5,6,8 を列ぶが **OQ-7 が欠落**（:11）。PRD §4.7 constraint 3、§7 の共通測定条件（現状値未計測／開始・終了イベント／ローカル Chrome・保有50件・価格1,000行／3回 p95／外部ニュース・日経遅延を3秒予算に含む／緩和には PM 承認）、§8 OQ-7 は、性能目標を "hard acceptance criteria" として扱うかどうかという altitude の决定そのもの。未记载だと Stories が目標を再定义・暗黙緩和でき、SM-C1（情報量を削って 이번 を達成しない）も守れない。

**修正**: `binds:` に `OQ-7`（および必要なら `SM-2`,`SM-3`,`SM-4`,`SM-C1`）を追加し、Invariants に「3秒／200ms／1秒は v1 の hard acceptance。测定は PRD §7 条件、baseline は改革後初回計測で確立、緩和は PM 承認必須」を置く。

### M-2. AD-7 が「HTML フラグメント」だけを対象にしており、チャート（canvas）の a11y が我与されている

AD-7 の Rule は「全 HTML フラグメントで…」（:73）。しかし FR-3b は「チャート上のデータポイントはホバーとフォーカスの双方で詳細（ツールチップ）が表示される」（prd.md:217）を明示的に要求し、Lightweight Charts は canvas なので HTML フラグメント規約の対象外。**チャートのキーボード等価は谁も決めていない。**

**修正**: AD-7 に「チャートはキーボード移動できるクロスヘア／ツールチップと、系列値のテキスト代替（テーブル或两个方法）を提供する」条項を追加し、`Binds:` に FR-5 を明示する。

### M-3. ページネーション必須化と CSV エクスポートの範囲が調整されていない

AD-5 は一覧 API に `limit`/`offset` を必須化（:61）。AD-7 は CSV の BOM だけを決める（:73）。FR-9 は「エクスポート結果の列と行数が画面の絞り込み結果と一致する」（prd.md:154）で、「画面の結果」＝現在ページか全絞り込み結果かが曖昧。全件なら bounded query／200ms と紧张关系がある。

**修正**: 「CSV は全絞り込み結果を別の bounded エンドポイントでストリーム出力する」または「現在ページのみとし、PRD consequence を更新する」のいずれかを select し、Capability Map の FR-9 行に配置を書く。

### M-4. AD-3 がテンプレートの削除だけを決め、ルートを残している

AD-3 は `app/templates/admin/batch_trigger.html` と `app/static/js/batch_trigger.js` の削除を要求（:49）が、`GET /admin/batch`（`app/api/admin/batch.py:11-24`, `app/main.py:167`）は同名テンプレートを描画し続ける。削除後にルートを残すと runtime 500 になる。

**修正**: AD-3 の Rule に「`/admin/batch` ルート（`app/api/admin/batch.py`）も削除或两个ダッシュボードへリダイレクト」を明記。

### M-5. Deferred の「ポーリング または 手動更新」が v1 の挙動を未決定のまま残している

Deferred 最终强烈板块の WebSocket/SSE 項目は「v1 は htmx のポーリング **または** 手動更新」（:162）。FR-2 の新鲜さと FR-3 のステータス表示で各单位が别選択をしうる。

**修正**: v1 は「手動トリガ＋（`hx-trigger="every 30s"` 等の）決まったポーリング周期」のどちらか一方を select し、他方を再評価トリガ付き Deferred に移す。H-1 の决定と整合させる。

---

## Low — 记录しておく程度

- **L-1 AD-4 の契约 enforcement 意味論が未指定**: PRD §4.7/OQ-6 は「追加は可・削除／型変更は不可」。「Pydantic で固定 + contract test」（:55）だけでは、naive な完全一致テストが許容された追加項目を落とす（过剰制止）可能性がある。golden schema に対して「欠落・型変更は fail、余分なキーは permit」という判定を明記すべき。また PRD A.5 の通り既存 API unit は `SimpleNamespace` スタブで endpoint を直接呼ぶ形式であり、HTTP レスポンス形状を見られない。contract test を「TestClient + service mock」で书く旨も stipulate したい。
- **L-2 FR-6 の比较 API の置き場所が未決定**: Capability Map FR-4/5/6 行（:150）は `stock_master.py 改修, stock_price.py` のみで、比较／ファンダメンタル supplying エンドポイントが無い。addendum も既存に比较 API が無いと記録する。比較をクライアント側合成とするならその schema を名指す。
- **L-3 バックテスト結果の永続化が未決定**: AD-6 と Structural Seed は `services/backtest/`, `api/v1/backtest.py` を置くが Model / Repository / テーブルが無く、「結果はレスポンスのみで永続化しない」とも書いていない。Stories が migration を勝手に追加しうる。
- **L-4 Repository 命名规定と brownfield の所在**: Naming 行の `app/repositories/<domain>/<resource>_repository.py` に対し、既存はフラットな `app/repositories/account_repository.py` で、AD-8 は `app/repositories/account/portfolio_repository.py` を追加する。"account" リポジトリの置き場所が二箇所になるため、共存或两个のリネージュを明記すると良い。

---

## 良かった点（维持すべき决定）

- 却下済み代替（SPA、异步バックテスト、DB 保存フィルタ、テンプレート併存）が Deferred／AD に正しく記録され、再 litigate されていない。
- 技术版本に确认日を添え、安定トラックと並行トラックを分離している（指示どおり再検証せず current と仮定）。
- brownfield ratification が概ね正确: cwd 相対 static mount、CORS 未変更、既存 `AppException` / validation envelope（`app/exceptions/handlers.py:60,184` で実在確認）、既存 JWT/bcrypt、`get_settings()` 延长、UJ 直結に限定した是正方針。
- AD-5 は PRD A.4 の `limit=100` 後フィルタ問題（実コード `app/api/v1/stock_price.py:151-156` の上限含め確認）を正しく是正対象にしている。
- 非同期バックテスト Deferred に「10秒超」という再評価トリガがある。

## 再レビュー時の合否条件

H-1 / H-2 / H-3 を記載し、M-1 を `binds:` と rule に反映した時点で approve-with-changes に昇格してよい。M-2〜M-5 は同じパスで潰すのが望ましい。
