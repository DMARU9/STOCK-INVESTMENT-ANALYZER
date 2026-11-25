---
name: 'STOCK-INVESTMENT-ANALYZER Design System'
description: '内部株価分析ツール向け、データ高密度・ニュートラルなライト基調の視覚識別'
status: final
sources:
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md
  - _bmad-output/planning-artifacts/architecture/architecture-STOCK-INVESTMENT-ANALYZER-2026-11-24/ARCHITECTURE-SPINE.md
updated: '2026-11-24'
colors:
  surface-base: '#F7F8FA'
  surface-raised: '#FFFFFF'
  surface-sunken: '#EEF1F5'
  surface-nav: '#1B2430'
  surface-hover: '#E8F0F7'
  border-hairline: '#D9DEE6'
  border-strong: '#7A8698'
  ink-primary: '#1B2430'
  ink-secondary: '#4A5666'
  ink-muted: '#5C6978'
  ink-inverse: '#FFFFFF'
  ink-link: '#2B5F8A'
  up: '#0C6C4A'
  up-surface: '#E8F5EE'
  down: '#B42318'
  down-surface: '#FDECEA'
  warning: '#8A5A00'
  warning-surface: '#FFF6E0'
  focus-ring: '#163A57'
  focus-ring-on-fill: '#FFFFFF'
  nav-focus-ring: '#B9D6F2'
  nav-active-indicator: '#B9D6F2'
typography:
  display:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
    fontSize: 28px
    fontWeight: '600'
    lineHeight: '1.25'
    letterSpacing: '-0.01em'
  section-heading:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
    fontSize: 18px
    fontWeight: '600'
    lineHeight: '1.35'
  body:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
    fontSize: 14px
    fontWeight: '400'
    lineHeight: '1.5'
  label:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
    fontSize: 12px
    fontWeight: '500'
    lineHeight: '1.4'
  metric:
    fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace'
    fontSize: 24px
    fontWeight: '600'
    lineHeight: '1.2'
    letterSpacing: '-0.02em'
  number-table:
    fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace'
    fontSize: 13px
    fontWeight: '400'
    lineHeight: '1.45'
    letterSpacing: '-0.01em'
  caption:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
    fontSize: 12px
    fontWeight: '400'
    lineHeight: '1.4'
rounded:
  sm: 3px
  DEFAULT: 4px
  md: 6px
  lg: 8px
  full: 9999px
spacing:
  '1': 4px
  '2': 8px
  '3': 12px
  '4': 16px
  '5': 20px
  '6': 24px
  '8': 32px
  '10': 40px
  '12': 48px
  sidebar-width: 216px
  header-height: 56px
  gutter: 16px
  row-height: 32px
  focus-width: 2px
components:
  nav-sidebar:
    background: '{colors.surface-nav}'
    foreground: '{colors.ink-inverse}'
    active-indicator: '{colors.nav-active-indicator}'
    focus-ring: '{colors.nav-focus-ring}'
    width: '{spacing.sidebar-width}'
    radius: '0'
  widget-card:
    background: '{colors.surface-raised}'
    border: '{colors.border-hairline}'
    foreground: '{colors.ink-primary}'
    radius: '{rounded.md}'
    padding: '{spacing.4}'
    title-role: '{typography.section-heading}'
  metric-cell:
    label-color: '{colors.ink-secondary}'
    value-role: '{typography.metric}'
    up: '{colors.up}'
    down: '{colors.down}'
    missing: '—'
    align: 'right'
  data-table:
    background: '{colors.surface-raised}'
    header-background: '{colors.surface-sunken}'
    row-divider: '{colors.border-hairline}'
    hover: '{colors.surface-hover}'
    cell-role: '{typography.number-table}'
    row-height: '{spacing.row-height}'
    align: 'right'
  filter-bar:
    background: '{colors.surface-sunken}'
    border: '{colors.border-hairline}'
    radius: '{rounded.md}'
    padding: '{spacing.3}'
    gap: '{spacing.2}'
  status-badge:
    running-foreground: '{colors.ink-link}'
    running-background: '{colors.surface-hover}'
    not-started-foreground: '{colors.ink-secondary}'
    not-started-background: '{colors.surface-sunken}'
    success-foreground: '{colors.up}'
    success-background: '{colors.up-surface}'
    failed-foreground: '{colors.down}'
    failed-background: '{colors.down-surface}'
    radius: '{rounded.sm}'
  error-banner:
    background: '{colors.down-surface}'
    foreground: '{colors.down}'
    border: '{colors.down}'
    icon: 'あり（テキストと併記）'
    radius: '{rounded.md}'
  chart-frame:
    background: '{colors.surface-raised}'
    border: '{colors.border-hairline}'
    grid: '{colors.surface-sunken}'
    axis-foreground: '{colors.ink-muted}'
    up: '{colors.up}'
    down: '{colors.down}'
    crosshair: '{colors.border-strong}'  # クロスヘア（十字カーソル）
    radius: '{rounded.md}'
  button:
    primary-background: '{colors.ink-link}'
    primary-foreground: '{colors.ink-inverse}'
    secondary-background: '{colors.surface-raised}'
    secondary-foreground: '{colors.ink-primary}'
    secondary-border: '{colors.border-strong}'
    focus-ring: '{colors.focus-ring}'
    primary-focus-ring: '{colors.focus-ring-on-fill}'
    focus-offset: '#FFFFFF'
    focus-offset-width: '2px'
    radius: '{rounded.DEFAULT}'
  empty-state:
    foreground: '{colors.ink-secondary}'
    background: 'none'
    border: 'none'
    align: 'center'
  skeleton:
    base: '{colors.surface-sunken}'
    shimmer: '{colors.surface-hover}'
    radius: '{rounded.sm}'
