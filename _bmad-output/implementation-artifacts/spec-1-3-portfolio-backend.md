---
title: 'Story 1.3 ポートフォリオ backend（評価額の単一オーナー）'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '3efefb792e776a8a22d94b9f300d71fafc79c37b'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `AccountPortfolios` ORM は存在するが、評価額を計算する backend（Repository / Service / Schema / API）が一切無い（`app/api/dependencies/repositories.py:119` にプレースホルダがあるだけ）。ダッシュボードの評価額と保有銘柄一覧が同じ金額を共有できず、レイヤー規約（`Services が SQL / AsyncSession を直接触らない`）も守れない状態である。

**Approach:** `account/portfolio_repository.py` → `services/portfolio/valuation_service.py` → `schemas/portfolio.py` → `api/v1/portfolio.py` の依存順で新規 backend を追加する。評価額計算の唯一のオーナーを `PortfolioValuationService.calculate()` とし、`Decimal(str(price)) * qty` を銘柄ごと `ROUND_HALF_UP` scale=0（円）に丸めてから合計する。価格未取得銘柄は HTTP 200 + 構造化警告で通知し評価額から除外する。既存 JWT を適用し、既存 JSON API 契約を壊さない。

## Boundaries & Constraints

**Always:** 新しい SQL / `select()` / `AsyncSession` の直接使用は Repository 層に閉じ込め、Service は Repository 経由でデータを受け取る。Repository は ORM インスタンスを返さず、`dict` / 軽量 DTO（`symbol`, `quantity`, `price: Decimal | None`）に変換して返す。commit は既存の `get_db()`（`app/utils/database.py:179-182`）が担い、Repository は `flush()` のみ。価格は既存 `LatestStocksRepository.get_latest_stock_by_symbol()`（`app/repositories/latest_stocks_repository.py:29`）を Repository から呼び出して取得する（新しい価格テーブルやスクレイピングは追加しない）。価格取得では `close` が `None` の場合を明示的に判定し、`Decimal(str(None))` を呼ばない。数量が 0 の行は保有なしとして評価額算出から除外し、除外対象には含めない。スキーマは AD-10 の `PortfolioValuation {total_valuation:int, excluded_symbols:list[str], excluded_count:int, computed_at:datetime}` を 4フィールドで厳密に定義する（`warning` はこのスキーマに含めない）。構造化警告は別スキーマ `PortfolioValuationResponse { valuation: PortfolioValuation, warning: ValuationWarning | None }` の `warning` フィールドに載せ、API の `response_model` はこちらを宣言する。API とフラグメントが同じ `PortfolioValuation` インスタンスを共有できるようにする。認証は `Depends(get_current_active_user)` を適用する。Service は request-scoped な DI（`get_portfolio_valuation_service`）で生成し、モジュールレベル singleton は作らない。

**Never:** ORM インスタンスをそのまま JSON レスポンスで返さない。float の掛け算で評価額を計算しない。既存 `/api/v1/*` ルート・response_model・エラー envelope を変更しない。DB スキーマ変更（Alembic マイグレーション追加）は行わない（`account_portfolios` は既存カラムを流用）。ダッシュボード画面／フラグメント模板へのデータ描画は Story 1.4 以降に委ね、この Story では JSON API と Service までにとどめる。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| 正常計算 | 保有銘柄の quantity と最新 close がある | 各銘柄 `Decimal(str(price))*Decimal(qty)` を ROUND_HALF_UP scale=0 で丸め、合計を `total_valuation`（int）で返す | N/A |
| 価格未取得 | 1銘柄の価格が `None` / レコード無し | HTTP 200、`excluded_symbols` に銘柄コード、`excluded_count` に件数、`valuation.total_valuation` は除外後の合計 | `warning`（code/message/affected）をレスポンスに含める |
| 数量0の行 | quantity=0 の行がある | 評価額・除外リストのどちらにも含めない（保有なしとして扱う） | N/A |
| 保有0件 | account_id に該当レコード無し | `total_valuation=0`, `excluded_symbols=[]`, `excluded_count=0`, `computed_at` あり | N/A（空状態として明示、エラーにしない） |
| 複数ポートフォリオ | 同じ account_id で `portfolio_name` が異なる行 | 全行を合算（v1 は単一ダッシュボード評価額として集計） | N/A |
| 未認証 | トークンなしで `GET /api/v1/portfolio` | 既存 JWT 依存により 401 JSON envelope | 既存認証ハンドラに委ねる |
| ORM/SQL の漏洩 | Service 層の実装をレビュー | `AsyncSession` / `select()` / ORM への直接参照が無い | レイヤー規約違反は contract test で検出 |

