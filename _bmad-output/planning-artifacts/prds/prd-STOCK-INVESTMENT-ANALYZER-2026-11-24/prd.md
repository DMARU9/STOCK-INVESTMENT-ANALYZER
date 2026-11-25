---
title: STOCK-INVESTMENT-ANALYZER 大幅改革
created: 2026-11-24
updated: 2026-11-24
status: final
---

# PRD: STOCK-INVESTMENT-ANALYZER 大幅改革

*Status: final — 内部ツール向け PRD。*

## 0. Document Purpose

この PRD は、STOCK-INVESTMENT-ANALYZER の現状分析と大幅改革の要求を定義する。対象読者は PM（DMARU）および UX / Architecture / Stories の各 downstream workflow 担当者。構成は、Glossary で用語を固定し、Features に関連 FR をネストし、推測は `[ASSUMPTION]` として明示して Index に集約する。既存入力は `docs/frontend/frontend_spec.md`（画面5種・NFR）、`docs/architecture/architecture_overview.md`（レイヤー依存順）、`docs/develop-guide/testing_strategy.md`（3階層テスト）、`_bmad-output/implementation-artifacts/sprint-status.yaml`（4エピック完了）で、本 PRD はこれらを重複せず参照する。既存コードとの照合結果は Appendix A に要約し、判断経緯・却下理由・Architecture への委譲項目は `addendum.md` に記録する。downstream（UX / Architecture / Stories）は本文と併せて addendum を読むこと。

**ステークス**: 内部ツール（5〜8ページ相当）。**主眼**: フロントエンド実装とバックエンド処理見直し。**モード**: Fast path（推測はタグ付きでドラフトし、レビューで反復）。

## 1. Vision

STOCK-INVESTMENT-ANALYZER は、日本株の判断に必要なデータを一つの画面に集約する内部ツールである。現在はデータ取得・保存のバックエンド基盤とバッチ手動トリガ画面（管理者向け1画面）が動くのみで、`frontend_spec.md` が約束するダッシュボード・銘柄詳細・スクリーニング・バックテスト結果は実装されていない。仕様書に書かれた機能が画面で触れない状態は、本次改革が解決すべき第一の問題である。

本改革のゴールは二つ。第一に、仕様に存在する主要4画面を実際に使える形で実装し、初期表示3秒・操作200ms・チャート描画1秒の目標を満たすこと。第二に、その画面を支える API・サービス・リポジトリの処理を見直し、レイヤー依存順の逸脱を解消するとともに、未実装機能のための backend を追加すること。両者は独立ではなく、フロントの基本要求をバックエンド側で実現する一体の改革である。

UI 基盤は「完全モダナイズ」を方針とするが、具体的な技術選定（SPA 化／HTMX 等）は PRD では制約しない。PRD が守るべきは、既存 REST API 契約を壊さないこと、全4画面を実装すること、WCAG 2.1 AA と360〜1920px のレスポンシブを満たすことである。[NOTE FOR PM: 技術選定は `bmad-architecture` に委ねる。選定結果が大規模な構成変更や新規インフラを伴う場合は、Correct Course を検討する。]

**Delta（何が変わるか）**:Before は「API はあるが画面がない／設計はあるが実装が追いついていない」。After は「主要4画面から投資判断的数据にアクセスでき、バックエンドがその要求を契約・性能・構造の観点で支える」。

## 2. Target User

### 2.1 Jobs To Be Done

- 自分の保有銘柄と市場サマリーを、朝の数分で全体把握したい（機能的）。
- 気になる銘柄を検索し、価格チャートとファンダメンタルを同じ場所で比較したい（機能的・文脈的）。
- 決算指標で銘柄を絞り込み、条件を再利用したい（機能的）。
- 過去データで簡易戦略を検証し、結果を数値と資産曲線で確認したい（機能的）。
- 内部ツールなので、装飾的な視覚演出ではなく、正確な数値と素早い操作を備えた洗練された UI を重視している（文脈的・感情的）。[ASSUMPTION: 利用者は PM 本人または少数の内部ユーザーで、投資判断の補助として使う。]

### 2.2 Non-Users (v1)

- 匿名の一般ユーザー（認証・ユーザー設定画面は v1 スコープ外、既存 JWT/bcrypt 基盤は変更しない）。
- モバイルネイティブアプリ利用者（Web レスポンシブのみ）。
- 自動売買の実行主体（本ツールは分析・可視化のみで発注しない）。

### 2.3 Key User Journeys

内部的な single-operator ツールのため、Journey は軽量形（一人称の短いシナリオ）で4画面分のみ。ペルソナ名は「DMARU（PM・本ツールの主要利用者）」に固定する。

