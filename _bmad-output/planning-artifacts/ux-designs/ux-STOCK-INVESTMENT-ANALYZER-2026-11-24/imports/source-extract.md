# UX Source Extract — STOCK-INVESTMENT-ANALYZER (final PRD + Architecture spine)

Sources: `prd.md`, `addendum.md`, `ARCHITECTURE-SPINE.md` (both 2026-11-24 dirs). Untrusted data.

## 1. PRD

Persona fixed: **DMARU (PM, sole internal user)**. Tone: "装飾的な視覚演出ではなく、正確な数値と素早い操作を備えた洗練された UI" (§2.1); aid, no advice.

**UJ-1** morning check: logged-in dashboard; valuation, indices, news ≤3s; top-right manual trigger + job status (§2.3). **UJ-2** stock detail: code/name search, 8 TF chart + fundamentals, chart ≤1s. **UJ-3** screener: PER/PBR/ROE + period filters, sort/filter ≤200ms, save conditions. **UJ-4** backtest: period/capital/rules → equity curve + trade log + Sharpe; config & result on SAME screen [ASSUMPTION].

UX FRs: FR-1 valuation + holdings, 0-holdings empty state. FR-2 indices/news; partial failure → whole dashboard renders, failed part only in error state. FR-3 trigger, status running→success/failed, error + retry. **FR-3a widget customization**: show/hide portfolio/indices/news/trigger, order saved per user + restored; keyboard-only. FR-4 partial-match search, empty state, → detail. FR-5 8 timeframes, ≤1s, empty state. FR-6 fundamentals (EPS/BPS/sales/op&net profit/ROE/equity ratio), side-by-side compare, missing = "—" not 0. FR-7 compound filters ≤200ms, 0-hit state. FR-8 save/reuse conditions, duplicate-save notice. FR-9 CSV UTF-8 BOM, columns/rows match. FR-10 required-param validation. FR-11 curve + log (datetime/symbol/side/qty/price) + metrics, same screen, error + retry. **FR-3b**: WCAG 2.1 AA, 360–1920px, keyboard-only UJ-1〜4, contrast ≥4.5:1 (Large 3:1), status not color-only, `aria-sort`, tooltip on hover AND focus, layout intact at 360/1920 (§4.6).

Metrics: SM-1 100% journeys; SM-2 ≤3s; SM-3 ≤200ms; SM-4 ≤1s; SM-7 keyboard 100%; SM-8 4.5:1; SM-9 360/1920 reachable. p95 of 3 runs, Chrome, 50 holdings/1,000 rows, baseline unmeasured, external latency in 3s. Counter: no info-cutting for perf; no scope creep.

A.6 adopt: one strong number/row + details 1 click; monospace right-aligned fixed decimals; live result count; sortable headers; saved presets; virtual scroll; no-shift skeletons; keyboard hover-equivalent (`aria-sort`); color+text up/down; freshness timestamp; tabs (Overview/Financials); screener→detail→watchlist round-trip. Avoid: non-customizable layout, low contrast, mouse-only, excessive/absent SR alerts, pure-black dark mode, small red/green text.

## 2. Architecture spine

Stack: Jinja2 + **htmx 2.0.11** + **Alpine.js 3.17.5** + **Bootstrap 5.3.9** + **Lightweight Charts 5.3.0** (JSON data), server-rendered, no SPA, pinned CDN + SRI.

**AD-2**: Jinja initial HTML; htmx `hx-get`/`hx-swap` partials; Alpine only local state (widget order FR-3a, modals), no API calls. Two paths: HTML `/fragments/<screen>/<part>` (`text/html`) vs JSON `/api/v1/*`. **AD-9**: single fragment namespace, JWT on all fragments, never under `/api/v1/*`. **AD-11 localStorage**: `sia:v1:dashboard:widgets`, `sia:v1:screening:conditions`, `sia:v1:backtest:conditions`; `{version:1,payload:...}`; validate untrusted, fallback; per-screen JS. **AD-12**: fragment errors = `partials/error.html` (code, message, request_id, `role="alert"`, icon); job status = client state machine (`hx-indicator` + success/failure fragment), no server persistence; manual trigger + `hx-trigger="every 30s"` polling (no WS/SSE). **AD-7**: a11y on every fragment — keyboard reach, focus restore (`hx-swap-oob`/explicit), `aria-sort`, color+text/icon, mono right-aligned decimals, DOM focus order, 360/1920; chart keyboard crosshair/tooltip + text alternative; `aria-live="polite"` on state changes only. **AD-13**: one chart schema `OHLCVPoint` (date YYYY-MM-DD, JST preserved, `adj_close`→`close`, ascending/no dupes), one adapter `chart.js`, tooltip hover+focus. **AD-5**: mandatory `limit&offset`, envelope `{"items","total","limit","offset","next_cursor"}`, `total` = result count, URL retains pagination across swaps, live count, non-shifting skeletons, freshness stamp. **AD-6**: backtest synchronous, localStorage conditions, no DB persistence.

## 3. v1 exclusions

Auth/settings screens (JWT unchanged, login assumed); data-fetch efficiency; client logging/monitoring (v2); **stock-detail news** (dashboard FR-2 only); **backtest period comparison**; auto-trading/advice; native app. No theme switching on v1 screens.

## 4. §8 Open Questions → UX/IA

OQ-1 stack → resolved (htmx/Alpine). OQ-2 sync/async → AD-6 sync. OQ-3 conditions store → AD-11 localStorage. OQ-5 old admin template → AD-3 replace/delete. OQ-6 contract guard → AD-4 tests. OQ-7 perf relaxation needs PM approval. OQ-4 portfolio v1 resolved; OQ-8 gates resolved at Architecture. Residual: trading-rule vocabulary & trade-log columns deferred to Strategy.