</frozen-after-approval>

## Open Questions

（なし）

## Code Map

- `app/models/account/account_portfolios.py:18-54` — `AccountPortfolios`。`account_id`, `symbol`, `quantity`, `avg_price`, `market_value`, `portfolio_name` 等。複合 unique なし。マイグレーション `67bd98bae213_...py:326-359` で作成済み。
- `app/repositories/core/base.py:27-195` — `BaseRepository`。`__init__(session, model)`, `select` ベースの CRUD、`flush()` のみ。新規 `PortfolioRepository` はこれを継承し `list_by_account(account_id)` を追加。
- `app/repositories/latest_stocks_repository.py:29-76` — `get_latest_stock_by_symbol(symbol)` が `latest_stocks_1d` から `Decimal` の close を返す。Service から直接ではなく Repository 経由で利用する（AD-1）。
- `app/services/` — 評価額サービスは未実装。`app/services/monitoring/dividend_yield_monitoring_service.py:289-299` に `Decimal.quantize` / `ROUND_HALF_UP` の既存パターンあり（参考）。
- `app/schemas/core/base.py:15-45` — `BaseSchema`（`from_attributes=True`, `extra="forbid"`）。`PortfolioValuation` はplain `BaseModel` で良く、`id/created_at/updated_at` は不要。
- `app/api/v1/__init__.py:17-28` — ルータ登録。新規 `portfolio.py` を `prefix="/portfolio"` で追加する。`/api/v1/accounts/me` は raw object を返す既存契約（envelope ではない）。
- `app/api/dependencies/auth.py:62-74` — `get_current_active_user`。API ルートで再利用。
- `app/api/dependencies/repositories.py:119` — `get_portfolio_repository` プレースホルダを実装、`get_latest_stocks_repository` プロバイダも追加。
- `tests/unit/models/account/test_account_portfolios.py:8` — ORM のデフォルト値テストのみ。新規 Service / API テストを追加。
- `tests/conftest.py:91-142` — `client` fixture（unit では `get_db` をモック、JWT override なし）。`get_current_user` の override は `tests/unit/api/fragments/test_error_contract.py` のパターンを参照。

## Tasks & Acceptance