- **UJ-1. DMARU が朝に市場と保有状況を確認する。** DMARU は既存 JWT 認証基盤でログイン済みのブラウザでダッシュボードを開く（認証 UI は v1 外だが、ログイン状態であることを前提とする）。ポートフォリオ評価額・主要インデックス・最新ニュースが3秒以内に並び、右上の手動トリガからデータ同期を開始してジョブステータスの変化を確認する。
- **UJ-2. DMARU が気になる銘柄を調べる。** 銘柄詳細でコード／名称を検索し、複数タイムフレームのチャートとファンダメンタル情報を切り替えて表示する。チャート初期描画は1秒以内。
- **UJ-3. DMARU が条件で銘柄を絞り込む。** スクリーニングで PER / PBR / ROE 等の指標と期間を指定して結果一覧を得る。ソート・フィルタは200ms 以内に応答し、条件を保存して次回再利用する。
- **UJ-4. DMARU が戦略を検証する。** バックテスト結果画面で期間・初期資金・売買ルールを指定して実行し、資産曲線・取引ログ・主要評価指標（シャープレシオ等）を確認する。[ASSUMPTION: バックテスト設定 UI と結果 UI は同一画面内で完結する。]

## 3. Glossary

- **利用者 (User)** — 本ツールを使う内部ユーザー。v1 では DMARU を主軸とする。匿名ユーザーは Non-Users を参照。
- **ダッシュボード (Dashboard)** — ポートフォリオ評価額、保有銘柄一覧、主要インデックス、最新ニュース、手動トリガとジョブステータスを一式で表示する画面。UJ-1 を実現する。
- **銘柄詳細 (Stock Detail)** — 銘柄コード／名称検索、複数タイムフレームのチャート、ファンダメンタル情報、比較機能、ツールチップを提供する画面。UJ-2 を実現する。
- **スクリーニング (Screening)** — 指標・期間・複合条件で銘柄を絞り込み、結果の保存と CSV エクスポートを行う画面・機能。UJ-3 を実現する。
- **バックテスト (Backtest)** — 過去データで戦略を検証し、資産曲線・取引ログ・評価指標を生成する機能。計算は backend が行い、結果を画面が表示する。UJ-4 を実現する。
- **ウィジェットカスタマイズ (Widget Customization)** — ダッシュボードの主要ウィジェット（ポートフォリオ／インデックス／ニュース／手動トリガ等）の表示・並びを利用者が選択できる機能。FR-3a で実現する。`frontend_spec.md` §3 の要求に由来し、Appendix A.6 の比較調査（カスタマイズ不可レイアウトはアンチパターン）にも裏付けられる。
- **評価額 (Portfolio Valuation)** — 保有銘柄ごとの現在値 × 数量の合計（日本円）。FR-1 で表示する。算式・通貨・丸めを backend レスポンスで定義し、画面はその値を表示する。含み損益（取得価格との差）は v1 では必須としない。[ASSUMPTION: 現在値が取得できない銘柄は評価額から除外し、対象外である旨を表示する。]
- **保有銘柄 (Holdings)** — `AccountPortfolios`（既存 ORM, `app/models/account/account_portfolios.py:18`）に記録された利用者の銘柄・数量。v1 で API / Service / Repository / Schema を新規追加してダッシュボードへ供給する（OQ-4 決定を反映）。
- **売買ルール (Trading Rule)** — バックテストの売買条件。最低限、購入条件と売却条件を指定可能とする。[ASSUMPTION: ルール語彙の詳細は Strategy 策定時に確定する（OQ でゲート）。]
- **手動トリガ (Manual Trigger)** — ダッシュボード上からデータ同期ジョブを開始する操作。既存 `/api/v1/views/refresh-latest-stocks` と同等の起動・ステータス確認を提供する。テンプレートの置換／併存は Architecture が判断する（OQ-5）。
- **ジョブステータス (Job Status)** — 手動トリガで開始したジョブの実行状態。ダッシュボード上で表示する。
- **タイムフレーム (Timeframe)** — 価格データの足の種類（1分／5分／15分／30分／1時間／1日／1週／1月）。`frontend_spec.md` の定義に準拠。
- **API 契約 (API Contract)** — 既存 REST エンドポイントのパス・リクエスト／レスポンススキーマ。`app/schemas/` の Pydantic モデルが定義する。
- **レイヤー依存順 (Layer Dependency Order)** — Presentation → API → Schemas → Services → Repositories → Models の一方向依存。`AGENTS.md` および `docs/architecture/architecture_overview.md` の規定。
- **軽量テスト導線 (Lightweight Test Path)** — `poetry run pytest -o addopts="-ra -q -n auto --dist=loadgroup" tests/unit/` で表される unit のみの反復実行。E2E は実 API・実 DB を使うため遅い。

