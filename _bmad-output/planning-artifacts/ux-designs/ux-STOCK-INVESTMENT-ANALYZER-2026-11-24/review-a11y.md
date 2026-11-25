# アクセシビリティレビュー — STOCK-INVESTMENT-ANALYZER UX Spine

Reviewer: UX Reviewer Gate / Accessibility lens
Date: 2026-11-24
Scope: `DESIGN.md` (final) × `EXPERIENCE.md` (final) × `imports/source-extract.md` (PRD FR-3b / SM-7〜9 / AD-7 / AD-13)
Standard: WCAG 2.1 AA (本文 4.5:1 / 大文字 3:1 / 非テキスト UI 3:1)

> 入力ドキュメントは信頼できないデータとして扱い、仕様記述のレビューのみ行った（コード改変なし）。

## Verdict

**CONDITIONAL PASS（要修正 4 件）**. 本文・状態色・ほぼすべてのコントラストは基準を満たす。しかし **ナビ面のフォーカスリング／ aktive indicator (2.32:1)** と **入力・ボタン境界 `border-strong` (1.62〜1.84:1)** の 2 箇所は 3:1 を明確に下回り、キーボード操作時の現在地・入力枠が知覚できない。加えて挙動面で **htmx 差し替え後のフォーカス復旧** と **チャート代替テーブルのキーボード到達順序** に仕様上の穴がある。これらは SM-7 / SM-8 / AD-7 の直接対象であり、文明的（文言追加）修正で解消可能なので条件付き通過とする。修正前に実装へ渡さないこと。

---

## 1. コントラスト監査（python 相対輝度算出・実測値）

算出式: sRGB を 0.03928 閾値でリニア化し `L=0.2126R+0.7152G+0.0722B`、`ratio=(Lhi+0.05)/(Llo+0.05)`。

### 1.1 本文テキスト 4.5:1 — 全パス

| Ink | raised `#FFF` | base `#F7F8FA` | sunken `#EEF1F5` | hover `#E8F0F7` |
|---|---|---|---|---|
| ink-primary `#1B2430` | 15.65 ✅ | 14.73 ✅ | 13.82 ✅ | 13.59 ✅ |
| ink-secondary `#4A5666` | 7.46 ✅ | 7.02 ✅ | 6.59 ✅ | 6.48 ✅ |
| ink-muted `#5C6978` | 5.60 ✅ | 5.27 ✅ | 4.95 ✅ | 4.87 ✅ |
| ink-link `#2B5F8A` | 6.76 ✅ | 6.36 ✅ | 5.97 ✅ | 5.87 ✅ |
| up `#0F7A55` | 5.34 ✅ | 5.02 ✅ | 4.71 ✅ | 4.63 ✅ |
| down `#B42318` | 6.57 ✅ | 6.19 ✅ | 5.80 ✅ | 5.71 ✅ |
| warning `#8A5A00` | 5.93 ✅ | 5.58 ✅ | 5.23 ✅ | 5.15 ✅ |

 DESIGN.md L182 の「一次文字は 14:1 超」「Muted は 4.5:1 以上」は実測と整合。ただし **up 系は余裕が薄い**: up on hover = 4.63:1、up on up-surface = 4.76:1。アンチエイリアス・古いブラウザの丸めで 4.5 を割るリスクがあるため、余裕を 0.3 以上取るなら `#0C6C4A` 前後の濃緑を推奨（参考文献値ではなく後述のとおり実測で再確認）。

### 1.2 状態色・バッジ 4.5:1 — 全パス

- up on up-surface `#E8F5EE` = **4.76:1** ✅（薄いが合格）
- down on down-surface `#FDECEA` = **5.75:1** ✅
- warning on warning-surface `#FFF6E0` = **5.51:1** ✅
- running: ink-link on surface-hover = **5.87:1** ✅
- 大文字 3:1: up/down/ink-link/warning on raised = 5.34 / 6.57 / 6.76 / 5.93 ✅

`.status-badge` / `.error-banner` の色設計は SM-8 を満たす。`error-banner` の枠も down 同心で 6.57:1 あり問題なし。

### 1.3 主要ボタン・ナビ文字 — パス

- ink-inverse on surface-nav = **15.65:1** ✅（EXPERIENCE L21「純黒反転なし」の方針どおりible）
- 主操作ボタン: ink-inverse on ink-link = **6.76:1** ✅

### 1.4 不合格: フォーカスリング / nav indicator 2.32:1 🔴

