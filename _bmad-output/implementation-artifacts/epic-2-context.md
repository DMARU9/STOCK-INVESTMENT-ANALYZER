# Epic 2 Context: 銘柄調査（検索・チャート・比較）

<!-- Generated from planning artifacts. Regenerate with compile-epic-context if planning docs change. -->

## Goal

気になる銘柄をコード／名称の部分一致で検索し、詳細画面で複数タイムフレームの価格チャートとファンダメンタル情報を同じ場所で確認し、複数銘柄を横並びで比較できるようにする。チャートはキーボードでも値を読め、欠損値は `—` で明示する。Epic 1 のシェル／ナビ／共通規約の上に構築する。

## Stories

- Story 2.1: 銘柄検索と候補選択
- Story 2.2: OHLCV チャートスキーマと価格 API の統一
- Story 2.3: 8タイムフレームチャートとキーボード操作
- Story 2.4: ファンダメンタル表示と複数銘柄比較

## Requirements & Constraints

- 約4,000件の銘柄マスタを対象に部分一致検索を行い、上限付き候補一覧を返す。候補はキーボード（矢印＋Enter）のみで選択・遷移でき、該当なしでは `該当なし。銘柄コードまたは名前を確認してください。` を出し、入力を保持して候補を推測しない。
- 8種類のタイムフレームを切替可能とし、各々対応する OHLCV が描画される。チャート初期描画はデータ受信完了から1秒以内（Chrome 最新・3回計測 p95）。現状未計測で初回計測により baseline を確立し、未達時の緩和には承認が必要。性能目標を上げるためのレスポンス項目削減はしない。
- 時間足にデータがない場合は `この時間足のデータはありません。` を表示し、他タブは操作可能なまま、例外にしない。読み込み中は高さ固定のノーシフト骨格（`aria-busy`）。
- ファンダメンタルは EPS / BPS / 売上 / 営業利益 / 純利益 / ROE / 自己資本比率を表示し、比較対象追加で銘柄ごとに横並びにする。欠損は `—` で示し、`0` / `N/A` / 空欄で埋めない（比較テーブルも同規則）。
- 価格時系列・候補一覧とも件数上限を設け、未制限返却（例: 10,000行）を起こさない。一覧は `items/total/limit/offset/next_cursor` の envelope と上限100に統一する。
- API 契約非破壊（追加可・削除／型変更不可）。新規エンドポイントは Pydantic `response_model` 必須で、ORM を直接返さない。フィールド完全一致・昇順を検証する契約テストを unit に含める。
- WCAG 2.1 AA（本文4.5:1／大文字3:1）・360〜1920px・キーボード完結。状態は色に加えテキスト／記号で示し、hover で見える情報は focus でも同じ内容にする。
- 既存 JWT/bcrypt を変更せず、JSON／フラグメント双方に認証依存を適用する。スキーマ変更は Alembic 経由のみ。
- v1 外: 銘柄詳細の関連ニュース、期間比較、データ取得効率化、converter/fetcher/saver/parser の新規共通化。

## Technical Decisions

- 依存は Presentation→API→Schemas→Services→Repositories→Models の一方向。SQL／`AsyncSession`／commit は Repository のみが持ち、Service は直接触れず API は Repository を直接呼ばない。是正は UJ 直結ファイルに限定する。
- 通信は `/fragments/<screen>/<part>`（専用ルーター・`text/html`・JWT 適用・response_model 対象外）と `/api/v1/*`（response_model 必須）の2経路のみ。検索は JSON の `GET /api/v1/stock-master/symbols?limit&offset` とフラグメントの `GET /fragments/stock_detail/search`、価格は `GET /api/v1/stock_price/{symbol}/{timeframe}` を利用する。
- `app/schemas/chart.py::OHLCVPoint` を唯一のチャート契約とする: `time` は JST `YYYY-MM-DD`、`open/high/low/close/volume`、配列は昇順・重複なし、`adj_close` は `close` に正規化して単一系列にする。既存の `timestamp` / `adj_close` といった混在表現を画面ごとに解釈しない。
- Lightweight Charts 5.3.0 は銘柄詳細テンプレートでのみ読み込み、`app/static/js/chart.js` の1アダプタに `createChart` を集約する（画面固有 JS からの直接呼び出し禁止）。バージョン固定＋SRI の CDN と、E2E 用の `app/static/vendor/` vendoring 切替を使う。
- 完全失敗はフラグメントでは共有 `partials/error.html`（`role="alert"`、code/message/request_id、再試行1つ）、JSON は envelope で返す。契約ガードは TestClient＋service mock の contract test（欠落・型変更 fail、余分なキー permit）で行い、OpenAPI スナップショット単独に依存しない。

## UX & Interaction Patterns

- 詳細画面は Overview／Financials のタブ構成で、チャートを読んだ値とファンダメンタル指標を画面移動なしで突き合わせられる（Flow 2「銘柄調査」）。ヘッダ鮮度は `15:42 現在`、失敗中は最終成功時刻。
- 時間足タブは `aria-controls` / `aria-selected` でパネルと紐づき、矢印キーで移動した後は選択タブ（`aria-selected=true`）へフォーカスを移す。これが時間足切替時の focus 権限者となる（`tabindex="-1"` ＋ `htmx:afterSwap` で `.focus()`）。Tab 順は DOM 順で、フォーカスが `body` に逃げないようにする。
- チャート canvas は `tabindex="0"` + `role="img"` + `aria-label`（期間・終値・出来高の要約）を持ち、`ArrowLeft` / `ArrowRight` で十字カーソルを動かす。ツールチップは hover と focus の双方で同一内容を表示する。直後に `<caption>` 付きテキスト代替 `<table>`（期間／始値／高値／安値／終値／出来高）を置き、canvas 内の数値に依存させない。
- チャート枠は中立的な価格線（状態色を使わない）、十字カーソルは `border-strong`、枠と表の角丸を揃える。空状態はイラストなしの短い説明文と次の操作1つだけ。
- 数値は等幅右寄せ固定小数、欠損は `—`。360px ではナビを横並びに折りたたみ、チャートの高さを保ってテキスト代替表を下に置く。横スクロール表は `role="region"` + `tabindex="0"` + `aria-label` の escape hatch と固定列（`position: sticky` + `scroll-margin`）を備える。1200px 以上ではナビをフル表示する。

## Cross-Story Dependencies

- Epic 1 の shell／ナビ／デザイントークン、二経路・共通エラーフラグメント、ヘッダ鮮度表示をそのまま利用する。
- 2.1 の検索→詳細遷移を Epic 3 のスクリーニング結果からも利用し、詳細への往復ではスクリーニング側の条件・並び・ページ位置が URL クエリで復元される。
- 2.2 の `OHLCVPoint` と `chart.js` アダプタは Epic 4 の資産曲線でも再利用する。2.4 の比較テーブル規則は他画面の数値表示と共通。
- Epic 5 が a11y・API 契約非破壊・性能 baseline・軽量 unit 実行の最終ゲートを担う。リアルタイム更新（WebSocket/SSE）は v2 deferred で、v1 は必要に応じ30秒ポーリングに固定する。
