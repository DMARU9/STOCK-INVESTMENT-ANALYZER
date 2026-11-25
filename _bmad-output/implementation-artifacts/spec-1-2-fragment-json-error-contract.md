---
title: 'Story 1.2 フラグメント／JSON の二経路と共通エラー contract'
type: 'feature'
created: '2026-11-25'
status: 'done'
baseline_commit: '254719a7d1e9cc89b1e78a8126b3f64ccc8186a2'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-1-context.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** HTML フラグメントと JSON が同じ例外ハンドラを共有しており、フラグメント要求に JSON envelope が返ると htmx の `hx-target` が壊れる。既存エラーハンドラは全レスポンスが `JSONResponse` で、認証エラーも JSON のままである。

**Approach:** HTML は `/fragments/<screen>/<part>`、`JSON` は `/api/v1/*` の二経路を定義する。例外ハンドラは要求パスで分岐し、`/api/v1/*` は常に既存 JSON envelope、`/fragments/*` は `partials/error.html`（`role="alert"`、code・message・request_id・アイコン・再試行）を返す。`HX-Request: true` は `/fragments/*` 経路内でのみ補助信号として扱い、JSON 経路や通常のページルートの分岐には使わない。フラグメントには既存 JWT 認証依存を適用する。

## Boundaries & Constraints

**Always:** 既存 `create_error_response()` の JSON envelope 形（`error.code/message/details` + `meta.timestamp/request_id`）は `/api/v1/*` で変えない。request_id は `generate_request_id()` の `req-YYYYmmddHHMMSSffffff` 形式を維持する。既存 JWT（`get_current_user`／`get_current_active_user`、`HTTPBearer`）を再利用し、新規認証方式を作らない。`partials/error.html` は EXPERIENCE.md の規定に従い `role="alert"`、`code`・`message`・`request_id`・アイコン・「再試行」ボタン1つを持つ。フラグメントの成功レスポンスは `text/html` で、`response_model` を付けない。分岐の優先順位は `/api/v1/*`（常に JSON）→ `/fragments/*`（HTML）→ それ以外（従来どおり JSON）。

**Never:** 既存 `/api/v1/*` JSON エラーの status code・code 値・envelope 構造を変更しない。`HX-Request` ヘッダだけを理由に `/api/v1/*` や通常のページルートのレスポンスを HTML 化しない。既存 unit test（`tests/unit/exceptions/test_handlers.py` 等）を壊さない。ページルート（Story 1.1 の `/`、`/stocks` 等）に JWT を追加しない。DB スキーマ変更、新規ハンドラの別登録は行わない。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| JSON エラー | `/api/v1/*` で `AppException`／`HTTPException`／ validation／一般例外 | 従来どおりの JSON envelope + 同じ status/code | 既存ハンドラと同一 |
| フラグメント例外 | `/fragments/*` へ `HX-Request: true` 付きでアクセスし、ServiceError／HTTPException が発生 | `text/html` の `partials/error.html`、code/message/request_id 含有、元の status | HTML 分岐 |
| JSON への htmx アクセス | `/api/v1/*` へ `HX-Request: true` 付きでアクセスし例外が発生 | 従来どおりの JSON envelope（HTML 化しない） | `/api/v1/*` を優先 |
| 通常ページのエラー | `/`、`/stocks` 等のページルートで例外が発生 | 従来どおりの JSON envelope（HTML 化しない） | `/fragments/*` 以外は JSON |
| 部分失敗 | ダッシュボードの指数ウィジェット用フラグメントが失敗 | 失敗フラグメントのみエラー表示、他ウィジェットは通常用のフラグメントから構成できる契約 | 画面全体エラーに昇格させない |
| JWT 未認証 | フラグメントへトークンなしでアクセス | 401 を返し、HTML エラーフラグメント（code/message/request_id）を返す | `get_current_user` が HTTPException を投げる |
| request_id | どの分岐でもエラーが発生 | 同じリクエストで生成した `request_id` が JSON envelope／HTML フラグメント両方に載る | `request.state` で共有 |

</frozen-after-approval>

## Open Questions

（なし）

## Code Map