**Execution:**
- [ ] `app/repositories/account/__init__.py`, `app/repositories/account/portfolio_repository.py` -- 新規作成 -- `BaseRepository[AccountPortfolios]` を継承し、`super().__init__(session=session, model=AccountPortfolios)` で初期化（他リポジトリと同一パターン）。`async def list_by_account(account_id: int) -> list[PortfolioPosition]` を `select(AccountPortfolios).where(...)` で実装し、ORM 行を `PortfolioPosition(symbol, quantity, price)` のような軽量 DTO / dict に変換して返す（ORM インスタンスを Service に渡さない）。価格は `LatestStocksRepository.get_latest_stock_by_symbol()` の結果から取得し、`close is None` のとき `price=None` とする。
- [ ] `app/repositories/account/__init__.py` / `app/api/dependencies/repositories.py` -- 編集 -- `get_portfolio_repository(db=Depends(get_db))` と `get_latest_stocks_repository(db=Depends(get_db))` を追加する。両 provider は同一 `db`（FastAPI の Depends キャッシュ）を共有し、Service は2つのセッションを持たない。プレースホルダコメントを更新。
- [ ] `app/services/portfolio/__init__.py`, `app/services/portfolio/valuation_service.py` -- 新規作成 -- `PortfolioValuationService.__init__(self, portfolio_repo, latest_repo)` と `calculate(account_id: int) -> PortfolioValuation` を実装。Repository から受け取った DTO の `price` / `quantity` のみを使い、`Decimal(str(price)) * Decimal(str(qty))` を `quantize(Decimal("1"), rounding=ROUND_HALF_UP)` してから合計。価格が `None` の銘柄は `excluded_symbols` に集めて除外、`quantity=0` の行は除外リストにも含めずスキップ。`computed_at` は `datetime.now(timezone.utc)`。ORM / `AsyncSession` / `select()` への直接 import / 参照をコードに含めない。
- [ ] `app/api/dependencies/services.py` -- 編集 -- `get_portfolio_valuation_service(portfolio_repo=Depends(get_portfolio_repository), latest_repo=Depends(get_latest_stocks_repository)) -> PortfolioValuationService` を追加（request-scoped）。モジュールレベル singleton は作らない。
- [ ] `app/schemas/portfolio.py` -- 新規作成 -- AD-10 の4フィールド厳守で `PortfolioValuation(BaseModel)`、`ValuationWarning(code: str, message: str, affected: list[str])`、`PortfolioValuationResponse(valuation: PortfolioValuation, warning: ValuationWarning | None = None)` を定義。
- [ ] `app/api/v1/portfolio.py` -- 新規作成 -- `router = APIRouter(prefix="/portfolio", tags=["portfolio"])`、`GET /` に `response_model=PortfolioValuationResponse` と `Depends(get_current_active_user)`、`Depends(get_portfolio_valuation_service)` を適用。`service.calculate(current_user.id)` を呼び、警告があれば `PortfolioValuationResponse(valuation=valuation, warning=...)` を組み立てるだけの thin な実装（再計算しない）。`current_user.id` と `is_active` をテストのフェイクが提供することを契約テストで担保する。
- [ ] `app/api/v1/__init__.py` -- 編集 -- `portfolio.router` を登録。既存ルータの順序・prefix は変更しない。
- [ ] `tests/unit/repositories/account/test_portfolio_repository.py` -- 新規作成 -- `list_by_account()` が account_id で絞り込み、`AsyncSession` のモックで `select()` が発行されること、commit が呼ばれないことを検証。
- [ ] `tests/unit/services/portfolio/test_valuation_service.py` -- 新規作成 -- 正常計算（ROUND_HALF_UP の境界、例 0.5 の切上げ）、価格未取得除外、保有0件、Service 層に DB 直接参照が無いこと（import Checks）を検証。
- [ ] `tests/unit/api/v1/test_portfolio.py` -- 新規作成 -- `client` fixture + `get_current_user` override（`is_active=True` のフェイク、`finally` で restore）で 200 + `PortfolioValuation` スキーマ、401、警告契約、ORM が返らないことを検証。