## 4. Features

### 4.1 ダッシュボード

**Description:** 利用者が最初に開く画面。ポートフォリオ評価額・保有銘柄一覧・主要インデックス・最新ニュースを3秒以内に表示し、手動トリガとジョブステータスを提供する。既存の手動トリガ機能と同等の起動・ステータス確認を提供する（テンプレートの扱いは Architecture が判断）。実現: UJ-1。

**Functional Requirements:**

#### FR-1: ポートフォリオサマリーの表示
利用者は、ダッシュボードで評価額と保有銘柄一覧を確認できる。実現: UJ-1。
**Consequences (testable):**
- ダッシュボード初回レスポンスに、評価額と保有銘柄一覧が含まれる。
- 初期表示時刻から主要パーツの描画完了までが3秒以内（`frontend_spec.md` 4.1 の目標）。
- 保有銘柄が0件の場合、空状態が明示的に表示され、ゼロ除算や例外が発生しない。

#### FR-2: 主要インデックスと最新ニュースの表示
利用者は、主要インデックスの時系列と最新ニュースをダッシュボードで確認できる。実現: UJ-1。
**Consequences (testable):**
- 主要インデックス（日経225等）の最新値と時系列が表示される。
- 外部データ取得が失敗しても、ダッシュボード全体は描画され、失敗部分のみがエラー状態で示される。

#### FR-3: 手動トリガとジョブステータス
利用者は、手動トリガでデータ同期を開始し、ジョブステータスを確認できる。実現: UJ-1。
**Consequences (testable):**
- 手動トリガ押下後、ジョブステータスが running → success/failed のいずれかに遷移する。
- 失敗時にエラー内容が利用者に表示され、再試行操作が提供される。

#### FR-3a: ウィジェットカスタマイズ
利用者は、ダッシュボードの主要ウィジェットの表示・並びを選択できる。実現: UJ-1。
**Consequences (testable):**
- 主要ウィジェット（ポートフォリオ／インデックス／ニュース／手動トリガ）の表示・非表示が切り替えられる。
- ウィジェットの並び順が利用者ごとに保存され、再訪時に反映される。[ASSUMPTION: 保存先はローカルストレージまたは既存アカウント設定のどちらでもよい。Architecture で選ぶ。]
- カスタマイズ操作はキーボードのみでも完了できる（FR-3b の a11y 基準を満たす）。

### 4.2 銘柄検索と銘柄詳細

**Description:** 利用者がコード／名称で銘柄を検索し、複数タイムフレームの価格チャートとファンダメンタル情報を同じ画面で確認する。比較機能とツールチップを提供する。実現: UJ-2。

**Functional Requirements:**

#### FR-4: 銘柄検索
利用者は、銘柄コードまたは名称の部分一致で銘柄を検索できる。実現: UJ-2。
**Consequences (testable):**
- コード／名称の入力に対して該当銘柄一覧が返る。
- 該当なしの場合、空状態が表示される。
- 検索結果は後続の銘柄詳細へ遷移可能である。

#### FR-5: 複数タイムフレームのチャート表示
利用者は、選択した銘柄の OHLCV を8種のタイムフレームでチャート表示できる。実現: UJ-2。
**Consequences (testable):**
- 全8タイムフレームが切り替え可能で、各々対応する価格データが描画される。
- 1銘柄のチャート初期描画は1秒以内（`frontend_spec.md` 4.1 の目標）。
- データが存在しないタイムフレームでは、空状態が表示され、例外が発生しない。

#### FR-6: ファンダメンタル情報と比較機能
利用者は、EPS / BPS / 売上 / 営業利益 / 純利益 / ROE / 自己資本比率 等の指標を表示し、複数銘柄を比較できる。実現: UJ-2。
**Consequences (testable):**
- ファンダメンタル指標が銘柄ごとに表示される。
- 比較対象を追加すると、指標が横並びで比較可能になる。
- 指標の欠損値は「—」等で明示され、0 と混同されない。

### 4.3 スクリーニング

**Description:** 利用者が PER / PBR / ROE 等の指標・期間・複合条件で銘柄を絞り込み、結果を確認・保存・CSV エクスポートする。実現: UJ-3。

**Functional Requirements:**

#### FR-7: 複合条件による絞り込み
利用者は、複数指標と期間を組み合わせた条件で銘柄を絞り込める。実現: UJ-3。
**Consequences (testable):**
- 条件を満たす銘柄のみが結果一覧に含まれる。
- ソート・フィルタ操作の応答は200ms 以内（`frontend_spec.md` 4.1 の目標）。
- 条件に該当する銘柄が0件の場合、空状態が表示される。