- `app/exceptions/handlers.py:21-293` — 4ハンドラ。`create_error_response()` が envelope、`generate_request_id()` が id を生成。全ハンドラが `JSONResponse` を返す。パス分岐と HTML 描画を追加する。
- `app/exceptions/base.py:12-103` — `AppException`（`.message`, `.error_code`, `.status_code`, `.details`, `.original_error`）。変更不要。
- `app/main.py:127-139` — ハンドラ登録済み。変更不要。
- `app/api/dependencies/auth.py:20-59` — `security = HTTPBearer()`, `get_current_user`。フラグメント依存で再利用。
- `app/api/__init__.py:7-10`, `app/api/v1/__init__.py:17-28` — `api_router` を `/api/v1` に集約。変更不要。
- `app/api/fragments/` — 新規パッケージ（`__init__.py` + `router.py` 等）。`/fragments` prefix で `app/main.py` に登録。`templating` は `app/templates_config.py` の `templates` を再利用。
- `app/templates/partials/error.html` — 新規。`app/static/css/app.css` の `--down-surface`, `--down`, `--rounded-md` 等既存トークンを利用。
- `tests/unit/exceptions/test_handlers.py:17-24` — `create_mock_request()` は `SimpleNamespace` で `headers` / `state` を持たない。ハンドラ側で `getattr(request, "headers", {})` / `getattr(request, "state", None)` と防御し、テストの mock にも `.headers` と `.state`（`SimpleNamespace()`）を追加する。
- `tests/conftest.py:91-142` — `client` fixture は `get_db` のみ override。フラグメントの JWT はテスト側で `app.dependency_overrides[get_current_user]` を設定する。`get_current_active_user` は `Depends(get_current_user)` 経由で同じ関数オブジェクトを解決するため override が効くが、戻り値は `is_active=True` のオブジェクトにする。401 ケースでは override を setup しない。`finally` で `dependency_overrides.pop(get_current_user, None)` を必ず実行する。

## Tasks & Acceptance

**Execution:**
- [ ] `app/templates/partials/error.html` -- 新規作成 -- `role="alert"`、アイコン、code・message・request_id、再試行ボタン（ Bootstrap `btn btn-secondary`）を持つフラグメント。`tabindex="-1"` を付与し htmx 差し替え後の focus 権限者にできるようにする。
- [ ] `app/exceptions/handlers.py` -- 編集 -- `create_error_response()` と既存 JSON envelope は維持したまま、全4ハンドラで要求パスが `/fragments/` の場合のみ `HTMLResponse` を返す分岐を追加（`/api/v1/*` と通常ページは常に JSON）。`HX-Request` は `/fragments/` 経路内でのみ補助 signal として参照する。request_id を `request.state.sia_request_id` に保存し、型不一致の早期 return を含め同一リクエスト内で共有する。mock request は `getattr(request, "headers", {})` / `getattr(request, "state", None)` で安全に参照する。HTML 側の描画値も `create_error_response()` から取得して code/message/request_id を渡す。HTTPException 由来の `exc.headers`（例 401 の `WWW-Authenticate`）は HTML レスポンスにも引き継ぐ。
- [ ] `app/api/fragments/__init__.py`, `app/api/fragments/router.py` -- 新規作成 -- `APIRouter(prefix="/fragments", tags=["fragments"])` で、ウィジェット用フラグメントの最初の実例として `GET /fragments/dashboard/placeholder` を定義。`Depends(get_current_active_user)` を適用し、`text/html` を返す。当面はダミー HTML を返すが、`force_error` クエリ（`str | None`）で例外を強制できるようにする。`force_error="app"` は `AppException(message="Flag fragment failure", error_code="FRAGMENT_TEST_ERROR", status_code=500)`、`force_error="http"` は `HTTPException(status_code=404, detail="Fragment not found")` を投げる。
- [ ] `app/main.py` -- 編集 -- `app.api.fragments.router` を `/api` 配下ではなくトップレベル（`app.include_router(fragments_router)`）に登録。既存ルータ・ハンドラは維持。
- [ ] `app/static/css/app.css` -- 編集 -- `partials/error.html` 用の `.error-banner`（`--down-surface`, `--down`）と再試行ボタンのスタイルを追加（既存トークンを再利用）。
- [ ] `tests/unit/api/fragments/test_error_contract.py` -- 新規作成 -- `HX-Request: true` 付きで HTTPException / AppException を投げるルートをテスト用アプリ（またはルータのテスト用エンドポイント）で再現し、`text/html`、4xx/5xx、code/message/request_id、`role='alert'` を検証。JWT は `app.dependency_overrides[get_current_user]` でモック（適用範囲はフラグメントのみ）。
- [ ] `tests/unit/exceptions/test_handlers.py` -- 編集 -- `create_mock_request()` に `.headers`（辞書）と `.state`（`SimpleNamespace()`）を追加。新規の HTML 分岐を直接ハンドラで検証（`/fragments/dashboard/placeholder` パス、`HX-Request: true`）。`/api/v1/*` パスでは `HX-Request: true` でも JSON が返ることを検証。既存 JSON 分岐のアサーションは変更しない。
- [ ] `tests/unit/api/fragments/test_error_contract.py` -- 新規作成 -- `app.dependency_overrides[get_current_user]` を `is_active=True` のフェイクで設定する fixture を使い、401（override なし）、200、`force_error=app`（500 HTML）、`force_error=http`（404 HTML）、 request_id 共有、JSON 経路での HTML 化禁止を検証。`finally` で override を restore する。