---

## Brand & Style

STOCK-INVESTMENT-ANALYZER の視覚は**精度が主役**で、装飾は脇役以下である。社内で唯一の利用者が朝の数秒で判断を下すための道具であり、画面は「美しく見せる」のではなく「数値を疑いなく読ませる」ためにある。トーンは静かで確信に満ちたもの。派手さ、通知の演出、ゲーミフィケーションは採用しない。

画面はライト基調のニュートラル面を前提とする。純黒のダークモードとテーマ切替は v1 では提供せず、コントラストと密度の基準をライト面だけで固定する。左右に色を振るのではなく、情報の階層を余白・字重・配置でつくる。

投資助言・推奨のイメージ（上昇矢印の大量使用、ターゲット価格の強調、熱量を想起させるプロモ画像）は使用しない。アイコンは機能を表す最小限の線画に限定し、テキストの代用品にはしない。

UI システムは Bootstrap 5.3.9 を基盤とし、ここで定義するのはブランド層のデルタのみ。指定のないトークンは Bootstrap の既定に従う。サーバーレンダリング（Jinja2 + htmx + Alpine.js）と部分差し替えでも崩れない、フラグメント単位で完結する視覚規則とする。

## Colors

パレットは「面」「文字」「状態」の3層に分け、状態色は意味が限定されたときだけ使う。

- **Surface Base `#F7F8FA` / Surface Raised `#FFFFFF` / Surface Sunken `#EEF1F5`** — 画面の土台、カード面、くぼみ面。わずかな寒色格雷差だけで階層を示し、色相で差をつけない。
- **Surface Nav `#1B2430`** — 左固定ナビのみ。暗い面に白文字 `{colors.ink-inverse}` をのせ、長時間の注視に耐えるコントラストを確保する。
- **Ink Primary `#1B2430` / Ink Secondary `#4A5666` / Ink Muted `#5C6978`** — 本文・見出し・補助テキスト。いずれもライト面で 4.5:1 以上（一次文字は 14:1 超）。Muted はキャプションと軸ラベル・据え置きのような非強調 chrome 専用で、主要な数値・状態の強調には使わない。
- **Ink Link `#2B5F8A`** — ライト面のリンク・操作可能要素。フォーカスリングは専用の `#163A57`（ボタン塗り `#2B5F8A` に対し 1.75:1）をさらに 2px の白オフセットで囲み、塗りと隣接面の双方に 3:1 の隙間を確保する。暗いナビ面ではコントラストが 2.32:1 に落ちるため、ナビ当面は `{colors.nav-focus-ring}` / `{colors.nav-active-indicator}` の `#B9D6F2`（10.41:1）に切り替える。
- **Up `#0C6C4A` / Down `#B42318`** — 涨跌の状態色。薄い背景 `{colors.up-surface}` / `{colors.down-surface}` と組み合わせても 4.5:1 を超える。文字色だけに頼らず必ず符号・矢印・ラベル（「+」「−」「Up」「Down」）を併記し、色覚特性に依存しない。装飾や一般ボタンには使わない。
- **Warning `#8A5A00`** — 取得失敗・更新遅延・古いデータの注意喚起。エラーではないが放置すべきでない状態にのみ使用する。
- **Border Hairline `#D9DEE6` / Border Strong `#7A8698`** — 表中の罫線と入力枠。Hairline は最も低いコントラストで境界を示すだけで、Strong は入力・ボタン境界に限定する。
- **Surface Hover `#E8F0F7`** — 行ホバーと Running バッジの背景。選択状態を強く主張しない。

