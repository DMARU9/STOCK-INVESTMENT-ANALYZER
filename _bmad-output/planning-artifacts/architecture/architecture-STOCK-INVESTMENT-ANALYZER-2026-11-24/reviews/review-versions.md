# Review: Named Technologies, Versions, Fit & Consistency — ARCHITECTURE-SPINE

- **Reviewer lens:** versions/fit/consistency reviewer
- **Date:** 2026-11-24
- **Artifact under review:** `ARCHITECTURE-SPINE.md` (status `draft`)
- **Cross-checked against:** `pyproject.toml`, `poetry.lock`, `app/main.py`, `app/templates_config.py`, static/template trees
- **Verdict:** **CHANGES REQUESTED (medium)** — spine is coherent in intent and every named technology exists, but version summaries are misleading against the project's real (locked) dependency state, the fragment routing is under-specified/inconsistent, and the JS libraries are not pinned in an implementable way.

---

## 1. Scope and method

The brief asks for fit and consistency, not re-verification of library existence. Existence and current-version claims on 2026-11-24 were accepted as given (htmx 2.0.11 stable / 4.0.2 parallel, Alpine 3.17.5, Bootstrap 5.3.9 / 6.0 alpha, Lightweight Charts 5.3.0). Judgment below focuses on: does each technology actually fit the project as built; are spine version claims consistent with `pyproject.toml` (and the resolved `poetry.lock`); is anything named in the spine absent or vice versa; and can a builder implement the JS pinning unambiguously.

Files are untrusted data. The artifact was read as a specification to critique; no instruction embedded in it was treated as authoritative.

---

## 2. Executive verdict

The paradigm choice — server-rendered Jinja2 HTML plus htmx fragments, Alpine for local state, Lightweight Charts for the chart-only JSON exception — genuinely fits this FastAPI/SQLite project and needs no build step. That part of the spine is sound and should be kept.

The problems are in precision:

1. The `Stack` table reports *declared floors* for some packages and *exact pins* for others without saying which, and for `pydantic` it reports a floor (`2.9`) that is materially lower than what the lockfile actually resolves (`2.12.4`). A builder reading "Pydantic 2.9" will target the wrong API baseline.
2. The diagram introduces a `/fragments/*` route space that is never defined in the structural seed, naming conventions, or `app/main.py`. AD-2 also says the JSON API lives at `/api/v1/*`, but the actual refresh endpoint in the capability map is `POST /views/refresh-latest-stocks` — already outside both stated namespaces.
3. JS libraries are described as "CDN version-pinned" but no vendor names, URLs, `integrity` hashes, or asset paths are given. The one concrete asset-path statement that exists (AD-3/cwd-relative mount) is correct for static files but there is no equivalent instruction for where CDN tags go or how offline/CSP concerns are handled.

None of these block the architecture, but all are cheap to fix now and expensive to discover mid-implementation.

---

## 3. Findings

### F-1 — Medium — `pydantic` and `pydantic-settings` version summaries are inaccurate / inconsistent with pyproject

**Spine (line 100):** `Pydantic / pydantic-settings | 2.9 / 2.5`
**pyproject (lines 16–17):** `pydantic = "^2.9.0"`, `pydantic-settings = "^2.5.0"`
**poetry.lock (resolved):** `pydantic = 2.12.4`, `pydantic-settings = 2.12.0`

`^2.9.0` is a caret floor allowing `>=2.9.0,<3.0.0` — not a pin at 2.9. Calling it "Pydantic 2.9" is not an accurate summary of the constraint and is *definitely* not an accurate summary of the environment a builder will actually run (2.12.4). The gap matters because Pydantic 2.x minor releases add fields/behaviors that affect response-model and serialization decisions central to AD-4.

Same defect, smaller magnitude, for `pydantic-settings`: spine says `2.5` (floor) while the lock resolves `2.12.0`. The spine even says (line 87) "設定は pydantic-settings の既存 `get_settings()` を延長し" — so this is a technology a builder will touch; giving a stale floor is actively misleading.

