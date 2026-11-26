---
title: 'Story 2.2 OHLCV チャートスキーマと価格 API の統一'
type: 'feature'
created: '2026-11-26'
status: 'done'
baseline_commit: 'b9c3db16d98b9cdedfe2fff490c475c279ebaf69'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-2-context.md'
---

<intent-contract>

## Intent

**Problem:** 価格データは8系列ごとに別テーブル・別レスポンス形で公開されており、チャート描画側が扱う単一の契約が無い。`adj_close` と `close` の扱いも曖昧で、最大10,000件の無制限レスポンスが返りうる。

**Approach:** `app/schemas/chart.py::OHLCVPoint` を唯一のチャート契約として導入する。`time` は JST の `YYYY-MM-DD`、`open/high/low/close/volume` を持ち、`adj_close` は `close` へ正規化する（日足系は `YYYY-MM-DD`、intraday 系は `YYYY-MM-DDTHH:MM`）。価格 API は `response_model` を使い ORM を直接返さず、件数上限を設ける。フィールド完全一致・昇順・重複なしを契約テストで固定する。

## Boundaries & Constraints

**Always:** 価格時系列は `time` 昇順・ユニーク。ORM をレスポンスへ直接渡さず Pydantic スキーマを通す。`response_model` を API に付与する。Internal Time は UTC だが表示は JST。件数は上限（100）を超えない。SQL は Repository のみ。`time` 形式は timeframes で異なり、日足系（1d/1wk/1mo）は JST `YYYY-MM-DD`、intraday 系（1m/5m/15m/30m/1h）は JST `YYYY-MM-DDTHH:MM`（秒以下は切捨て）で、同一タイムスタンプのみ排除する。

**Never:** `adj_close` を別フィールドとしてクライアントへ露出、10,000件のような無制限レスポンス、未来時刻の生成、既存 `/api/v1/stock-price/{symbol}/{timeframe}` レスポンスの破壊的変更（新規契約を追加し段階移行する）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY_DAILY | `GET /api/v1/chart/{symbol}/1d` | `OHLCVPoint` の配列、JST 日付昇順、`adj_close` は `close` に統合 | なし |
| HAPPY_INTRADAY | `GET /api/v1/chart/{symbol}/1m` | JST `YYYY-MM-DDTHH:MM` の昇順・ユニーク、同日の複数バーが残る | なし |
| OHLC_FIELDS | 価格行 | `time/open/high/low/close/volume` のみ、余分キーなし | なし |
| ASC_UNIQUE | 複数行 | `time` 昇順かつ重複なし | なし |
| CAP | limit=10000 | 上限100件に制限、`total` は全件数 | なし |
| INVALID_TF | timeframe=`2m` | 既存契約どおり 400/FieldValidationError | 既存 error envelope |
| NO_DATA | Symbol 未登録 | 空配列＋total 0（200） | なし |
| NONE_VALUES | `volume=None` | volume は `None`、0 に置換しない | なし |

</intent-contract>

## Code Map

- `app/schemas/core/base.py:15-31` -- `BaseSchema`（`from_attributes` / `extra="forbid"` / strict types）。新 schema はここを継承。
- `app/models/market_data/stock_price/stock_data.py:14-40,43+` -- 8 系列モデル。`timestamp`（JST）/`adj_close`/`volume`。スキーマ変更なし。
- `app/repositories/market_data/stock_price/stock_data_repository.py:288-320` -- `get_by_symbol_and_range()` は `order_by(desc)`。新規の昇順取得メソッドを追加。
- `app/services/data_synchronization/market_data/stock_price/service.py:41-50,526-583` -- `TIMEFRAME_REPOSITORY_MAP`、`get_stock_data_from_db()`（辞書変換済み・空結果で `RecordNotFoundError`）。再使用可能な層。
- `app/api/v1/stock_price.py:24-61,131-240` -- 既存 `/{symbol}/{timeframe}`（limit 上限10000、`StockPriceData` ローカル定義）。既存契約を変えず新規ルートを追加。
- `app/api/v1/__init__.py:23` -- `/stock-price` 登録済み。新規ルートの追加先。
- `tests/unit/api/v1/test_latest_stocks.py:31-49` -- `route.response_model is X` の契約テスト例。
- `tests/unit/api/v1/test_stock_price.py` -- DummyService パターン。

## Tasks & Acceptance

**Execution:**
- `app/schemas/chart.py`（新規） -- `OHLCVPoint`（time/open/high/low/close/volume、JST 日付正規化 validator）と `OHLCVResponse`（envelope）を定義 -- 全画面が同じ契約を使う単一源。
- `app/repositories/market_data/stock_price/stock_data_repository.py` -- 昇順・上限付き取得メソッドを追加 -- desc から asc への変換を responsibility 明確化。
- `app/services/data_synchronization/market_data/stock_price/service.py` -- DTO 変換（`adj_close`→`close`、JST 日付化）を追加 -- API が ORM を直接触らせない。
- `app/api/v1/stock_price.py`（または新規 module） -- 新規契約ルート `GET /api/v1/chart/{symbol}/{timeframe}` を追加 -- `response_model` を付与し既存 `/stock-price` は変更しない。
- `tests/unit/schemas/test_chart.py`（新規） -- フィールド完全一致／JST 日付／validator のテスト -- I/O Matrix のスキーマ側を検証。
- `tests/unit/api/v1/test_chart.py`（新規） -- `response_model` のHTTP envelope・上限・昇順の契約テスト -- 既存パターン（`test_latest_stocks.py`）に倣う。

