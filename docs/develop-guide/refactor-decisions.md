# 重複整理の判断記録（refactor-decisions）

このドキュメントは `spec-refactor-and-fast-tests` の Story 4（コード・テストの重複整理）で
調査した同名モジュール群について、「共通化する / 現状維持とする」の判断と根拠を記録する。

調査対象は `app/services/data_synchronization/market_data/` 配下の converter / fetcher /
saver / parser と、`tests/e2e/utils.py` の DB 検証ヘルパー。各行数の基準は
`baseline_revision: 1142ef66dc36364624694a6805e09202043550e1` 時点。

## 判断の方針

- 既に `_core/` に基底クラス・Mixin が存在し、各モジュールがドメイン固有の差分だけを
  実装している場合は **現状維持**（追加の共通化は行わない）。
- repository / schema / XBRL タグなどドメイン固有の値が処理本体に埋め込まれており、
  抽出すると呼び出し規約や挙動を変えずに済まない場合は **現状維持**。
- 抽出自体が副作用を持たず、全呼び出しで同じ引数・戻り値・ログ文言が維持できる場合のみ
  **共通化** を実施する。

## converter

共通化可否: **現状維持**（既存の `EdinetBaseConverter` による共通化済み）。

| ファイルパス | 行数 | 判断 | 根拠 |
|---|---:|---|---|
| `app/services/data_synchronization/market_data/edinet/balance_sheet/converter.py` | 87 | 現状維持 | `EdinetBaseConverter[EdinetBalanceSheetCreate]` を継承。`_normalize_fields` / `_build_model` が貸借対照表固有（勘定科目・集計フラグ）。基底側に吸収すると型パラメータとスキーマが混在する。 |
| `app/services/data_synchronization/market_data/edinet/dividend_metrics/converter.py` | 86 | 現状維持 | 単独クラス `DividendMetricsConverter` で Pydantic スキーマと辞書化手順が固有。継承元を新設すると他4件との共通部分は実質 `model_dump()` 1行のみで得られる利益が小さい。 |
| `app/services/data_synchronization/market_data/edinet/edinet_cash_flow_statement/converter.py` | 40 | 現状維持 | `EdinetBaseConverter[EdinetCashFlowStatementCreate]` を継承。40行と小さく、キャッシュフロー固有の変換のみ。 |
| `app/services/data_synchronization/market_data/edinet/profit_and_loss/converter.py` | 97 | 現状維持 | `EdinetBaseConverter[EdinetProfitAndLossCreate]` を継承。年度別・連結/非連結の正規化が損益計算書固有。 |
| `app/services/data_synchronization/market_data/edinet/stock_dividend/converter.py` | 45 | 現状維持 | `EdinetBaseConverter[EdinetStockDividendCreate]` を継承。`_normalize_fields` が配当固有（`dividend_actual` の Decimal 化、`report_type: "annual"` 固定）。 |
| `app/services/data_synchronization/market_data/nikkei225/converter.py` | 114 | 現状維持 | yfinance DataFrame の MultiIndex 展開・JST タイムスタンプ変換・欠損 `Adj Close` 処理と、`to_saver_records()` での辞書変換が日経225固有。基底化すると DataFrame 正規化をドメイン非依存に抽象化する必要があり、型・カラム前提を壊すリスクがある。 |
| `app/services/data_synchronization/market_data/stock_master/converter.py` | 35 | 現状維持 | `StockMasterNormalized.model_dump(exclude_none=True)` のみの 35 行。新規基底を設けても共通化できるのは 1 行で、得られる利益よりファイル追加コストが大きい。 |
| `app/services/data_synchronization/market_data/stock_price/converter.py` | 74 | 現状維持 | `BaseConverter[StockPriceCreate]` を継承済み。タイムフレーム別の Pydantic 変換が本体で、`to_pydantic` / `from_pydantic` は deliberately `NotImplementedError`。`BaseConverter` へ吸収するとこの未実装契約を他ドメインに漏らす。 |

既存の共通基盤: `app/services/data_synchronization/_core/converters/edinet_base_converter.py`
（`EdinetBaseConverter`）、同 `base_converter.py`（`BaseConverter`）。

## fetcher

共通化可否: **現状維持**（既存の `BaseFetcher` / `RetryMixin` による共通化済み）。