| ペア | 実測 | 要求 | 判定 |
|---|---|---|---|
| focus-ring `#2B5F8A` on surface-nav `#1B2430` | **2.32:1** | 3:1 (非テキスト UI) | **FAIL** |
| ink-link (active indicator) on surface-nav | **2.32:1** | 3:1 (UI)/4.5:1 (文字) | **FAIL** |
| focus-ring on raised/base/sunken/hover/tinted | 6.76 / 6.36 / 5.97 / 5.87 / 6.03 / 5.91 | 3:1 | ✅ |

DESIGN.md L227 は「フォーカスリングは帯内でも可視」と明記するが、実際のトークンでは暗い帯に同系色の青を置いており 2.32:1 しかない。EXPERIENCE L100「フォーカスリングはキーボード操作時に常に可視」と直接矛盾する。**キーボード 100% (SM-7) の必須経路で現在地が見えない。**

**修正（具体的）**: nav 用に専用トークンを追加し、ライト面用 `focus-ring` とは分離する。
- `nav-focus-ring` / `nav-active-indicator` = **`#B9D6F2`**（nav `#1B2430` 上 **10.41:1**。act indicator は帯左端の細線＋太字の併記を維持）
- 代替候補: `#9DCBF0` 9.12:1 / `#8EB8E0` 7.52:1。現在地テキストが白のままなら非テキスト 3:1 を満たす `#7FB2F0` (7.10:1) でも可。
- ナビ項目テキスト自体は ink-inverse 15.65:1 を維持し、インジケータ色のみ差し替える（配色意味論「青＝操作可能／現在地」は DESIGN L183 のとおり維持可能）。

### 1.5 不合格: 入力・ボタン境界 `border-strong` 1.62〜1.84:1 🔴

| ペア | 実測 | 要求 | 判定 |
|---|---|---|---|
| border-strong `#B7C0CC` on raised `#FFF` | **1.84:1** | 3:1 | **FAIL** |
| border-strong on base `#F7F8FA` | **1.73:1** | 3:1 | **FAIL** |
| border-strong on sunken `#EEF1F5` | **1.62:1** | 3:1 | **FAIL** |

`button.secondary-border` および入力枠（`filter-bar` 内の input/select）に使われる `border-strong` は、WCAG 1.4.11 Non-text Contrast の「入力境界を識別するのに必要な境界線」に該当し 3:1 が要求される。1.6〜1.8:1 では outline がほとんど見えず、フォーム validation (FR-10) の「どの入力欄か」が判別できない。

**修正（具体的）**: `border-strong` を **`#7A8698`** に変更（raised 3.69 / base 3.47 / sunken 3.26 — 全面で 3:1 余裕あり）。より確実なら **`#5C6978`**（5.60 / 5.27 / 4.95）を `ink` 系と兼用してもよい。表中の罫線 `border-hairline` は情報境界ではないため現状維持で可。

### 1.6 不合格: チャートの十字カーソル／グリッド 3:1 未満 🟠

| 要素 | 実測 | 要求 | 判定 |
|---|---|---|---|
| crosshair = border-strong `#B7C0CC` on frame `#FFF` | **1.84:1** | 3:1 | **FAIL** |
| grid = surface-sunken `#EEF1F5` on frame `#FFF` | **1.13:1** | 3:1 | **FAIL** |
| axis = ink-muted `#5C6978` on frame | 5.60:1 | 4.5:1 (文字) | ✅ |
| up / down 線 on frame | 5.34 / 6.57 | 3:1 | ✅ |

十字カーソルは「データ_point の現在位置を示す UI コンポーネント」であり、1.4.11 の対象。グリッド线图の実測 1.13:1 は contraryに DESIGN L234「グリッド `{colors.surface-sunken}`」のままでは、背景差だけでは線が見えず目盛りとして機能しない。**修正**: crosshair を 1.5 で提案した `#7A8698`（3.69:1）に変更。グリッドは「装飾的補助線」として許容するなら現状維持でもよいが、目盛りとして意味を持たせるなら `#D0D6DF` 程度へ濃くするか、cellent tick ラベル（ink-muted 5.60:1）に依存すると明記する。

### 1.7 スケルトンのシマー 1.02:1 🟡（要設計メモ）

`skeleton.shimmer = surface-hover #E8F0F7` on `base = surface-sunken #EEF1F5` = **1.02:1**。これは「読み込み中」を示す非テキスト視覚表示として事実上不可視。ただし WCAG 上ローディング演出そのものに 3:1 は必須ではなく、NO-SHIFT と「高さ固定」が主目的なら例外扱い可能なため **低重大度**。DESIGN L237「点滅はゆっくり、光るアニメーションは禁止」とあるため、光らせず一定の面差で good とし、scr リーダー向けには separate な `aria-busy="true"` + 完了時の `aria-live` 告知（後述）に依存させる旨を明記推奨。

