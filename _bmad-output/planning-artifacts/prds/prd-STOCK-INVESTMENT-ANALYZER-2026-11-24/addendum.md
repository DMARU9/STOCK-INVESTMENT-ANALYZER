# Addendum — STOCK-INVESTMENT-ANALYZER 大幅改革

PRD 本文には載せないが、downstream（UX / Architecture / Stories）で必要になる判断材料・却下理由・選択肢の記録。

## UI 基盤の技術選定（PRD §1, §6.2 の補足）

- **ユーザー選択**: 「完全モダナイズ」。既存 Jinja2 + Bootstrap + Lightweight Charts を前提としない。
- **却下した代替**:
  - *既存スタック維持* — ユーザーが「フロントが洗練されていない」と明確に問題視しており、段階的改善では主眼を満たせないと判断。
  - *Jinja2 脱却を PRD 要求化* — 具体的技術を要求に固定すると Architecture の判断領域を不当に狭める。PRD が守るべきは結果（4画面・性能・a11y・API契約）であり手段ではない。
- **PRD が課す制約**: 既存 REST API 契約の非破壊維持、UJ-1〜UJ-4 の完了、WCAG 2.1 AA、360〜1920px レスポンシブ。
- **Architecture に委ねる事項**: SPA / HTMX / その他、テンプレート層の去就、ビルドパイプライン、Lightweight Charts の代替比較。
- **再評価トリガ**: 選定結果が新規インフラ（API Gateway 等）や大規模な認証基盤変更を伴う場合は Correct Course（`bmad-correct-course`）を検討する。

## 認証・ユーザー設定画面を v1 外にした判断

- 当初ユーザーは全5画面（認証・設定含む）を選択していたが、後の確認で v1 外に変更した（memlog entries 8, 10）。
- 既存の JWT / bcrypt 基盤（`app/api/v1/auth.py`, `app/services/auth/`）は **変更しない**。UI モダナイズの対象からも除外する。
- v2 以降で認証画面を実装する際は、本 PRD の UJ に該当するシナリオを追加し、新 PRD または Update モードで要求を定義する。

## 入力照合で v1 外とした spec 項目（reconcile-frontend-spec.md 反映）

- **クライアント側イベントログ／監視（spec §4.4）**: 内部ツールで監視基盤が無いため v2 に繰り延べ。障害解析は当面サーバ側ログと手上確認に依存する。
- **銘柄詳細の関連ニュース（spec §3）**: ニュースはダッシュボード FR-2（主要インデックスと最新ニュース）に集約し、銘柄詳細側は v1 外。backend のニュース API も追加しない。
- **バックテストの期間比較（spec §3）**: 「期間指定」（FR-10）と「期間比較」は別機能。比較は v2 に繰り延べる。
- **ウィジェットカスタマイズ（spec §3）**: 採用し FR-3a として追加。Appendix A.6 の「カスタマイズ不可レイアウトはアンチパターン」という調査結果と矛盾しないよう、利用者の表示・並び選択を v1 に含める。保存先は Architecture で選ぶ。
- **a11y / レスポンシブの受入基準（spec §4.2 / 4.3）**: 性能と同じ粒度に昇格し FR-3b と SM-7〜9 を追加。Appendix A.6 の aria-sort・色覚配慮・仮想スクロールの知見を要求に昇格させた。

## バックエンド見直しの範囲

- 対象: アーキテクチャ整合（レイヤー依存順）、API レスポンス改善（ページネーション / N+1 解消 / Pydantic スキーマ）、未実装機能の backend 追加。
- 対象外として明示されたもの: データ取得の効率化（yfinance / EDINET の並列取得チューニング、レート制限、リトライ再設計）。
- 既存の重複整理判断（`docs/develop-guide/refactor-decisions.md`）を尊重し、converter / fetcher / saver / parser の新規共通化は行わない。今回のアーキテクチャ是正は、UJ 直結の修正ファイルに限定する。

## 性能目標の出典

- 初期表示 3 秒 / 操作 200ms / チャート描画 1 秒は `docs/frontend/frontend_spec.md` §4.1 の記載。“実装のシニア判断により緩和可” という但し書きがあるが、本 PRD は目標値を維持し、緩和する場合は Open Question として PM 承認を取るものとする。