**Acceptance Criteria:**
- Given `AccountPortfolios` に保有銘柄が記録されている、when `GET /api/v1/portfolio` を認証済みで呼ぶと、then `PortfolioValuationResponse {valuation: {total_valuation:int, excluded_symbols:list[str], excluded_count:int, computed_at:datetime}, warning: ... | null}` が返る（AD-10 の4フィールドは `valuation` 内で厳守）。
- Given 価格 100.5 円を quantity=1 で保有する、when `calculate()` を呼ぶと、then `ROUND_HALF_UP` により `total_valuation` は 101 になる（float 誤差で 100 にならない）。
- Given 1銘柄の価格が未取得、when API を呼ぶと、then HTTP 200 で `warning.code/message/affected` が含まれ、`valuation.excluded_symbols` にその銘柄があり、評価額は残りの銘柄のみで計算される。
- Given 価格が NULL のビュー行、when Repository が価格を読み取ると、then `Decimal(str(None))` は呼ばれず `price=None` として Service に渡る（InvalidOperation にならない）。
- Given quantity=0 の行、when `calculate()` を呼ぶと、then その行は合計にも `excluded_symbols` にも含まれない。
- Given ORM インスタンス、when API レスポンスを検証すると、then JSON に ORM 内部フィールド（例 `_sa_instance_state`）が漏れず、`response_model` に定義されたキーのみが返る。
- Given Service 層のソースコード、when import と属性参照を inspection すると、then `AsyncSession` / `sqlalchemy.select` / ORM モデルへの直接参照が無く、Repository 経由で DTO のみを受け取っている。
- Given `get_current_user` の override（フェイクは `id=1`, `is_active=True`）、when portfolio API を呼ぶと、then `current_user.id` が Service に渡り 200 を返す。override が無い場合は 401。

## Implementation Notes

- 価格取得は既存の `latest_stocks_1d` ビュー（`LatestStocksRepository`）を流用する。新規価格テーブルや EDINET/Yahoo への追加アクセスは行わない（Story 1.1 で既存 GET 契約を維持した判断と整合）。
- AD-10 の `PortfolioValuation` は4フィールド厳守とし、構造化警告は `PortfolioValuationResponse.warning` に分離する。これにより AD-10 のスキーマ契約を壊さずに部分失敗を HTTP 200 で通知できる。Story 1.4 のフラグメントも `valuation` をそのまま共有する。
- `get_portfolio_repository` と `get_latest_stocks_repository` はどちらも `Depends(get_db)` を使うため FastAPI の依存キャッシュにより同一セッションが渡る。2つの `AsyncSession` を作らないため、Service にセッションを直接渡す必要は無い。
- 価格ビュー `latest_stocks_1d` はマテリアライズドビューではなく通常ビュー（`8c6b6b094d99_add_latest_stocks_1d_view.py`）。最新値が無い行の `close` は `None` になり得るため、Repository 側で明示的に判定する。
- `PortfolioValuationService.calculate()` は `account_id` を引数に取り、API は `current_user.id` を渡すだけにする。これにより Story 1.4 のフラグメント／ダッシュボードも同じ結果を共有できる。
- 既存 `account_portfolios` テーブルには `(account_id, symbol)` の unique 制約が無いため、同じ銘柄が複数行ある場合は単純に全行を加算する（v1 の集計ルールとして明記）。

## Verification

**Commands:**
- `poetry run pytest -o addopts='' tests/unit/repositories/account/ tests/unit/services/portfolio/ tests/unit/api/v1/test_portfolio.py` -- expected: すべて pass。
- `poetry run pytest -o addopts='' -q -n auto tests/unit/` -- expected: 既存 unit が壊れない（Story 1.2 の 938件 + 追加分）。
- `poetry run flake8 app/repositories/account/ app/services/portfolio/ app/schemas/portfolio.py app/api/v1/portfolio.py` -- expected: エラーなし。

**Manual checks:**
- TestClient で認証済み `GET /api/v1/portfolio` が 200 + 整数の評価額を返し、未認証が 401 になることを確認する。

## Review Triage Log