| ファイルパス | 行数 | 判断 | 根拠 |
|---|---:|---|---|
| `app/services/data_synchronization/market_data/nikkei225/fetcher.py` | 88 | 現状維持 | `RetryMixin` 継承。単一シンボル `^N225` の yfinance ダウンロードのみ。`max_period` の期間指定と空 DataFrame 返却が固有。 |
| `app/services/data_synchronization/market_data/stock_master/fetcher.py` | 445 | 現状維持 | `BaseFetcher[StockMasterNormalized]` 継承。JPX の Excel ダウンロード・pandas 解析・Pydantic 正規化・マスター値抽出と役割が大きく異なる。`fetch` / `fetch_batch` は明示的に `NotImplementedError`。 |
| `app/services/data_synchronization/market_data/stock_price/fetcher.py` | 342 | 現状維持 | `RetryMixin` 継承。8種類のタイムフレーム変換 (`TimeframeMapping`)、セマフォによる並列制御、複数シンボルの一括解析とフォールバックを含み、日経225フェッチャーと処理が重ならない。 |

既存の共通基盤: `app/services/data_synchronization/_core/fetchers/base_fetcher.py`
（`BaseFetcher`）、同 `retry_mixin.py`（`RetryMixin`）。

## saver

共通化可否: **現状維持**。

| ファイルパス | 行数 | 判断 | 根拠 |
|---|---:|---|---|
| `app/services/data_synchronization/market_data/edinet/balance_sheet/saver.py` | 158 | 現状維持 | `BaseSaver[Dict[str, Any]]` 継承。`EdinetBalanceSheetRepository.upsert` と `find_by_period` を使用。`save_batch` は個別失敗を継続、という挙動を維持する必要がある。 |
| `app/services/data_synchronization/market_data/edinet/dividend_metrics/saver.py` | 76 | 現状維持 | `BaseSaver` を継承せず、repository と session を外部から注入。`EdinetDividendMetricsCreate.model_dump()` → `save_batch()` で、他4件の `create_or_get` + `upsert` 経路とライフサイクルが異なる。 |
| `app/services/data_synchronization/market_data/edinet/edinet_cash_flow_statement/saver.py` | 110 | 現状維持 | `BaseSaver` 継承だが `save_batch` はカウント (`int`) を返し、例外を再送出する。他と戻り値・エラー挙動が異なるため共通化すると破壊的変更になる。 |
| `app/services/data_synchronization/market_data/edinet/profit_and_loss/saver.py` | 184 | 現状維持 | `BaseSaver` 継承。`get_latest_by_sec_code` / `validate_data_sync` などこのドメイン固有の追加メソッドがあり、最大のファイル。 |
| `app/services/data_synchronization/market_data/edinet/stock_dividend/saver.py` | 115 | 現状維持 | `BaseSaver` 継承。`save_single` のログ文言、`save_batch` の個別失敗継続、`get_latest_by_sec_code` など固有の振る舞いを含む。 |
| `app/services/data_synchronization/market_data/nikkei225/saver.py` | 49 | 現状維持 | `Nikkei2251dRepository.upsert_bulk` に特化。空レコードの早期リターン、commit、件数ログの既存契約を保つ必要があり、他 saver との共通部分は `session.commit()` 1 行程度。 |
| `app/services/data_synchronization/market_data/stock_master/saver.py` | 219 | 現状維持 | 5 つの repository を束ね、マスター 4 テーブルの生成・FK 化・500 件バッチ upsert を順序依存で実行するオーケストレータ。ドメイン横断の基底にすると順序と repository 集合を外から注入する設計変更が必要。 |
| `app/services/data_synchronization/market_data/stock_price/saver.py` | 430 | 現状維持 | `BulkSaverMixin` 継承。8 種類のタイムフレーム repository 切り替えと `FieldValidationError` の変換を含む。既存 mixin が共通化の担い手であり、新規基底を重ねる利益がない。 |

`save_single` の骨格（必須フィールド検証 → `create_or_get` → メタデータ除去 → `upsert`）は
4 ファイルで類似しているが、使用する repository / schema と、
`save_batch` のエラー处理和戻り値（リストを返す vs 件数を返す／継続 vs 再送出）が異なる。
共通基底を新設するとこれらを `kwargs` 化する必要があり、呼び出し規約を変えずに安全に
抽出できないため見送る。既存の共通基盤:
`app/services/data_synchronization/_core/savers/base_saver.py`（`BaseSaver`）、
同 `bulk_saver_mixin.py`（`BulkSaverMixin`）。