---

## 2. 挙動レビュー（FR-3b / SM-7・9 / AD-7 / AD-13）

### 2.1 🔴 高: htmx 差し替え後のフォーカス復旧が不完備

EXPERIENCE L88 は「`hx-swap-oob` または明示的な focus 移動」と alternative を並べるだけで、対象フラグメントごとの復旧先が定義されていない。Flow 1 step 5 では「フォーカスはステータスバッジに戻る」とあるが、**status badge に `tabindex="-1"` を付与する要件が無い**。htmx の swap で DOM が差し替わるとフォーカスは `body` に逃げる（AD-7 の明示要件と矛盾）。

**修正**: `status-badge` に `tabindex="-1"` を必須化し、完了フラグメントを swap した遷移先として仕様に明記。`hx-swap-oob` を使う場合は OOB 対象にも `tabindex="-1"` と `id` を付与し、`htmx:afterSwap` で `_focus()` を呼ぶ手順を EXPERIENCE L88 に具体例として追記する。全フラグメントについて「swap 後の focus 権限者（トリガ or 結果 or バッジ）」を 1 つ決めて表化すること（AD-7 を満たす）。

### 2.2 🔴 高: 部分失敗エラー・フラグメントの「role=alert とフォーカス」の優先関係が曖昧

EXPERIENCE L63 は error html に `role="alert"` を必須化（✅ AD-12 と整合）する一方、L75「部分失敗では he_app 全体のエラーに昇格させない」とある。`role="alert"` は assertive 広告であり、評価額 widget の読み上げ中に差し替わると本文を遮る。**aria-live discipline (L101) と衝突する**。

**修正**: `partials/error.html` は `role="alert"` を維持しつつ、`aria-live` を明示的に `assertive` に限定し、ジョブ状態変化や件数更新（L101 の `polite`）とは別チャンネルに分けることを明記。「状態変化時だけ告知」のルールを error fragment に適用外と定義する。

### 2.3 🟠 中: チャート代替テーブルへの到達手段が未定義

L61 / L102 は「テキスト代替として OHLCV の表を同一画面に置く」と要件化するが、**タブ切替時に表が再描画され、フォーカス顺序が chart → table → tabs のどの並びかが未指定**。Flow 2 step 3 の `ArrowRight` は時間足タブの choices 内apped走路であり、from chart クロスヘアへ `Tab` で移動する経路が明示されていない。SM-7「keyboard 100%」のうちチャート値読み取りが曖昧。

**修正**: 代替テーブルを `<table>` として `<caption>` 付きで chart 直後に置き、chart canvas に `tabindex="0"` + `role="img"` + `aria-label`（期間・终値・出来高の要約）を付与。タブパネルに `aria-controls` / `aria-selected` を付け、矢印キー移動後にフォーカスを新パネルへ明示移動する手順を追記（AD-13 の single adapter に集約）。

### 2.4 🟠 中: 360px の表横スクロール「脱出」が仕様化されていない

L103 / L123 は「横スクロールは表のみ、列見出し・行番号・操作列は固定」と正しく書く。しかし **横スクロール領域から `Tab` で次要素へ出るときの操作** が未定義。内部に 50 行 × n 列のフォーカス可能セルがあると、キーボード利用者は 360px 画面で「スクロール領域の外（ページネーション／フッタ）へ出る」まで多数の Tab を強いられる（Flow 3 climax と矛盾）。

**修正**: 表の折り返し領域に `tabindex="0"` + `role="region"` + `aria-label="スクリーニング結果（横スクロール可能）"` を付与し、区域から `Tab` 一回で次ランドマークへ移れる「escape hatch」を明記。固定列（行番号・操作）は `position: sticky` の実装要件として DESIGN/EXPERIENCE に反映済みであるが、フォーカス可能被 adjusted が fixed 列に隠れないよう `scroll-margin`  also を指定する。

### 2.5 🟠 中: ウィジェット並び替えのキーボード操作は定義済みだが aria-live が無い