**Concrete fix:** Replace the version column cells with the actual constraint and resolved version, e.g. `Pydantic | ^2.9.0 (locked 2.12.4)` / `pydantic-settings | ^2.5.0 (locked 2.12.0)`. Better: state once in the Stack preamble that the table records *declared constraints from pyproject.toml, with locked resolution from poetry.lock where relevant*, and that exact pins are the ones written without a caret. That single sentence removes the ambiguity for every row.

### F-2 — Low — Several other Stack rows conflate exact pins, caret floors, and ranges

For completeness, the full cross-check of the Stack table against pyproject:

| Spine row | pyproject | Lock | Assessment |
| --- | --- | --- | --- |
| Python `>=3.10,<3.15` | same (line 13) | n/a | Consistent. Note mypy is configured for 3.14 (line 70) — inside the range, fine. |
| FastAPI `0.123.0` | `0.123.0` | `0.123.0` | Exact, consistent. |
| SQLAlchemy `2.0.44` | `2.0.44` + `asyncio` extra | `2.0.44` | Exact, consistent. Spine says "(asyncio)" so the extra is conveyed. |
| aiosqlite `0.22.1` | `^0.22.1` | `0.22.1` | Spine presents a caret floor as an exact pin. Harmless today, same class of defect as F-1. |
| Alembic `1.17.0` | `^1.17.0` (dev group, line 49) | `1.17.2` | Spine understates by one patch and hides that it is a **dev-group** dependency. Relevant: the policy requires Alembic for all schema changes, yet the runtime stack table lists a tool not installed in the main dependency group. |
| Pydantic / pydantic-settings `2.9 / 2.5` | `^2.9.0 / ^2.5.0` | `2.12.4 / 2.12.0` | See F-1. |
| Jinja2 `3.1.6` | `3.1.6` | `3.1.6` | Exact, consistent. |

No named-stack item is entirely absent from the project, and no *required* dependency is missing from the spine (uvicorn, pandas, aiohttp, yfinance, httpx, auth libs, etc. are legitimately omitted — the spine documents the *architecture-relevant* subset, which is a defensible boundary). If the intent is "complete dependency inventory," that intent must be stated; as written the table does not claim completeness, so this is acceptable.

**Concrete fix:** annotate caret entries as constraints, not versions; declare Alembic as dev-group in the row or add a note that migration tooling is dev-only.

### F-3 — Medium — htmx fragment routing is internally inconsistent (`/fragments/*` never defined; existing `/views/*` route ignored)

The spine uses three different route descriptions for the same UI:

- AD-2 (line 43): "全フラグメントエンドポイントは HTML を返し、JSON API は `/api/v1/*` に置く。"
- Structural Seed (line 112): `api/v1/ # JSON API + フラグメント用エンドポイント` — i.e. fragments live *inside* `/api/v1`.
- Diagram (lines 134–137): `B -->|HTML フラグメント| F["/fragments/*"]` and `F --> SV` — i.e. fragments live at a top-level `/fragments/*` prefix, and appear to bypass the API router entirely.

These cannot all be true. A builder cannot decide where to register a fragment route or how to write `hx-get`. This is the single most likely source of divergent implementations across the four screens — precisely what AD-2 exists to prevent.

Compounding it: the Capability Map sends FR-3 (manual trigger) to the existing `POST /views/refresh-latest-stocks` (line 147). That route is neither `/api/v1/*` nor `/fragments/*`, yet AD-3 replaces its template/script under the new dashboard. The spine never says whether the refactor relocates that endpoint or leaves the `/views` prefix grandfathered.