## parser

共通化可否: **現状維持**。

| ファイルパス | 行数 | 判断 | 根拠 |
|---|---:|---|---|
| `app/services/data_synchronization/market_data/edinet/balance_sheet/parser.py` | 206 | 現状維持 | `BaseParser` + `XMLParserMixin` 継承。貸借対照表の XBRL タグ候補・コンテキストパターンが固有で、`parse_root` の年次ループもドメイン依存。 |
| `app/services/data_synchronization/market_data/edinet/edinet_cash_flow_statement/parser.py` | 144 | 現状維持 | 同上。キャッシュフロー計算書のタグ抽出ロジックが固有。 |
| `app/services/data_synchronization/market_data/edinet/profit_and_loss/parser.py` | 210 | 現状維持 | 同上。損益計算書のタグ候補と連結・非連結のコンテキスト選択が固有。 |
| `app/services/data_synchronization/market_data/edinet/stock_dividend/parser.py` | 187 | 現状維持 | 同上。`XBRL_TAGS["dividend_actual"]` など配当固有。モジュールレベルの `XbrlParser` プレースホルダをテストが monkeypatch しており、共通化すると差し替え点が変わる。 |

`dividend_metrics` には `parser.py` が存在せず、converter / service が XBRL 入力を直接扱う
（`app/services/data_synchronization/market_data/edinet/dividend_metrics/` は
`__init__.py` / `converter.py` / `saver.py` / `service.py` のみ）。

既存の共通基盤: `app/services/data_synchronization/_core/parsers/base_parser.py`
（`BaseParser`）、同 `xml_parser_mixin.py`（`XMLParserMixin`）。

## e2e utils

共通化可否: **共通化を実施**（`tests/e2e/utils.py`、1065 行 → 1065 行）。

| 対象 | 変更前 | 変更後 | 判断 | 根拠 |
|---|---|---|---|---|
| `_verify_table_has_data_async` | engine 生成 / `AsyncSession` / `dispose` を各関数が重複 | `_new_verification_session()` を利用 | 共通化 | クエリ（`select(func.count())`）とエラー時の戻り値 `False`・ログ文言はそのまま維持。 |
| `_cleanup_table_async` | 同上 | 同上 | 共通化 | `delete` + `commit`、エラー時にログのみ（戻り値なし）という挙動を維持。 |
| `_verify_table_is_empty_async` | 同上 | 同上 | 共通化 | `count is None or count == 0` と専用のログ文言をそのまま維持。 |
| `_new_verification_session`（新規） | — | `create_async_engine` + `AsyncSession` を 1 関数に集約 | 共通化 | 引数・戻り値は `(engine, session)`。`dispose` は呼び出し側の `finally` に残し、engine 生成は呼び出し側の `try` の外に置くことで、設定エラー・`dispose` エラーの伝播順を変更前と同一に保つ。 |
| 同期ラッパー 3 関数 | `run_async_safely` で bridge | 変更なし | 現状維持 | シグネチャ `table_class: Any`、戻り値 `bool` / `None` を維持し、3 ヘルバーを呼ぶ 8 ファイルの呼び出しコードを一切変更しない。 |
| `get_test_engine`（22-45 行） | engine 生成 + `dispose` | 変更なし | 現状維持 | `pool_pre_ping` / `pool_size=2` / `max_overflow=3` のチューニングと `dispose` 後の `asyncio.sleep(0.05)` を持ち、`test_relative_strength_e2e.py` の 4 箇所で利用。検証ヘルパーとプール設定・待機粘性が異なるため統合対象外。 |

レビューで判明したため、当初の `@asynccontextmanager` 方式（context manager の
`__aexit__` で `dispose` する）は採用していない。その方式では engine 生成と
`dispose` が呼び出し側の `try` 内で動き、設定不備や `dispose` 失敗が
`except Exception` に捕捉され、従来伝播したはずの例外が `False` / `None` に化けていた。
最終形では「engine 生成は `try` の外」「`dispose` は `finally`」という元の構造を厳密に
復元し、`tests/unit/utils/test_e2e_db_helpers.py` で 3 ヘルバー×3 経路（設定失敗 /
`dispose` 失敗 / クエリ失敗）の等価性を検証している。

同名 unit テスト（app ツリーをミラーした配置）は削除・変更していない。
E2E の実 API / 実 DB 方針、テスト期待値も変更なし。