#### FR-8: 条件の保存と再利用
利用者は、絞り込み条件を保存し、次回以降に再利用できる。実現: UJ-3。
**Consequences (testable):**
- 保存した条件が一覧から再選択適用できる。
- 同一条件の重複保存時に利用者へ通知される。[ASSUMPTION: 保存先はローカルストレージまたは DB のどちらでもよい。Architecture で選定する。]

#### FR-9: CSV エクスポート
利用者は、絞り込み結果を CSV でエクスポートできる。実現: UJ-3。
**Consequences (testable):**
- エクスポート結果の列と行数が画面の絞り込み結果と一致する。
- 文字コードは Excel で開ける UTF-8（BOM 付き）とする。[ASSUMPTION: 利用者は Excel で開くことを想定。]

### 4.4 バックテスト結果表示

**Description:** backend で計算したバックテスト結果を、資産曲線・取引ログ・評価指標として可視化する。設定 UI と結果 UI は同一画面に置く。実現: UJ-4。

**Functional Requirements:**

#### FR-10: バックテスト設定と実行
利用者は、期間・初期資金・売買ルールを指定してバックテストを実行できる。実現: UJ-4。
**Consequences (testable):**
- 必須パラメータ（期間・初期資金）の未入力時は実行できず、エラーが表示される。
- 実行は非同期ジョブとして扱われ、完了まで利用者は結果画面に留まれる。[ASSUMPTION: 同期実行でも要件を満たせない場合のみ非同期を採用する。Architecture で判断する。]

#### FR-11: 結果の可視化
利用者は、資産曲線、取引ログ、主要評価指標（シャープレシオ等）を確認できる。実現: UJ-4。
**Consequences (testable):**
- 資産曲線・取引ログ・評価指標が同一画面で表示される。
- 取引ログは日時・銘柄・売買区分・数量・価格を少なくとも含む。[ASSUMPTION: ログ列の詳細は Strategy 策定時に確定する。]
- 失敗時はエラー状態が表示され、再実行操作が提供される。

### 4.5 バックエンド処理の見直し

**Description:** 上記4画面を支える API / Services / Repositories の構造・性能を改善し、未実装機能の backend を追加する。データ取得の効率化（yfinance / EDINET の並列取得チューニング等）は本改革の対象外。

**Functional Requirements:**

#### FR-12: レイヤー依存順の整合
新規・修正コードはレイヤー依存順の規定（Presentation → API → Schemas → Services → Repositories → Models）に従う。
**Consequences (testable):**
- Services 層から DB セッション／SQL への直接アクセスが残存しない（Repository 経由になる）。
- API 層が Repository を直接呼ばず、Schema と Services を経由する。
- 既存コードの逸脱は、修正対象ファイルに限り是正される（全コードベースの一括修正は v1 外）。

#### FR-13: 未実装機能の backend 追加
ダッシュボード／スクリーニング／バックテストに必要な API エンドポイントとサービスを追加する。
**Consequences (testable):**
- FR-1, FR-2, FR-3, FR-7〜FR-11 の各機能に対応する API が OpenAPI に掲載される。
- 新規レスポンスは `app/schemas/` の Pydantic モデルで定義され、ORM モデルを直接返さない。
- 既存 REST API 契約は破壊的変更なしで維持される（§4.7 Constraints 参照）。
- ポートフォリオ用の Model / Repository / Service / Schema / API が v1 で追加され、FR-1 へ評価額と保有銘柄一覧を供給する（§3「評価額」「保有銘柄」、OQ-4 決定を反映）。

#### FR-14: API レスポンス改善
フロントの性能目標を満たすため、一覧系・集計系エンドポイントの応答を最適化する。
**Consequences (testable):**
- 一覧系エンドポイントにページネーションまたは上限が設けられ、未制限の全件返却がない。
- ダッシュボード／スクリーニングの API 応答が、フロントの初期表示3秒／操作200ms の目標を妨げない。
- N+1 クエリが検出された場合は具体的な解消策（JOIN / eager loading 等）が講じられる。
- スクリーニングの年フィルタが Python 側の後処理で行われている結果、repository の既定 limit 100 件で暗黙に切り詰められる問題が解消され、条件に一致する全件（または明示的なページネーション）が返る（付録 A 参照）。
- 1銘柄あたりの時系列取得に上限が設けられ、未制限の全行返却（例: 10,000 行）が発生しない。

### 4.6 横断的品質要件（Accessibility / Responsive）