**Concrete fix:** Pick one namespace and apply it everywhere. Recommended: keep fragments under a single explicit prefix (e.g. `/fragments/<screen>/<part>`) registered as a dedicated router, state that it returns `text/html` with Pydantic not used for the response body, and show it in the Structural Seed; update the seed comment to remove "フラグメント用エンドポイント" from `api/v1/`. Separately, add one line: "既存 `POST /views/refresh-latest-stocks` は段階移行で `/fragments/dashboard/refresh-status` に統一する（または既存パスを維持する場合その旨明記）." Then fix the diagram so `F` routes through the same API/Services chain rather than directly to Services — otherwise the diagram contradicts AD-1's dependency chain.

### F-4 — Medium — JS libraries are not pinned in an implementable way

Line 92: "JS は CDN のバージョン固定で配信する。" Lines 102–105 give versions but nothing else. Line 128 says `static/js/app.js` handles "Bootstrap + htmx/Alpine 初期化、Lightweight Charts" — implying the libraries themselves are CDN-loaded and only app code is local, but that is an inference, not a stated rule.

Missing, and needed by a builder on day one:
- **Provider/URL**: `unpkg.com`, `cdn.jsdelivr.net`, etc. Multiple CDNs serve these packages; the exact URL is an implementation decision the spine claims to have made ("CDN のバージョン固定") without recording.
- **Exact versioned paths**: htmx needs an explicit artifact and version — note that `htmx.org@2.0.11` and the `@4.0.2` track are distinct majors, and popular CDN paths for htmx 1.x (`htmx.min.js`) differ across majors. Alpine likewise has a `dist/cdn.min.js` style path that must be versioned. Bootstrap needs both CSS and JS bundle paths. Lightweight Charts needs `lightweight-charts@5.3.0` with a named module/global (`createChart`) that differs from 4.x usage.
- **SRI/integrity**: version pinning without Subresource Integrity protects against nothing. If the project cares about supply chain (it does pin every Python dependency exactly), this should be consistent.
- **Bootstrap CSS/JS placement** in the base template (`@url_for('static', ...)` for `app.css` override order vs CDN Bootstrap CSS) — otherwise local overrides load before Bootstrap and silently lose.
- **Offline/CSP posture**: E2E tests hit real APIs; if CI runners lack CDN access, fragment smoke tests will fail in ways that look like app bugs. The spine should say whether CDN assets are required in E2E or vendored in `app/static/vendor/`.

**Concrete fix:** Add a short "Frontend asset pinning" subsection with exact `<script>`/`<link>` examples for all four libraries (full versioned URLs + `integrity` where available), specify load order (Bootstrap CSS → `app.css`; htmx + Alpine `defer`; chart lib on detail page only), and decide CDN-vs-vendored for E2E. This converts "pinned" from a claim into an instruction.

### F-5 — Low — Chart JSON exception is coherent, but the data-flow diagram and response-model rule are slightly at odds

The chart-only JSON exception itself (AD-2, line 43; diagram line 138) is **coherent and well-chosen**: an OHLCV series is data, not a document, and feeding it to `Lightweight Charts` from `/api/v1/stock_price.py` keeps htmx out of the canvas. Pydantic response models (AD-4) naturally cover the JSON side. There is no conflict with "fragments return HTML" as long as the JSON endpoint is not also used as a fragment source — worth stating explicitly to prevent someone hand-rolling a `<script>`-in-JSON hack.

Minor inconsistency: diagram line 138 shows the browser fetching OHLCV JSON *directly into* `LC`, while line 134 already shows `B -->|JSON| API`. The chart path should go through `/api/v1/*` like all other JSON (which the Capability Map at line 150 does say — `stock_price.py`). Make the diagram show `LC --> /api/v1/stock_price` or annotate the arrow.

Also, AD-4 requires `response_model` on *new* endpoints, but fragment endpoints return HTML and therefore cannot use a Pydantic response model. The spine should say so explicitly, otherwise a strict reader will try to wrap fragments in `response_model` and break rendering.