**Acceptance Criteria:**
- Given JWT でログイン済みの利用者がいる、when `GET /fragments/dashboard/placeholder` を呼ぶと、then 200 の `text/html`（Content-Type: text/html）が返り、JSON envelope（`error` / `meta` キー）が含まれない。
- Given フラグメントへ未認証でアクセスする、when `GET /fragments/dashboard/placeholder` を呼ぶと、then 401 の HTML エラーフラグメントが返り、code と message と request_id が含まれる。
- Given フラグメント内で `ServiceError` が発生する、when `HX-Request: true` でアクセスすると、then 元の status（例 500）で `partials/error.html` が返り、`role="alert"`、「再試行」ボタン、request_id が含まれる。
- Given `/api/v1/*` で同じ例外が発生する、when リクエストすると、then 既存の JSON envelope と status/code が返り、JSON contract が変わらない。
- Given フラグメント用エラー契約テストがある、when `poetry run pytest -o addopts="" tests/unit/api/fragments/ tests/unit/exceptions/` を実行すると、then すべて pass し、軽量 unit 並列実行（`-n auto`）に含まれる。

## Implementation Notes

- フラグメントは Story 1.4 以降で実ウィジェットに差し替える前提のプレースホルダのみを用意する。Story 1.2 の目的は二経路とエラー契約の確立である。
- 既存ハンドラテストの `create_mock_request()` は `SimpleNamespace` で `state` を持たないため、`getattr(request, "state", None)` で防御する。
- `partials/error.html` の再試行ボタンは `hx-get` 属性をテンプレート引数で差し込めるようにする（呼び出し元が retry URL を渡せる）。
- SRI/CDN の設定、デザイントークン、Bootstrap は Story 1.1 の既存実装を再利用する。

## Verification

**Commands:**
- `poetry run pytest -o addopts="" tests/unit/api/fragments/ tests/unit/exceptions/` -- expected: すべて pass、HTML 分岐と JSON 分岐の両方が検証される。
- `poetry run pytest -o addopts="" -q tests/unit/` -- expected: 既存 unit が壊れない（1.1 の 923件 + Story 1.2 の追加分）。
- `poetry run flake8 app/exceptions/handlers.py app/api/fragments/ tests/unit/api/fragments/ tests/unit/exceptions/test_handlers.py` -- expected: エラーなし。

**Manual checks:**
- `curl -H 'HX-Request: true' http://localhost:8000/fragments/dashboard/placeholder` で HTML が返り、 bearer token なしで 401 HTML が返ることを確認する。

## Review Triage Log

| Finding | Verdict | Evidence / route |
|---|---|---|
| Starlette HTTPException (404/405) がフラグメント経路で JSON のままになる（blind, edge, verification ×2） | high | Live probe: `GET /fragments/dashboard/no-such-part` → 404 `{"detail":"Not Found"}`, `POST .../placeholder` → 405 JSON。FastAPI ハンドラが `fastapi.HTTPException` のみ登録で Starlette 版は未処理。→ patch |
| `exc.headers` の Content-Type / Content-Length が HTML レスポンスに引き継がれ、HTML が JSON として配信される（edge） | medium | `exc.headers` は一般的に持たないが、指定があれば HTMLResponse の表面上書きになる可能性。→ patch |
| 認証が router-wide + endpoint の二重適用で JWT decode / DB lookup が2回走る（blind） | medium | `router.py:20` の `dependencies=[Depends(get_current_active_user)]` と `:28` の `_current_user` が重複。404/405 patch と併せて整理 → patch |
| フラグメント validation HTML 分岐が未検証（verification） | medium | `test_handlers.py` に `/fragments/*` パスでの `validation_exception_handler` 呼び出しが無い。→ patch |
| `force_error` が本番ルートに常設（blind） | medium | 任意の認証利用者が 500 を生成可能。pytest 用のフラグを ENV=test 時に限定するのは acceptable → patch（設定ガードは後続判断に委ねるため現状は defer 候補）→ patch (gate) |
| htmx 2.x が既定で 4xx/5xx を swap しない／認証ヘッダ注入が無い／focus 復元が無い（blind, verification） | medium | いずれも Story 1.2 のサーバ側エラー契約の範囲外。クライアント配線は Story 1.4 以降のフラグメント利用時に実装 → defer |
| retry_url が query を落とす／root_path で `/fragments/*` 判定が壊れる（blind, edge） | medium | 現状 router に query 依存がなく、root_path は本プロジェクトのデプロイ前提に無い。実害なし → defer |
| spec/sprint-status の status 不整合と checkbox 未更新（blind） | low | レビュー完了時に解消する進行状態 → patch（完了時に更新） |
| `create_mock_request` に `.headers`/`.state` が無い問題 | — | 実装で defenses とテスト拡張済み（67 passed）→ false |
| request_id が real Request 経由で未検証（verification） | low | live probe で 401 に id を確認済み。handler 直接検証で十分 → defer |

Root cause: bad_spec（Starlette HTTPException の扱い、exc.headers、二重依存を spec が明示しなかった）+ implementation gap。spec を amend し、AI 起因の patch は直接適用した。