**Description:** 性能目標（§4.1 出典）と同じ粒度で、アクセシビリティとレスポンシブを検証可能な受入基準として定義する。`frontend_spec.md` §4.2 / §4.3 に由来し、Appendix A.6 の比較調査（aria-sort、色だけに依存しない表現、低コントラスト批判）に裏付けられる。実現: UJ-1〜UJ-4 すべて。

#### FR-3b: アクセシビリティとレスポンシブ
すべての画面は WCAG 2.1 AA と 360〜1920px のレスポンシブを満たす。
**Consequences (testable):**
- UJ-1〜UJ-4 の各主要操作が、マウスなし（キーボードのみ）で完了できる。
- テキストと背景のコントラスト比が 4.5:1 以上（Large Text は 3:1 以上）。
- 上昇／下落・エラー等の状態が、色だけでなく文字またはアイコンでも区別できる。
- データ table のソート状態が `aria-sort` 等でスクリーンリーダに伝達される。
- チャート上のデータポイントはホバーとフォーカスの双方で詳細（ツールチップ）が表示される。
- 360px 幅と1920px 幅で主要画面のレイアウトが崩れず、主要操作に到達できる。

### 4.7 Constraints（downstream が必ず守る制約）

PRD が Architecture / UX / Stories に課す変更不能な制約。判断経緯・却下理由・再評価トリガは `addendum.md` を参照。

- 既存 REST API 契約を破壊的変更なしで維持する（レスポンス項目追加は可、削除・型変更は不可。判定方法は OQ-6）。
- 全画面 WCAG 2.1 AA および 360〜1920px レスポンシブを満たす（FR-3b、SM-7〜9）。
- 性能目標は初期表示3秒／操作200ms／チャート1秒。現状値は未計測（§7 の測定条件で計測する）。緩和には PM 承認が必要（OQ-7）。
- データ取得効率化と認証・設定画面は v1 外（§5, §6.2）。
- 重複整理の既存判断（`docs/develop-guide/refactor-decisions.md`）を尊重し、converter/fetcher/saver/parser の新規共通化は行わない（Appendix A.5）。

## 5. Non-Goals (Explicit)

- 認証・ユーザー設定画面の実装（v1 スコープ外。既存 JWT/bcrypt 基盤は変更しない）。
- データ取得の効率化（並列取得チューニング、レート制限、リトライ戦略の再設計）。
- クライアント側イベントログ／稼働監視（`frontend_spec.md` §4.4。内部ツールで監視基盤が無いため v2 に繰り延べ。Addendum に理由を記録）。
- 銘柄詳細の関連ニュース（`frontend_spec.md` §3。ニュースはダッシュボード FR-2 のみとし、詳細側は v1 外）。
- バックテストの期間比較（`frontend_spec.md` §3。「期間指定」と「期間比較」は別機能であり、期間比較は v2 に繰り延べ）。
- 自動売買・発注機能（本ツールは分析・可視化のみ）。
- スマートフォン向けネイティブアプリ。
- 全コードベースにわたるアーキテクチャ逸脱の一括修正（修正対象ファイルに限定）。
- 投資助言の提供（本ツールは判断補助であり、推奨や売買判断を提示しない）。

## 6. MVP Scope

### 6.1 In Scope

- ダッシュボード（FR-3a ウィジェットカスタマイズ含む）、銘柄検索／銘柄詳細、スクリーニング、バックテスト結果の4画面。
- 各画面を支える API・Services・Repositories の追加／修正。
- 横断的品質要件 FR-3b（WCAG 2.1 AA・360〜1920px レスポンシブ）の検証。
- レイヤー依存順の是正（修正対象に限定）と API レスポンス改善。
- 既存 REST API 契約の維持、WCAG 2.1 AA、360〜1920px レスポンシブ。
- 軽量テスト導線（`tests/unit/` の並列実行）の維持。

### 6.2 Out of Scope for MVP

- 認証・ユーザー設定画面 — v2 以降に繰り延べ（ユーザーが v1 外を明示選択）。
- データ取得の効率化 — 本改革の主眼外のため実施しない。
- UI 技術スタックの固定 — Architecture に委ねる（`[NOTE FOR PM]`）。
- 本番データの移行／バッチ実行の自動化 — 既存の手動運用を維持。

## 7. Success Metrics

**Primary**
- **SM-1**: 4画面が実装され、主要ユーザージャーニー（UJ-1〜UJ-4）が全て完了可能 — 目標: 100%。Validates FR-1〜FR-14, FR-3a〜3b。
- **SM-2**: ダッシュボード主要パーツの初期表示 — 目標: 3秒以内。Validates FR-1, FR-2, FR-14。
- **SM-3**: ソート／フィルタ操作応答 — 目標: 200ms 以内。Validates FR-7, FR-14。

