---
title: ダッシュボード初期描画パフォーマンス BaseLine（Story 1.4）
story: 1-4-ダッシュボード描画と3秒目標
measured_at: 2026-11-25
status: measured
---

# ダッシュボード初期描画 実ブラウザ計測

Story 1.4 の決定 A（新規データソースを作らず、3秒目標を実測で検証する）に従い、
`/` の骨格表示から4ウィジェットのフラグメント差し替え完了までを実ブラウザで3回計測した。

## 条件

| 項目 | 値 |
| --- | --- |
| ブラウザ | Chrome 153.0.8010.12（Playwright 2.0 系同梱 Chromium headless shell / executable_path 明示） |
| 計測回数 | 3 回（同一ブラウザ・新規ページ・キャッシュなし） |
| ビューポート | 1280 x 900 |
| ネットワーク | CDN（Bootstrap 5.3.9 / htmx 2.0.11 / Alpine 3.17.5）は到達可能（HTTP 200） |
| 基本データセット | 保有 50 件（`account_portfolios`）・株価 1000 行（`latest_stocks_1d`）をローカル SQLite に投入 |
| アプリ | `app.main:app` を uvicorn で起動（`ENV=test`, `DATABASE_URL=sqlite+aiosqlite:////tmp/perf.db`） |
| 認証 | フラグメント要求は Playwright の `htmx:configRequest` で有効な JWT を注入（計測用、アプリコード変更なし） |
| 完了定義 | `document.querySelectorAll('.widget-card__body .skeleton').length === 0` かつ4ボディがそれぞれ1つ以上の子要素を持つ |
| 補助計測 | PerformanceObserver の `layout-shift`（buffered, `hadRecentInput` 除外）で CLS を記録 |

指数・ニュースフラグメントは決定 A に従い意図的に 503 を返す。
`hx-on::before-swap` で共有エラー契約（`partials/error.html`）を差し替えるため、
これらも「データ到着（エラー表示への差し替え）」として完了条件に含める。

## 結果

| Run | 主要パーツ描画完了 (ms) | CLS |
| --- | --- | --- |
| 1 | 278.1 | 0 |
| 2 | 283.4 | 0 |
| 3 | 225.3 | 0 |

- **p95（3回中の最悪値）: 283.4 ms** — 3秒目標（3000 ms）を大幅に下回る。
- **中央値: 278.1 ms**
- **CLS: 0**（3回すべて）— 骨格とフラグメントで高さが変わらずレイアウトシフトなし。
- 目標未達ではないため、目標緩和は行わない。

## 手動確認

- 4ウィジェットすべてで描画完了までレイアウトが動かないこと（CLS 0 で裏付け）。
- Tab 順: ナビ4項目 → 指数・ニュースのエラー内「再試行」ボタン2個。部分失敗時に他ウィジェットは通常描画のまま。
- 部分失敗ウィジェットの `[role=alert]` は `tabindex="-1"` でフォーカス可能、`hx-on::after-swap` で差し替え後にフォーカスが移ることを実ブラウザで確認。

## 自動 perf gate

**導入しない。** 本記録は Story 1.4 の1回限りの手動ベンチマークであり、CI や pytest にパフォーマンスゲートを追加しない。
ブラウザバイナリと基本データセットの準備が必要なため、自動化は運用コストに対して効果が小さいと判断する。
