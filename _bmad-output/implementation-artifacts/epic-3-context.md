# Epic 3 Context: スクリーニングと結果活用

<!-- Generated from planning artifacts. Regenerate with compile-epic-context if planning docs change. -->

## Goal

PER / PBR / ROE と期間の複合条件で銘柄を絞り込み、200ms 以内の応答で結果を確認し、条件を保存・再利用し、結果を CSV で取り出せるようにする。従来の暗黙の100件切り詰めを解消し、スクリーナーから銘柄詳細へ往復しても条件・並び・ページ位置が復元される。Epic 1 のシェルと Epic 2 の詳細遷移を利用する。

## Stories

- Story 3.1: 複合条件による絞り込みとSQL側フィルタリング
- Story 3.2: ソート state とURLページネーションの復元
- Story 3.3: 条件の保存・再利用と重複通知
- Story 3.4: CSV エクスポート（全件・条件引継ぎ）

## Requirements & Constraints

- スクリーニング結果は PER / PBR / ROE と期間を複合条件として同時に絞り込み、条件確定（Enter）後・ソート操作後に200ms 以内で応答する（Chrome 最新・3回計測の p95）。現状未計測で初回計測により baseline を確立し、未達時の緩和には承認が必要。性能目標のためにレスポンス項目を削減しない。
- 年フィルタ・指標条件・ソートは Repository の SQL / ORM 式で行い、Python 側の後フィルタリングを禁止する。`repo.list()` の既定 `limit=100` による暗黙の件数切り詰めを解消し、100件超の該当件数を `total` に正しく反映する。
- 一覧の外部 shape は `{"items","total","limit","offset","next_cursor"}` に統一し、上限は `MAX_PAGE_SIZE = 100` に一本化する。v1 は offset 方式に固定し、`limit` / `offset` を必須クエリパラメータとする。
- 0件では `条件に合う銘柄は0件です。` と条件一覧のテキスト再表示と「条件を変更」ボタンを表示し、条件を保持する。`0` や空欄で埋めない。数値は等幅右寄せ固定小数、欠損は `—`。
- 条件はブラウザの localStorage に保存・再利用し、ログイン状態に依存させない。同一条件の重複保存時は `同じ条件が保存されています。` を一度だけ告知し、保存自体は成功扱いとして上書き／保持の選択を出さない。読み出し時は型検証を行い、不正値は既定値へフォールバックする。「リセット」は条件を空に戻し、0件状態ではなく初期状態へ戻す。
- CSV は UTF-8（BOM 付き）で、列見出しと行順が画面テーブルと一致する**全件**を現在の条件・並び順で引き継いで出力する。ダウンロード後も画面状態（ページ位置・ソート・選択）は変えない。契約テストで列数・行順・文字コード（BOM）を検証し、unit 軽量並列実行に含める。
- API 契約非破壊（追加可・削除／型変更不可）。新規エンドポイントは Pydantic `response_model` 必須で、ORM を直接返さない。既存 `/api/v1/*` を壊さず OpenAPI に掲載する。
- WCAG 2.1 AA（本文4.5:1／大文字3:1）・360〜1920px・キーボード完結。状態は色に加えテキスト／記号で示し、hover で見える情報は focus でも同じ内容にする。既存 JWT/bcrypt を変更せず、JSON／フラグメント双方に認証依存を適用する。DB スキーマ変更は Alembic 経由のみ。

## Technical Decisions

