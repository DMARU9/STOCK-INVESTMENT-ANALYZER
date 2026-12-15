# 決算短信サマリー XBRL フィクスチャ

概念名・次元・scale/sign の根拠は実 XBRL（JPX 恒久アーカイブ
`www2.jpx.co.jp/disc/...` から取得）で確認済みです。
本フィクスチャは実ファイルの最小再現（数値は実測値の一部を模しています）。

| ファイル | 対象 | 実測根拠 |
|---|---|---|
| `consolidated_2q_jgaap-ixbrl.htm` / `.zip` | 連結 2Q J-GAAP（ワタミ型） | 7522 ワタミ 2Q短信。`NetSales` 等は `CurrentAccumulatedQ2Duration_*_ConsolidatedMember_ResultMember`、財政は `*Instant_*`、現金は 2Q 短信に概念自体なし（欠損）、予想 fact は nil（欠損）。株式数は単体次元で提出 |
| `consolidated_fy_ifrs-ixbrl.htm` | 連結 FY IFRS（G-ハイブリッド4260型） | 4260 本決算。IFRS 拡張概念 `SalesIFRS` / `TotalAssetsIFRS` / `EquityAttributableToOwnersOfParentIFRS` / `CashAndCashEquivalentsAtEndOfPeriodIFRS` 等。負数値は `sign="-"` で表現。経常利益（`OrdinaryIncome`）は IFRS に無し（欠損） |
| `nonconsolidated_fy_jgaap-ixbrl.htm` | 単体 FY J-GAAP | 連結 fact が無い短信。純利益概念は `NetIncome`（連結の `ProfitAttributableToOwnersOfParent` と異なる）を検証 |

## 共通の構造（実測）

- ZIP 内 `XBRLData/Summary/*-ixbrl.htm` がサマリー本体（訂正 ZIP には無い）
- 次元: `ConsolidatedNonconsolidatedAxis`（ConsolidatedMember /
  NonConsolidatedMember）、`ResultForecastAxis`（ResultMember /
  ForecastMember）、配当は `AnnualDividendPaymentScheduleAxis`
  （SecondQuarterMember / YearEndMember 等）
- 金額は `scale="6"`（百万円表示）＋負数は `sign="-"`。
  比率（自己資本比率）は `scale="-2"` で分数化（42.0% → 0.42）されます
- 株式数（発行済・自己株式）は連結短信でも単体次元で提出されます
- `forecast_2q_*`（2Q累計予想）専用軸は実測ファイルに存在しません。
  2Q短信の Forecast は通期予想側に集約されるため、本基盤では常時欠損として扱います
