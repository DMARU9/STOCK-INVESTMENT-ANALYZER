# EDINET XBRL 回帰テスト用フィクスチャ

EDINET 有価証券報告書 XBRL の構造を最小限に再現したフィクスチャ。
実書類の取得には EDINET サブスクリプションキーが必要なため、**実書類のXBRLそのものではなく**、
公開済みの決算数値と実際の XBRL 構造（名前空間・コンテキスト軸・DEI 要素・context member）を
手元で再構成したものである。数値の出典は各社の公表決算（有価証券報告書・決算短信）とし、
検証時は公表値との一致を確認する。実書類由来のXBRLへ差し替える場合は、
EDINET から取得したインスタンス文書をそのまま置くこと。

| ファイル | 出典（企業・書類・提出日） | 用途 |
| --- | --- | --- |
| `toyota_7203_fy2025_jpgaap_consolidated.xbrl` | トヨタ自動車（7203）有価証券報告書 第121期（2024-04-01〜2025-03-31）、2025-06 提出 | 日本基準・連結。連結（無印）と個別（NonConsolidatedMember）・セグメントの混在から連結を選べるか |
| `sony_6758_fy2025_ifrs_consolidated.xbrl` | ソニーグループ（6758）有価証券報告書 第108期（2024-04-01〜2025-03-31）、2025-06 提出 | IFRS 適用企業。`jpigp_cor` の売上収益・営業利益・EPS・営業CF・資産・持分を取得できるか |
| `toyota_7203_fy2025_ifrs_extension_consolidated.xbrl` | トヨタ自動車（7203）有価証券報告書（doc_id=S100VWVY、2024-04-01〜2025-03-31）、2025-06-18 提出 | IFRS 適用だが連結売上収益を拡張タクソノミ（`jpcrp030000-asr_E02144-000`）で提出するトヨタ型（PR12）。ローカル名一致＋memberなし連結限定で売上48.04兆円・EPS359.56円を取得し、セグメント値・単体値・製品売上のみの要素（`SalesOfProductsIFRS`等）を拾わないこと |
| `mufg_8306_fy2025_bank_consolidated.xbrl` | 三菱UFJフィナンシャル・グループ（8306）有価証券報告書 第20期（2024-04-01〜2025-03-31）、2025-06 提出 | 銀行業。経常収益（`OrdinaryIncomeSummaryOfBusinessResults` / `OrdinaryIncomeBNK`）を `net_sales` に入れないこと、個別混在時も連結を選ぶこと |
| `nomura_8604_fy2025_securities_consolidated.xbrl` | 野村ホールディングス（8604）有価証券報告書 第125期（2024-04-01〜2025-03-31）、2025-06 提出 | 証券業。売上高ではなく営業収益（`OperatingRevenueSEC` / `OperatingRevenue1SummaryOfBusinessResults`）を `net_sales` に入れること、個別混在時も連結を選ぶこと |
| `standalone_only_fy2025_jpgaap_nonconsolidated.xbrl` | 連結財務諸表を作成しない企業の構造を再現（特定企業の実書類ではない。DEI=無、無印コンテキストのみ） | 単体のみ提出の企業では無印コンテキストが単体値。`is_consolidated=False` と判別できるか |

数値は公表値の概数。構造は EDINET の XBRL インスタンス（`xbrli:context` + `contextRef`）に
準拠し、`edinet_xbrl` パッケージでそのままパースできる。