- 依存は Presentation→API→Schemas→Services→Repositories→Models の一方向。SQL／`AsyncSession`／commit は Repository のみが持ち、Service は直接触れず API は Repository を直接呼ばない。是正は UJ 直結ファイルに限定する。
- 通信は `/fragments/<screen>/<part>`（専用ルーター・`text/html`・JWT 適用・response_model 対象外）と `/api/v1/*`（response_model 必須）の2経路のみ。絞り込みは `POST /api/v1/screening/run?limit&offset` と `GET /fragments/screening/results`、条件保存は localStorage、CSV は `GET /api/v1/screening/export` を利用する。
- 一覧 envelope は `{"items": T[], "total": int|None, "limit": int, "offset": int|None, "next_cursor": str|None}`。リポジトリのページングメソッドは `*_page(...)` で `(rows, total)` を返し、結果件数は `total` を表示する。共通 `partials/pager.html` を使い、ページネーション状態は URL クエリに保持して画面リロード時に復元する。
- localStorage キーは `sia:v1:<screen>:<purpose>` の登録制で、本 Epic は `sia:v1:screening:conditions` を使用する。値は `{version: 1, payload: ...}` の versioned envelope 固定。画面固有 JS は `app/static/js/screening.js` に置き、`app.js` は共通ブートストラップのみとする。
- 完全失敗はフラグメントでは共有 `partials/error.html`（`role="alert"`、code/message/request_id、再試行1つ）、JSON は envelope で返す。契約ガードは TestClient＋service mock の contract test（欠落・型変更 fail、余分なキー permit）で行い、OpenAPI スナップショット単独に依存しない。CSV は bounded な別エンドポイントでストリーム出力し、現在ページとは切り離す。

## UX & Interaction Patterns

- フィルタバーは PER / PBR / ROE の数値範囲と期間を同時適用し、入力後 `Enter` で確定して結果件数をライブ表示する（Flow 3「スクリーニング」: `8,240 件（1–50 件目）`）。結果件数はバッジではなくテキストで常時示し、保存済み条件は名前のチップ（例 `短期割安` / `高ROE`）から再選択適用できる。
- データテーブルは列見出しをボタン化し、`aria-sort`（`ascending` / `descending` / `none`）と ▲/▼ のテキストで並び順を示して色だけに依存させない。フッタに `N 件（start–end 件目）` のライブ合計を置き、ページングは `limit&offset` を URL に保持してフラグメント差し替え後もページ位置を復元する。無限スクロールはしない。
- 行選択は Enter でも可能で、銘柄詳細へ移動して戻った際は条件・並び順・ページ位置が復元される。結果の差し替え後は結果見出しの件数要素（`tabindex="-1"`）へフォーカスを復元し、`htmx:afterSwap` で `.focus()` を呼んでライブ件数を再告知する。フォーカスが `body` に逃げないようにする。
- 0件状態は列構造を保ったまま empty-state を表示し、条件一覧の再表示と「条件を変更」ボタン（次の操作1つ）だけを提示する。重複保存通知は `aria-live="polite"` で一度だけ告知し、エラーは `role="alert"` の別チャンネルで扱う。
- 360px ではナビを横並びに折りたたみ、表は横スクロール＋固定列（`position: sticky` + `scroll-margin`）とし、`role="region"` + `tabindex="0"` + `aria-label` の escape hatch を備える。768〜1199px はナビをアイコン＋短縮ラベルとし、1200px 以上でフル表示する。

## Dependencies & Handoffs

- Epic 1 の shell／ナビ／デザイントークン、二経路と共有エラーフラグメント、ヘッダ鮮度表示をそのまま利用する。
- Epic 2 の検索→詳細遷移をスクリーニング結果の行からも利用する。詳細への往復ではスクリーニング側の条件・並び・ページ位置が URL クエリで復元され、条件は localStorage にも保存される。
- 本 Epic が FR-14（暗黙100件切り詰め解消・ページネーション／上限の主担当）を担い、一覧 envelope とページング規約を他画面と共有する。CSV（UTF-8 BOM）と条件保存の規約は Epic 4 のバックテスト結果・設定にも引き継がれる。
- Epic 5 が a11y・API 契約非破壊・性能 baseline・軽量 unit 実行の最終ゲートを担う。リアルタイム更新（WebSocket/SSE）は v2 deferred で、v1 は30秒ポーリングに固定する。

## Deferred / Out of Scope

- 保存条件の DB 共有／マルチユーザー共有（v2）。現状はログイン状態に依存しない localStorage のみ。
- 一覧の cursor 方式ページネーションと非同期ジョブキュー（v2）。v1 は offset 方式・同期実行に固定する。
- htmx 4 / Bootstrap 6 への移行（v2）。
- 認証・設定画面、銘柄詳細の関連ニュース、期間比較、データ取得効率化、クライアントイベントログ。
- converter / fetcher / saver / parser の新規共通化や全コードベース一括是正（既存の重複整理判断を尊重）。