| Finding | Verdict | Evidence / route |
|---|---|---|
| Real `LatestStocksRepository` calls `Decimal(str(row.close))` before the new `None` guard, so a NULL-close row raises `InvalidOperation` (→ 500) instead of a structured warning (blind ×2, edge, verification) | high | `app/repositories/latest_stocks_repository.py:73` was unguarded; the guard in `PortfolioRepository._resolve_price()` runs only *after* the reader returns. Verification agent reproduced 500 with a NULL-close row through the real DI chain. → patch: guard the real reader (`close=None` → `None`), add a regression test in `tests/unit/repositories/test_latest_stocks_repository.py`, and keep the DTO-level test. |
| `get_latest_stocks_repository` duplicated between `repositories.py` and `services.py`; service provider bound the wrong duplicate, making overrides unreliable (blind, verification) | high | Two identically-named providers existed; `services.py` imported only `get_portfolio_repository`. → patch: single canonical provider in `repositories.py`; `services.py` re-exports by import. |
| `PortfolioValuationService` accepts an unused `latest_repo` while `PortfolioRepository` silently constructs a second `LatestStocksRepository` (blind, verification) | high | Constructor stored but never used `latest_repo`; two price repositories per request. → patch: remove the constructor param and DI arg; canonical `get_latest_stocks_repository` is injected once into `get_portfolio_repository`. |
| Documented `GET /api/v1/portfolio` returned 307; only `/api/v1/portfolio/` registered (blind, verification) | medium | `api/v1/portfolio.py` only declared `@router.get("/")`; all specs/docs and the future fragment caller use the no-slash path. → patch: register both `""` (schema-hidden) and `"/"` (canonical in OpenAPI); parametrize the API test over both paths. |
| `quantity=0` row still triggered a price SELECT before Service skipped it (edge) | medium | `PortfolioRepository.list_by_account()` resolved price for every row; a zero-holding row could still 500 on bad data. → patch: skip price lookup for `quantity == 0` in Repository; Service still skips `<= 0`. |
| Negative `quantity` subtracted from the valuation (edge, blind) | medium | Service checked only `== 0`. → patch: skip `quantity <= 0`; add a regression test. |
| API tests replaced the Service in every case, so real DI wiring was never exercised (blind) | medium | `StubService` injected via dependency_overrides in all API tests. → patch: add `test_real_service_wiring_through_api`, overriding only the repository at the boundary. |
| ORM leakage verified with `SimpleNamespace`, not a real ORM instance (blind) | medium | Test never saw `_sa_instance_state`. → patch: construct a real `AccountPortfolios`, add valuation fields dynamically, assert the exact response key set and no `_sa_instance_state`. |
| N+1 price lookups (one SELECT per symbol) vs the 3-second dashboard target (blind) | low | `list_by_account()` calls `get_latest_stock_by_symbol` per row. Batching needs a new Repository query contract and a benchmark; no present defect. → defer. |
| Duplicate `(account_id, symbol)` rows can repeat a symbol in `excluded_symbols` / `warning.affected` (blind) | low | Spec says duplicates are summed. A dedup rule changes the documented v1 aggregation; no test requires uniqueness today. → defer. |
| No injectable clock for `computed_at`; fragment and JSON sharing can't be proven time-identical (blind) | low | Service hardcodes `datetime.now(timezone.utc)`. AD-10 only requires the field; Story 1.4 will decide how a fragment and a JSON call share one call result. → defer. |
| Malformed price string could raise on `Decimal(str(...))` and turn a partial-data case into 500 (blind) | low | Would need a data-integrity boundary rule not in spec; view close is `NOT NULL` in schema and produced by numeric ingestion. → defer. |
| Spec status `in-review` vs sprint `in-progress`; vocabulary defines `review`; `last_updated` stale (blind) | low | Workflow bookkeeping only. → patch: align spec to `done`, sprint Story 1.3 to `done`, refresh timestamp on completion. |
| Stated verification commands fail on a clean env with `SettingsValidationError` (blind) | low | `tests/conftest.py` imports `app.main` before any test env fixture; the full run needs `APP_NAME/APP_VERSION/ENV/DATABASE_URL/CORS_ORIGINS`. → defer: existing test-env setup is a pre-existing repo-wide condition documented in `AGENTS.md` and prior stories; no per-story fixture introduced. |

**Review state:** Blind Hunter ×2 (1 implementation + 1 spec), Edge Case Hunter, Verification Gap — all findings triaged; patches verified with `957 passed` unit tests and clean flake8/black on changed files.