禁止: グラデーション面、ネオン色、彩度の高い赤緑の文字、色だけでの状態表現、ダークテーマ用の追加トークン。

## Typography

UI は Bootstrap 既定のシステム・サンセリフ・スタック（`-apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif`）を使用する。数値は等幅フォント・スタック（SFMono-Regular / Consolas / Liberation Mono / Menlo）に固定し、**すべて右寄せ・固定小数桁**で表示する。桁数は画面ごとに固定し、値によって見た目の幅が揺れないようにする。

- **Display（28px / 600）** — 画面タイトル、バックテスト結果の見出し。1 画面に1回だけ。装飾的な拡大はしない。
- **Section Heading（18px / 600）** — ウィジェット・カードの見出し、表のグループ見出し。
- **Body（14px / 400）** — 説明文、ニュース見出し、設定値のラベル以外の一般テキスト。
- **Label（12px / 500）** — 入力ラベル、列名、バッジ文字。大文字化（all-caps）は日本語では使わない。
- **Metric（24px / 600 / 等幅）** — 評価額・指标などの主要数値。右寄せ、固定小数。
- **Number Table（13px / 400 / 等幅）** — 表セル、取引ログ、指標などの数値列。右寄せ、行高 `{spacing.row-height}`。
- **Caption（12px / 400）** — 更新時刻、出典、欠損説明。情報量を削らず小规模に置く。

欠損値は `0` ではなく `—` で表示し、ゼロと「不明」を区別する。フォーカス時は `{colors.focus-ring}` の 2px リングを表示し、`:hover` と同じ情報がキーボードでも得られるようにする。

## Layout & Spacing

4px を基準とした scale（`{spacing.1}` 〜 `{spacing.12}`）を使用する。高密度な表では 8px 刻みでリズムを取り、32px の行高 `{spacing.row-height}` を基準に揃える。ウィジェット内余白は `{spacing.4}`、フィルタバーの要素間は `{spacing.2}` とし、詰め込みすぎない。

レイアウトは**左固定ナビ `{spacing.sidebar-width}` ＋ 画面内ヘッダ `{spacing.header-height}`** の二層。ナビは画面の左右とは独立したスクロール領域とし、ヘッダは画面内容に属する（グローバル固定ヘッダを重ねない）。コンテンツ領域は 360px 〜 1920px で崩れず、360px では表の列を減らすのではなく横スクロールで情報を保持する。

列配置の原則: テキストは左、数値は右。見出し行も同じ配置に揃え、視線が列内で上下に移動できるようにする。折り返しは数値列では禁止する。

## Elevation & Depth

影は階層の主手段にしない。影を使うのはポップオーバー、モーダル、ドロップダウンなど「面が浮き上がる」明確な物理メタファーのみとし、その場合も薄い拡散影（オフセット 0、ぼかし 12px 前後、黒 8〜12%）に留める。

カードと表は背景色の差（Base / Raised / Sunken）と 1px の Hairline だけで階層をつくる。ホバー時に影を強めて持ち上げる演出は禁止する。フォーカスは影ではなく `{colors.focus-ring}` のリングで示す。

## Shapes

角丸は `{rounded.sm}` 3px（バッジ・小さな入力）、`{rounded.DEFAULT}` 4px（ボタン・標準入力）、`{rounded.md}` 6px（カード・表・チャート枠）、`{rounded.lg}` 8px（モーダル）の4段。ピル `{rounded.full}` は状態バッジのみに使用する。

角丸は「道具」としてのシャープさを保つため小さめに統一する。丸みが強いと consumer app に寄るため、8px を超えない。チャートと表の枠は同じ半径に揃え、フラグメント差し替えで角が食い違わないようにする。

## Components