**Acceptance Criteria:**
- Given 価格行、when DTO 化、then `time/open/high/low/close/volume` のみの `OHLCVPoint` が返り `adj_close` は `close` に正規化される。
- Given 複数行、when API 応答、then 日足系は JST `YYYY-MM-DD`、intraday 系は JST `YYYY-MM-DDTHH:MM` で昇順かつ重複が無い。
- Given `limit=10000`、when API 応答、then 上限100件を超えない。

## Spec Change Log

## Review Triage Log

## Design Notes

既存 `/api/v1/stock-price/{symbol}/{timeframe}` は他画面（E2E含む）が利用しているため変更しない。新規 `/api/v1/chart/{symbol}/{timeframe}` で Story 2.3 以降が使う単一契約を提供する。DTO 変換時に `adj_close` が非 None なら `close = adj_close`、None なら既存 `close` を維持する（欠損を 0 に置換しない）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' -q tests/unit/schemas/test_chart.py tests/unit/api/v1/test_chart.py` -- expected: all pass。
- `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: all pass。
- `poetry run flake8` / `poetry run black --check` -- expected: changed Python files clean。

## Auto Run Result

Status: done
Blocking condition: none

## Review Triage Log

### 2026-11-26 — Review pass 1
- verdicts: 13 findings — high 2, medium 6, low 3, maybe-false 2
- findings:
  - `[high]` `[bad_spec]` `time` を全タイムフレームで `YYYY-MM-DD` に丸めるため、1m/5m/15m/30m/1h の同日バーが1件に潰れる。Story 2.3 の8タイムフレーム描画と両立しない → spec を修正し、日足系は `YYYY-MM-DD`、intraday 系は JST `YYYY-MM-DDTHH:MM` とする。
  - `[high]` `[patch]` `app/api/v1/chart.py` の `except Exception` が `FieldValidationError`(400) を `ServiceError`(500) に変換し内部例外文を露出。既存 `/stock-price` と同じく `AppException` を先に再 raise。
  - `[medium]` `[patch]` `OHLCVPoint` が NaN/Infinity を受け入れ、`JSONResponse` の `allow_nan=False` で 500 になる。`allow_inf_nan=False`／有限値 validator を追加。
  - `[medium]` `[patch]` `OHLCVResponse` が unsorted／重複 `time` を受け入れ、"昇順・ユニーク" の Always 制約がスキーマで守られない。model_validator を追加。
  - `[medium]` `[patch]` 重複排除が SQL の LIMIT/OFFSET 後に行われ、`total` は生行数。ページ間で同日が異なる close で再出現しうる。重複排除を 페이지ング前（Repository の DISTINCT または window function）へ。
  - `[medium]` `[patch]` HTTP 契約テストが FakeService で short-circuit しており、JST 変換・昇順・重複排除の結果が API 応答へ届く経路が未検証。実 Service＋fake repo を注入した HTTP テストを追加。
  - `[medium]` `[defer]` ascending 取得が最古100件を返すため、長期銘柄では数年前のデータのみ表示。直近ウィンドウの既定値は Story 2.3 のチャート要件と併せて設計する。
  - `[medium]` `[defer]` Repository の `start`/`end` が未使用のデッドコード。`/chart` が date range を公開しないため、2.3 の要件確定後に公開する。
  - `[medium]` `[defer]` `volume=None` は production で到達不能（モデルが `nullable=False, default=0`）。Epic の「欠損を 0 で埋めない」契約とは矛盾するため、マイグレーション方針を別途決定する。
  - `[low]` `[patch]` `schemas/__init__.py` が `OHLCVPoint` / `OHLCVResponse` を export していない。Story 2.3/2.4 が単一契约を import できない。
  - `[low]` `[patch]` `ClassVar[None]` + no-op `field_serializer` は到達不能なデッドコード。フィールド除外の意図をコメントで明示するか簡素化。
  - `[low]` `[defer]` 実 DB に対する integration/E2E がない。Spec の Verification は unit のみを要求しており、範囲外。
  - `[maybe-false]` INVALID_TF の error_code が `VALIDATION_ERROR`（path pattern）になり spec の `FieldValidationError` と一致しない。400 は返るが error code を HTTP テストで固定する。
  - `[maybe-false]` `time: str` は AD-13 の `date` と異なるが、spec が `YYYY-MM-DD` 文字列を要求するため表示契約上は等価。2.3 の adapter 側で確認。
