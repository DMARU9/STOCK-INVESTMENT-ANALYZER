# 業績予想修正 XBRL フィクスチャ

概念名・次元・scale/sign の根拠は実 XBRL（やのしん TDnet API 経由で
取得した実開示 ZIP、2026-12-15 時点）で確認済みです。
本フィクスチャは実ファイルの最小再現（数値は実測値をそのまま使用）。

| ファイル | 対象 | 実測根拠 |
|---|---|---|
| `consolidated_with_dividend-ixbrl.htm` / `.zip` | 連結・配当修正あり（3449型） | 3449 実開示。`tse-rvfc-34490-...zip` 内 `tse-rvfc-34490-202612154596379-ixbrl.htm`。修正前 `PreviousMember`／修正後 `CurrentMember` × `ForecastMember`、配当は単体次元 `AnnualMember`/`YearEndMember` × 前後、理由は `ReasonForForecastCorrection` / `ReasonForDividendForecastCorrection` |

## 共通の構造（実測）

- ZIP 内文書は `tse-rvfc-{code5}-{yyyyMMdd}{serial}-ixbrl.htm`
  （配当のみの開示は `tse-rvdf-...`）。JPX 恒久アーカイブには存在しない
  （404 実測）ため、取得元は TDnet の `url_xbrl` です
- 軸: `ConsolidatedNonconsolidatedAxis` / `PreviousCurrentAxis`
  （PreviousMember=前回発表予想 / CurrentMember=今回修正予想）/
  `ResultForecastAxis` / `AnnualDividendPaymentScheduleAxis`
- 金額は `scale="6"`（百万円→円）＋負数は `sign="-"`
- レンジ予想は LowerMember / UpperMember の nil fact として現れます