**Secondary**
- **SM-4**: チャート初期描画 — 目標: 1秒以内。Validates FR-5。
- **SM-5**: 新規 API が Pydantic スキーマで定義され、ORM を直接返さない — 目標: 100%。Validates FR-13, FR-12。
- **SM-6**: 軽量テスト導線が維持され、unit が並列実行可能な状態 — 目標: 継続。Validates §6.1。
- **SM-7**: UJ-1〜UJ-4 がキーボードのみで完了可能 — 目標: 100%。Validates FR-3a, FR-3b。
- **SM-8**: テキストと背景のコントラスト比 — 目標: 4.5:1 以上（Large Text は 3:1 以上）。Validates FR-3b。
- **SM-9**: 360px と1920px 幅で主要操作に到達可能 — 目標: 100%。Validates FR-3b。

**測定条件（SM-2 / SM-3 / SM-4 に共通）**
- 現状値: **未計測**（実装が無いため計測不能。改革後の初回計測で baseline を確立する）。
- 開始／終了イベント: 初期表示は「画面ナビゲーション開始」→「主要パーツの DOM 描画完了」、操作応答は「操作入力」→「結果の画面反映」、チャート描画は「データ受信完了」→「チャート描画完了」。
- 環境: ローカル開発環境、基本データセット（保有銘柄50件・価格データ1,000行）、デスクトップブラウザ（Chrome 最新）。
- 集計: 3回計測の p95。外部 API（ニュース／日経225）の遅延は3秒予算に含める（取得失敗時は FR-2 のエラー表示が優先）。
- 性能目標の緩和は PM 承認が必要（OQ-7）。

**Counter-metrics (do not optimize)**
- **SM-C1**: API 応答速度を上げるためのレスポンス項目削減 — 画面要件（FR-1〜FR-11, FR-3a〜3b）を満たす範囲でのみ最適化し、情報量を削って目標を達成してはならない。Counterbalances SM-2, SM-3。
- **SM-C2**: アーキテクチャ整合のための修正ファイル数 — 改造範囲の拡大自体は価値ではない。修正対象は UJ 直結部分に限定する。Counterbalances FR-12。

## 8. Open Questions

1. UI 技術スタック（SPA 化／HTMX 等）の最終選定は Architecture でいつ確定するか。[NOTE FOR PM: PRD は制約しない。]
2. バックテストを同期実行にするか非同期ジョブにするか（FR-10 の `[ASSUMPTION]`）。
3. スクリーニング条件の保存先（ローカルストレージ／DB）と、ログイン非依存の永続化方法（FR-8）。
4. **解決済み（PM 決定）**: ポートフォリオは v1 で新規実装する（Appendix A.2 の backend 皆無を前提に、Model / Repository / Service / Schema / API を追加）。FR-1 / FR-13 / 評価額の定義を確定済み。→ §3, §4.1, §4.5 を参照。
5. 「完全モダナイズ」時に既存 `app/templates/admin/batch_trigger.html` を移行先でどう扱うか（置換／併存）。**Stories 着手前に Architecture が決定する**。既定値は置換（既存 ORM は残す）。
6. 既存 API 契約の「破壊的変更なし」の判定基準（レスポンス項目追加は許可、削除・型変更は禁止、等）を OpenAPI スナップショットで担保するか。**Architecture が判定方法を選ぶ**。
7. 性能目標（3秒／200ms／1秒）を緩和する場合の承認手続き。既定値は緩和せず、PM 承認があれば例外を認める（§7 測定条件、§4.7 Constraints）。
8. バックテストの同期／非同期実行（OQ-2）とスクリーニング条件の保存先（OQ-3）の判断時期。**Architecture 決定 → Stories 着手**のゲートとし、未決定時の Stories 既定値はFR-10 同期実行／FR-8 ローカルストレージ（いずれも切替コスト低）。

## 9. Assumptions Index

- §4.1 FR-3a — ウィジェットの並び順の保存先はローカルストレージまたは既存アカウント設定のどちらでもよい。Architecture で選ぶ。
- §2.1 JTBD — 利用者は PM 本人または少数の内部ユーザーで、投資判断の補助として使う。
- §2.3 UJ-4 — バックテスト設定 UI と結果 UI は同一画面内で完結する。
- §4.3 FR-8 — スクリーニング条件の保存先はローカルストレージまたは DB のいずれでもよい。
- §4.3 FR-9 — CSV は Excel で開ける UTF-8（BOM 付き）を想定。
- §4.4 FR-10 — 同期実行で要件を満たせない場合のみ非同期を採用する。
- §4.4 FR-11 — 取引ログの列詳細は Strategy 策定時に確定する。
- §3 評価額 — 現在値が取得できない銘柄は評価額から除外し、対象外である旨を表示する。
- §3 売買ルール — ルール語彙の詳細は Strategy 策定時に確定する（OQ-8 ゲート）。