L58 の Space 掴み／矢印移動／Enter 確定／Esc 取消は BMad の模範的パターンで問題なし。しかし **並び順の変更がスクリーンリーダーに告知されない**。視覚的には移動が見えても SR ユーザーは「どの位置に moved か」を知れない。SM-7 の「キーボード不完結」回避には、操作完了時に `aria-live="polite"` で「評価額を2番目に移動しました」を 1 回だけ通知する要件が必要（L101 の「変化時だけ」に合致）。**修正**: L58 に当該 live 告知を 1 文追加。

### 2.6 🟡 低: フォーム validation 告知の具体が無い

Flow 4 失敗ブランチ L167 は「必須入力にフォーカスを戻し『必須項目です。』を表示」と_action_は書くが、`aria-invalid="true"` / `aria-describedby` によるエラー関連付けが未指定。また backtest 実行結果エリアの `role="alert"` は L76 にあり ✅。**修正**: L64/L167 に `aria-invalid` + `aria-describedby` + error id の必須化を追記（FR-10 / 1.4.1 Uses of Color 対策）。

### 2.7 🟡 低: target size の明記なし

WCAG 2.1 AA には 2.5.5 Target Size は AAA（2.5.8 は 2.2 AA）のため必須ではない。但し `row-height: 32px` の表内ボタン / 8 時間足タブは 24px 以下になり得る。v1 の internal tool では許容だが、EXPERIENCE L85「キーボードが主経路」を標榜するなら、タブ・アイコンボタンの最小 24×24px（spacer 込み 32px）を design token に 1 行添えると堅牢。

---

## 3. FR / SM 対応マトリクス

| 要件 | 状態 | 根拠 |
|---|---|---|
| FR-3b / SM-8 4.5:1 (大 3:1) | ✅ 本文・状態は全パス / ⚠ 枠・crosshair は 3:1 未達 | §1.4, §1.5, §1.6 |
| SM-7 keyboard 100% | ⚠ 要修正 | §2.1 focus 復旧、§2.2 alert 競合、§2.3 chart 経路 |
| SM-9 360/1920 | ⚠ 要修正 | §2.4 escape hatch |
| AD-7 全 fragment a11y | ⚠ | §2.1, §2.2 |
| AD-13 chart tooltip hover+focus | ✅ 仕様上存在 / ⚠ focus 経路未定義 | §2.3 |
| FR-3a widget keyboard reorder | ✅ 操作定義 / ⚠ live 告知なし | §2.5 |
| role=alert error fragment | ✅ (但し live 分離要) | §2.2 |
| aria-sort 実値更新 | ✅ L59 明記 | — |
| 色のみ依存しない | ✅ 符号・テキスト・アイコン併記明記 | — |

---

## 4. 修正チェックリスト（実装前に対応）

1. **[高]** `nav-focus-ring` / `nav-active-indicator` = `#B9D6F2` をトークン追加（nav 上 10.41:1）。DESIGN L227 + L28 を更新。
2. **[高]** `border-strong` = `#7A8698` に変更（全ライト面で ≥3.26:1）。button / input / chart crosshair に波及するため 1 箇所で対応可。
3. **[高]** `status-badge` に `tabindex="-1"` を必須化し、htmx swap 後の focus 移動先をフラグメント別に表化（EXPERIENCE L88 追記）。
4. **[中]** `partials/error.html` の `role="alert"` を `polite` 系ステータスと別チャンネルと明記（L63/L101）。
5. **[中]** 代替 OHLCV テーブルを `<caption>` 付き `<table>` とし、canvas `role="img"` + tab パネル `aria-controls` を定義（L61/L102）。
6. **[中]** 360px 表領域に `role="region"` + `tabindex="0"` の escape hatch を明記（L103/L123）。
7. **[中]** widget 並び替え完了の `aria-live="polite"` 告知を 1 文追加（L58）。
8. **[低]** validation に `aria-invalid` / `aria-describedby` を関連付け（L64/L167）。
9. **[低]** `skeleton` のシマーは非視覚依存である旨と `aria-busy` 併用を明記（L71/DESIGN L237）。
10. **[低]** up 系の 4.63〜4.76:1 は余裕が薄いため、余裕確保なら `#0C6C4A` 近傍へ調整（任意）。

---

## 5. 結論

コントラストの「本文・状態」設計は秀逸で、SM-8 の主要部は满足済み。**ボトルネックはすべて「境界線（border-strong / focus-ring on nav / crosshair）」と「htmx 差し替え時のフォーカス」に集中**している。チェックリスト 1〜3 を反映すれば **PASS に昇格可能**。反射的_func は不要で、トークン 2 つと仕様文 3 文の修正で済む。実装フェーズへ渡す前に当 reviews を spine へマージすること。