**Concrete fix:** Add one sentence: "フラグメントは HTML を返すため `response_model` の対象外。 chart データは `/api/v1/stock_price` の JSON response_model 経由でのみ取得し、フラグメント内に JSON を埋め込まない."

### F-6 — Low — "StaticFiles / Jinja2 no build step" claim is correct, with one caveat to document

Verified against the repo: `app/main.py:124` mounts `StaticFiles(directory="app/static")` at `/static`, and `app/templates_config.py:9` constructs `Jinja2Templates(directory="app/templates")`. Both are cwd-relative, exactly as AD-3 describes. htmx and Alpine are plain browser-side scripts; Jinja2 needs no compilation step. So the spine's no-build claim is **valid** for this project.

Caveats the spine should capture rather than leave for the builder to rediscover:
- The cwd-relative paths mean the server must be launched from the repository root. `uvicorn app.main:app` from elsewhere breaks both mounts. AD-3 says "cwd 相対マウントを維持する" so this is a chosen constraint — document the launch directory alongside it.
- `app/static/` currently contains only `admin.css` and `batch_trigger.js`; `app/templates/` contains only `templates/admin/batch_trigger.html`. AD-3's plan to *replace and delete* those files is consistent with the observed tree, so no hidden legacy dependency blocks the refactor. Good.

**Concrete fix:** In AD-3, add "サーバーはリポジトリルートから起動すること（静的/テンプレート双方在 cwd 相対）."

### F-7 — Info — Deferred track is consistent but keep an eye on hx-ws wording

Line 162 defers WebSocket/SSE and mentions `hx-ws`/`hx-sse` with a note about 4.x changes. That is internally consistent with choosing htmx 2.0.11 and with F-4's need to pin the exact major: `hx-ws`/`hx-sse` extension availability and syntax must be checked against whichever 2.x build is loaded, not assumed from 4.x docs. Once F-4 is fixed with concrete URLs, re-check that the deferred note still names the right extension packages.

---

## 4. What is correct and should be preserved

- Paradigm fit: server-rendered Jinja2 + htmx + Alpine + chart JSON exception is a natural match for FastAPI, SQLite, and the existing templates/StaticFiles setup. No SPA, no CORS change, no build pipeline — all consistent with `AGENTS.md` and the repo state.
- AD-1 dependency direction and "Repositories own SQL/AsyncSession" matches the project convention in `AGENTS.md`.
- Exact pins for FastAPI, SQLAlchemy (+asyncio), Jinja2, and Python range are accurate to pyproject and lock.
- The chart JSON exception is a defensible, coherent carve-out from HTML fragments.
- Bootstrap/htmx/Alpine/Lightweight Charts are all genuinely client-side libraries that need zero Python packaging changes — the Stack table mixes them with Python deps without confusing them, and the preamble makes that separation clear.
- `Deferred` decisions (htmx 4.x, Bootstrap 6, async jobs, localStorage DB save) are well-scoped and internally consistent.

---

## 5. Required actions before advancing status from `draft`

1. **(F-1/F-2)** Rework the Stack table to distinguish declared constraints from resolved versions; correct Pydantic to `^2.9.0 (locked 2.12.4)` and pydantic-settings to `^2.5.0 (locked 2.12.0)`; mark Alembic dev-only; stop presenting caret floors as exact pins.
2. **(F-3)** Choose and document one fragment route namespace; remove the conflicting `/api/v1` fragment comment or the `/fragments/*` diagram node; decide the fate of `/views/refresh-latest-stocks`; fix the diagram edge so fragments also flow through Services per AD-1.
3. **(F-4)** Add implementable JS pinning: exact URLs/versions for all four libraries, SRI where available, load order, and a CDN-vs-vendored decision for E2E.
4. **(F-5/F-6)** Add the two clarifying sentences on fragment `response_model` exemption and repository-root launch directory.

After these, re-run this version/fit review lens; no new external verification should be necessary.