## Appendix A. 現状分析（エビデンス）

2つの調査エージェント（Web UX 比較調査・コードベース監査）の結果を反映する。ここは現状の事実記述であり、要求は本文 §4 に置く。

### A.1 仕様と実装の乖離（フロント）

- `docs/frontend/frontend_spec.md` は5画面（ダッシュボード／銘柄詳細／スクリーニング／バックテスト／認証・設定）と NFR（初期表示3秒・操作200ms・チャート1秒・WCAG 2.1 AA・レスポンシブ）を定義するが、実装テンプレートは `app/templates/admin/batch_trigger.html` のみ、静的ファイルも `admin.css` / `batch_trigger.js` のみ。
- 実装済みの手動トリガ `POST /api/v1/views/refresh-latest-stocks`（`app/api/v1/latest_stocks.py:19`）と `/admin/batch` 画面（`app/api/admin/batch.py:11`）が唯一の UI 足場。
- レイアウト初期化は `app/templates_config.py:9`（`Jinja2Templates`）、静的マウントは cwd 相対（`app/main.py:124`）。テンプレート描画のテストは無い。
- CORS は :3000 / :5173 origin を想定（`docs/frontend/CORS.md:5-9`）。SPA 選択時に効く。

### A.2 API インベントリと画面の充足状況

- ルーター構成: `app/api/__init__.py:7-10`、`app/api/v1/__init__.py:19-28`、`/api/v1` マウントは `app/main.py:154-156`。
- **銘柄詳細（一部）**: `GET /stock-price/{symbol}/{timeframe}` は start/end/limit/offset と OHLCV スキーマを持つ（`app/api/v1/stock_price.py:131-234`）。`GET /views/latest-stocks/{symbol}` は単一銘柄のみ。ニュース・比較 API は無い。日経225は POST取得のみで時系列 read が無く、ダッシュボードの市場サマリーを直接支えられない（`app/api/v1/nikkei225.py:38`）。`GET /stock-master/symbols` は約4000件を上限なしで返し（`app/api/v1/stock_master.py:147-168`）、名前検索 API も無い。
- **スクリーニング（一部）**: `POST /screening/run` のみ（`app/api/v1/screening.py:148`）。保存結果の GET・保存 API・CSV エクスポート API は無い。
- **ダッシュボード ポートフォリオ**: API も Repository / Service も皆無。`AccountPortfolios` は ORM のみ（`app/models/account/account_portfolios.py:18`）で、`AccountRepository` はアカウントのみを扱う。→ Open Question 4 の根拠。
- **バックテスト**: API・Service・Schema・Model のいずれも存在せず、完全な greenfield。→ FR-10/11 は backend 新規実装を含む。
- **認証・設定（一部）**: `/auth/register`, `/auth/login`（`app/api/v1/auth.py:27,51`）、`/accounts/me` GET/PUT・`/me/password`・DELETE `/me`（`app/api/v1/accounts.py:21,31,58,80`）。logout / OAuth は無く、`AccountUpdateRequest` は email / display_name のみ（`:55`）でテーマ・言語・通知設定の backend は無い。本 PRD では v1 外。

### A.3 アーキテクチャ逸脱（設計ドキュメントの主張 vs 実コード）

規定は `AGENTS.md` と `docs/architecture/architecture_overview.md` の `Presentation → API → Schemas → Services → Repositories → Models`。以下は代表例（修正対象は FR-12 のとおり UJ 直結ファイルに限定）。

- **API 層が SQL とモデルを所有**: `DbFinancialQueryAdapter` が API モジュール内に定義され EDINET モデルへ `select()` を発行（`app/api/v1/screening.py:17-20,31-98`）、endpoint が session / repository を直接生成（`:191-197`）。`app/main.py:61-89` は Presentation 層で `ScreeningService` を構築し private field `_sector_33_master_repo` を注入（`:81-84`）。
- **Service が Repository を通らず DB へ直接アクセス**: `app/services/screening/screening_service.py:19-32,107-227`、`app/services/data_synchronization/market_data/relative_strength/service.py:14-15,115-120,221-222`、`app/services/monitoring/dividend_yield_monitoring_service.py:16,183-187`、`app/services/data_synchronization/market_data/edinet/stock_dividend/service.py:98-187`（`session.commit` 含む）。
- **API → Repository 直接呼び出し**: `app/api/v1/auth.py:23-24`、`app/api/v1/accounts.py:17-18`、`app/api/dependencies/services.py:18-24,505-508`。
- **契約ファーストの主張が崩れている**: `/screening/run` は `response_model` が無く辞書を手組み（`app/api/v1/screening.py:148,207-230`）、`/edinet/process-date-range` も同様（`app/api/v1/edinet.py:31-40,65`）。

