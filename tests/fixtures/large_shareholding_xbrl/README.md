# EDINET 大量保有報告書 XBRL フィクスチャ

書類種別コード（金融庁 EDINET API 仕様書 ESE140206.pdf 4-1 参考資料
「書類種別コード」表、p.88-89 で確認済み）:
- `350` = 大量保有報告書（変更報告書も同一コード）
- `360` = 訂正大量保有報告書

XBRL 要素名の出典: EDINET タクソノミ要素リストの大量保有報告書シート
（シート1・29-32）および公開抽出事例で実在が確認されている要素のみ。
本フィクスチャは実書類の最小再現（数値・会社名はテスト用の架空値）。

| ファイル | 対象 |
|---|---|
| `initial_new-ixbrl.htm` / `.zip` | 大量保有報告書（新規5%超、単独提出）|
| `change_joint-ixbrl.htm` / `.zip` | 変更報告書（連名提出2名、5桁証券コード）|
| `correction-ixbrl.htm` / `.zip` | 訂正大量保有報告書（コード360相当）|
| `missing_purpose-ixbrl.htm` / `.zip` | 保有目的・報告義務発生日・EDINETコード・個人法人別が欠損 |
| `missing_name-ixbrl.htm` / `.zip` | 提出者氏名が xsi:nil（落とさず欠損として集計）|
| `no_axis-ixbrl.htm` / `.zip` | 提出者軸なしの単独提出（フォールバック）|

## 共通の構造

- 軸 `LargeVolumeHolderAxis`（メンバー例:
  `LargeVolumeHolderMember1FilerMember`＝提出者、
  `LargeVolumeHolderMember2JointHolderMember`＝共同保有者）
- 表紙: `DocumentTitleCoverPage` / `DateWhenFilingRequirementAroseCoverPage` /
  `ReasonForFilingChangeReportCoverPage`
- 発行者: `NameOfIssuer` / `SecurityCodeOfIssuer`
- 提出者ごと: `Name` / `IndividualOrCorporation` / `PurposeOfHolding` /
  `TotalNumberOfStocksEtcHeld` / `HoldingRatioOfShareCertificatesEtc` /
  `HoldingRatioOfShareCertificatesEtcPerLastReport` / `EDINETCodeDEI`
- 保有割合のインスタンス値は小数（0.0967=9.67%）。表示（%）に scale が
  付き、インスタンス値 = 表示 × 10^scale（例: 表示 6.70・scale=-2 → 0.0670）
- 氏名が `xsi:nil` の提出者（`missing_name`）は落とさず欠損として数える