- **nav-sidebar** — `{colors.surface-nav}` の固定帯。選中の項目は左端の細い `{colors.ink-link}` インジケータと太字で示し、背景を明るくしない。キーボード操作だけで全項目に到達でき、フォーカスリングは帯内でも可視とする。
- **widget-card** — `{colors.surface-raised}` に `{colors.border-hairline}` の 1px 枠、`{rounded.md}`。見出しは `{typography.section-heading}`、本文余白は `{spacing.4}`。表示・非表示と並び替えは利用者設定で保存されるが、カードの視覚は並び順に依存しない。読み込み中も高さを固定し、後からレイアウトがshiftしないようにする。
- **metric-cell** — 上にラベル（`{colors.ink-secondary}`）、下に `{typography.metric}` の数値。右寄せ・固定小数。涨跌は `{colors.up}` / `{colors.down}` に加えて符号を付け、欠損は `—` とする。
- **data-table** — ヘッダは `{colors.surface-sunken}`、行区切りは `{colors.border-hairline}`、ホバーは `{colors.surface-hover}`。セルは `{typography.number-table}` で右寄せ、列見出しにも `aria-sort` を対応させ、並び替え状態は文字（▲/▼）でも示す。行が0件の場合は列構造を保ったまま empty-state を表示する。
- **filter-bar** — `{colors.surface-sunken}` の枠内に入力とselectを `{spacing.2}` 間隔で並べる。条件の適用結果件数はバッジではなくテキストで常時表示し、保存済み条件は名前で再現できることを示す。
- **not-started-state** — 未開始は `{colors.ink-secondary}` / `{colors.surface-sunken}`。取得成功・失敗と区別し、4状態目の視覚を提供する。
- **status-badge** — running は `{colors.surface-hover}` に青文字、success は `{colors.up-surface}` に緑文字、failed は `{colors.down-surface}` に赤文字。`{rounded.sm}` の角丸。状態は必ずテキスト（「更新中」「完了」「失敗」）を併記し、色のみで判断させない。
- **error-banner** — `{colors.down-surface}` 背景、`{colors.down}` の文字と 1px 枠。アイコンを付けても文本の説明（コード・メッセージ・request_id）を必ず併記する。対象ウィジェットのみをerror状態にし、画面全体は描画を続ける。
- **chart-frame** — `{colors.surface-raised}` の枠にグリッド `{colors.surface-sunken}`、軸文字 `{colors.ink-muted}`。価格線は `{colors.up}` / `{colors.down}` を使わずニュートラルな `{colors.ink-primary}` とし、状态色は情報の强调に留める。十字カーソルは `{colors.border-strong}`、ツールチップはホバーとフォーカスの両方で同じ内容を表示し、テキスト代替も提供する。
- **button** — 主操作は `{colors.ink-link}` 塗り＋白文字、副操作は白背景＋`{colors.border-strong}` 枠＋`{colors.ink-primary}` 文字。幅は内容に合わせ最小限とし、無効状態は背景を `{colors.surface-sunken}`、文字を `{colors.ink-muted}` にする。
- **empty-state** — 背景・枠なし。`{colors.ink-secondary}` の短い説明文を中央に置き、次の操作を一つだけテキストで示す（「銘柄を検索する」など）。イラストは使わない。
- **skeleton** — `{colors.surface-sunken}` と `{colors.surface-hover}` の淡い階調。実際の表行・カードと同じ高さ `{spacing.row-height}`、同じ幅を確保し、データ到着時にレイアウトが動かないようにする。点滅はゆっくり、光るアニメーションは禁止。

## Do's and Don'ts

| Do | Don't |
|---|---|
| 数値は等幅・右寄せ・固定小数で揃える | 比率フォント・左寄せ・値ごとの桁数変更 |
| 状態色には必ず符号・テキスト・アイコンを併記する | 赤緑の色だけで涨跌や成否を伝える |
| ライト面で本文 4.5:1 以上を守る | 純黒ダークモードやテーマ切替を v1 に入れる |
| 4px 基準の余白と 32px の行高で密度を揃える | 行間を詰めて情報を読み取れなくする |
| 影は浮き上がる要素だけに使う | カードや表に影を付けて階層を作る |
| ローディングと空状態でレイアウト高を維持する | データ到着で行やカードがシフトする |
| フォーカスを `{colors.focus-ring}` のリングで可視化する | `:hover` だけに情報を置き、キーボードで再現できない |
| Bootstrap の既定を継承し、ブランド層の差だけを上書きする | 無関係なコンポーネントまで独自スタイルにする |