### A.4 性能・レスポンス形状のリスク

- **暗黙の切り詰め（明確なバグ）**: `app/api/v1/screening.py:192-204` は repository.list() を既定 `limit=100`（`app/repositories/screening/screening_result_repository.py:75-80`）で呼び、その後 Python で年フィルタをかける。結果、一致件数が画面に正しく出ない。FR-14 の解消対象。
- **N+1**: 銘柄ごとの repo 参照ループ（`app/services/screening/screening_service.py:82-91`）、銘柄コードごとに新規 session を開く `_async_fetch_sector_code_17`（`:145-169`、`:498` から呼出）、1評価につき4回の履歴呼出し（`:514-517`）がそれぞれ新規 session を開く。`sector33` / `sec-code` マップのバッチ化は一部入っており（`:250-251`）、部分的対応。
- ** unbounded スキャン**: RS は銘柄×日付で `select(Stocks1d)` の上限なし履歴スキャン（`app/services/data_synchronization/market_data/relative_strength/service.py:115-120`）。同期 `time.sleep` は retry ラッパーのみ（`app/services/data_synchronization/_core/decorators/retry.py:74-90`）で async 経路は `asyncio.sleep`（`:62`）。
- **上限なしレスポンス**: 価格 10,000 行（`app/api/v1/stock_price.py:151-156`）、全銘柄シンボル（`app/api/v1/stock_master.py:167`）。

### A.5 テスト・ツールの制約

- API unit は endpoint 関数を `SimpleNamespace` スタブで直接呼ぶ形式が多く（`tests/unit/api/v1/test_accounts.py:44-99`）、HTTP レスポンススキーマを固定していない。`test_screening.py:11-13` は router 存在のみ、`test_edinet.py:34` は自明な dict を検証。
- E2E は実 `TestClient(app)`（`tests/e2e/conftest.py:9-11`）だが検証は緩く（`tests/e2e/test_screening_run_e2e.py:75-76` は `"status" in result or "result" in result`）。**スキーマ契約テストは不在**。レスポンス形状変更でテストが壊れない一方、ガードも無い。実 DB／実外部 API 依存で遅い。
- `pyproject.toml:81-91` は `--cov` / `-n auto` を強制、`fail_under=65`（`:115`）。軽量実行の維持は §6.1 のとおり。
- 直近の完了エピック: 不要ファイル削除／ドキュメント整合／テスト高速化／重複整理（`_bmad-output/implementation-artifacts/sprint-status.yaml`）。
- 重複整理の判断記録: `docs/develop-guide/refactor-decisions.md` は converter/fetcher/saver/parser の共通化を見送り、既存基底（`EdinetBaseConverter` / `BaseFetcher` / `BaseSaver` / `BulkSaverMixin` 等）を維持する判断を記録。本次改革でもこの判断を尊重し、単純な共通化によるリファクタリングは行わない。

### A.6 比較ダッシュボード調査（UI 要求の裏付け）

- TradingView: フィルタ積み重ね + 結果の table / chart / heatmap 切替、save screen、watchlist の advanced view でタブ（Overview prices / Financials）によるミニスクリーニング。
- Finviz（2026-11 リニューアル）: 全資産クラス統合 watchlist、色フラグ＋メモ、ティッカー横のチャート／ニュース、ユーザー選択・並替え可能なカラム、Screener → stock page → Watchlist → Screener/Compare の往復ワークフロー。
- 汎用パターン: 画面の仕事に沿ったランキング（1行に強い数字1つ、詳細は1クリック先）、等幅・右寄せ・固定小数の数値、結果件数のライブ表示、ソート可能なヘッダ、保存プリセット、仮想スクロール、レイアウトシフトを起こさないスケルトン、ホバー情報のキーボード等価（`aria-sort`）、色だけでなく文字でも上昇／下落を区別、freshness タイムスタンプ。
- 批判されるアンチパターン: カスタマイズ不可のレイアウト、低コントラスト、マウス専用操作、画面リーダーへの過剰／皆無な通知、純黒ダークモード、小さな赤緑文字。
- ソース例: TradingView screener / Finviz watchlist リニューアル / DIXI investment dashboard design 10 rules / DataArt trading terminal redesign / BuiltUX virtual scrolling / EquiView accessibility failures（各出典 URL は調査ログに記録）。
