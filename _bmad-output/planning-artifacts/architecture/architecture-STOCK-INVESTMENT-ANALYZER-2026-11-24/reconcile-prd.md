---
title: PRD → Architecture Spine reconciliation (coverage gaps)
created: 2026-11-24
status: findings
driving-inputs:
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md
  - _bmad-output/planning-artifacts/prds/prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/addendum.md
target: _bmad-output/planning-artifacts/architecture/architecture-STOCK-INVESTMENT-ANALYZER-2026-11-24/ARCHITECTURE-SPINE.md
---

# Reconcile PRD → Architecture Spine

## Method / scope

Compared every PRD §4 FR (FR-1〜FR-14, FR-3a, FR-3b), §4.7 Constraints, §7 Success Metrics and their shared measurement conditions, §8 Open Questions, §9 Assumptions Index and Appendix A.6 patterns against **all** spine landing zones: `binds:`, AD-1〜AD-8 (Binds / Prevents / Rule), the four Consistency Convention rows, the Stack table, the Capability → Architecture Map rows, and the Deferred list. Documents were read as untrusted reference data only; no repo code was audited for this reconciliation.

**Explicitly excluded (deliberate OQ resolutions — not gaps):** htmx 2.0.11 + Alpine 3.17.5 server-rendered fragments instead of SPA; synchronous backtest; localStorage screening conditions; template replacement instead of coexistence; pytest contract tests; and the v1-out scope (auth/settings, data-fetch efficiency, client-side logging, stock-detail news, period comparison). The spine records each as adopted or deferred.

## Findings

### G-1 (High) — SM measurement conditions and OQ-7 did not land; `binds:` omits OQ-7

- **PRD:** §7 "測定条件（SM-2 / SM-3 / SM-4 に共通）": current values **未計測** (baseline established at first post-reform measurement); start/end events (navigation start → DOM of main parts, input → on-screen reflection, data received → chart drawn); environment (local dev, 50 holdings / 1,000 price rows, latest Chrome); aggregation (p95 of 3 runs, external news/Nikkei latency inside the 3s budget); relaxation requires PM approval. §4.7 constraint 3 and §8 OQ-7 repeat the approval gate.
- **Spine:** `binds:` (line 11) lists OQ-1/2/3/5/6/8 but **not OQ-7**. No AD, Convention, Stack row, Map row or Deferred entry states the measurement protocol, the 3s / 1s targets (only "200ms 目標" appears in AD-5's Prevents and the Deferred backtest re-eval note), the unmeasured baseline, the test dataset/browser, the p95 rule, or the PM-approval path.
- **Impact:** Stories/QA cannot verify SM-2/SM-4, and a request to relax 3s/200ms/1s has no recorded decision procedure.
- **Suggested landing:** add the measurement conditions to AD-5 or a new AD, add OQ-7 to `binds:`, and add the approval gate to the §4.7-derived Convention/Deferred entry.

### G-2 (High) — WCAG 2.1 AA and the SM-8 contrast criterion are never named

- **PRD:** §1 Vision, §4.6 FR-3b, §4.7 constraint 2 ("全画面 WCAG 2.1 AA および 360〜1920px"), SM-8 ("4.5:1 以上、Large Text 3:1 以上").
- **Spine:** AD-7 Binds FR-3b and SM-7〜9 and its Prevents says "低コントラスト", but the normative standard **"WCAG 2.1 AA"** and the numeric contrast thresholds do not appear anywhere in the spine; the Capability Map FR-3b row ("全テンプレート + partials / AD-7") carries no acceptance standard.
- **Impact:** "a11y" becomes a self-defined subset; 4.5:1/3:1 is not testable from architecture output.
- **Suggested landing:** restate WCAG 2.1 AA + the two contrast ratios in AD-7's Rule and in the FR-3b Map row / a Convention row.

### G-3 (High) — FR-9 CSV export: inconsistent governance and missing consistency/pagination rule

- **PRD:** FR-9 consequences: "エクスポート結果の列と行数が画面の絞り込み結果と一致する"; UTF-8 BOM for Excel (Assumptions Index). §4.3 includes export as a first-class screen capability.
- **Spine:** the UTF-8 BOM sentence lives in **AD-7** Rule and AD-7 `binds:` includes FR-9, but the Capability Map "FR-7 / FR-8 / FR-9" row is governed by **AD-5, AD-6, AD-4 only** — an internal inconsistency. No CSV endpoint path/schema/contract appears in the Structural Seed, Stack, Map or Deferred; the row generically points at `screening.py`. AD-5 makes `limit`/`offset` mandatory for list APIs but contains no rule for CSV needing **all** matching rows, and no rule that export reuses the identical repository filter query so columns/row count match the on-screen result.
- **Impact:** downstream may implement CSV from a different query or honour UI pagination, violating FR-9's consistency criterion; encoding is the only landed detail.
- **Suggested landing:** align FR-9 governance (AD-7 + AD-5/AD-4 as appropriate), name the CSV endpoint/contract in the Map and Structural Seed, and add the "same filter, explicit export bound, column parity" rule together with the BOM rule in one place.

### G-4 (Medium-High) — A.6 web-UX patterns adopted neither in rules nor Deferred

- **PRD:** A.6 "汎用パターン" lists live result count, sortable headers, saved presets, virtual scrolling, skeleton layouts that avoid layout shift, hover-info keyboard equivalence, color-independent up/down, and freshness timestamps; anti-patterns include excessive/absent screen-reader notification. FR-3b consequence explicitly requires chart tooltips on **both hover and focus**; the addendum says A.6's "仮想スクロールの知見を要求に昇格させた".
- **Spine:** AD-7 covers keyboard reachability, `aria-sort`, color-independent states, monospaced right-aligned fixed decimals, and focus restoration; AD-5 covers pagination/limits. Missing with no Deferred rationale: live result count, skeleton/no-layout-shift loading states, freshness timestamp, screen-reader (aria-live) notification discipline, and tooltip focus parity for Lightweight Charts (the AD-2 JSON exception). Virtual scrolling is not mentioned at all.
- **Impact:** these patterns silently drop during Story creation; "ベンチマーク調査" findings in the PRD have no architectural owner.
- **Suggested landing:** add them to AD-7 / a UX Convention row, or list them explicitly in Deferred with a v1 rationale.

### G-5 (Medium) — cross-screen empty states and missing-value display convention absent

- **PRD:** FR-1 (0 holdings → explicit empty state, no zero-division), FR-4 (no match → empty state), FR-5 (no data for a timeframe → empty state, no exception), FR-7 (0 results → empty state), FR-6 (欠損値は「—」等で明示し 0 と混同しない), §3 (現在値未取得銘柄は評価額から除外し対象外の旨を表示).
- **Spine:** only AD-8 partially covers the valuation case ("その旨をレスポンスに含める"). No AD, Convention row, Map row or Deferred entry defines the general empty-state or "—" convention.
- **Impact:** four testable PRD consequences have no design location; htmx fragments may differ per screen.
- **Suggested landing:** add a Convention row ("Empty & missing values") and reference it from AD-2/AD-7 and the FR-1/4/5/6/7 Map rows.

### G-6 (Medium) — failure semantics and job-status state machine not defined

- **PRD:** FR-2 (external fetch failure → dashboard still renders; only the failed part shown in error state), FR-3 (status `running → success/failed`, error content shown and retry offered), FR-11 (failure → error state and re-execute action).
- **Spine:** AD-2 routes trigger through htmx; AD-3 replaces the old template; the "State & cross-cutting" Convention names the existing `AppException` envelope and a shared fragment error component. No rule defines the status values/transitions, per-widget failure isolation, or retry/re-execution affordance.
- **Impact:** the PRD's most visible interactive behaviours are left to ad-hoc Story decisions.
- **Suggested landing:** add a Convention/AD rule covering the status model in the Schema, fragment-level partial failure, and the retry action.

### G-7 (Medium) — FR-14 N+1 resolution rule absent

- **PRD:** FR-14 consequence: "N+1 クエリが検出された場合は具体的な解消策（JOIN / eager loading 等）が講じられる"; A.4 names three concrete N+1 sites.
- **Spine:** AD-5 handles Python post-filtering and unbounded responses; AD-1 puts SQL in Repositories. N+1/JOIN/eager loading/batching is never mentioned.
- **Impact:** FR-14 is only half represented (pagination and limits), despite SM-3's 200ms target.
- **Suggested landing:** extend AD-5 with an N+1 → JOIN/eager-loading/batch-inside-Repository rule and note it in the FR-14 Map row.

### G-8 (Low / partial) — refactor-decisions constraint only indirectly inherited

- **PRD:** §4.7 constraint 5 / Appendix A.5 / addendum: "converter / fetcher / saver / parser の新規共通化は行わない".
- **Spine:** the last Deferred entry references `docs/develop-guide/refactor-decisions.md` and "UJ 直結ファイルのみ是正", covering the *bulk-fix* constraint but not naming the new-common-module prohibition.
- **Suggested landing:** name the prohibition explicitly in that Deferred entry.

### G-9 (Low) — FR-11 result composition not represented

- **PRD:** FR-11 consequences: asset curve, trade log and evaluation metrics (e.g. Sharpe) on one screen; trade log contains at least datetime / symbol / side / quantity / price (details Strategy-gated).
- **Spine:** Map row "FR-10 / FR-11 バックテスト" only names `backtest.py`, service and template, governed by AD-6/AD-1/AD-4 (execution, layering, contracts). None of the three result parts appears.
- **Suggested landing:** add a one-line result-composition note to the Map row (column details may remain Strategy-gated).

## Summary tally

| Id | Severity | Area |
| --- | --- | --- |
| G-1 | High | SM measurement conditions / OQ-7 / binds |
| G-2 | High | WCAG 2.1 AA + SM-8 contrast |
| G-3 | High | FR-9 CSV consistency, endpoint, pagination, governance mismatch |
| G-4 | Medium-High | A.6 patterns (freshness, live count, skeleton, aria-live, tooltip focus) |
| G-5 | Medium | empty states / missing values |
| G-6 | Medium | error semantics / job status machine |
| G-7 | Medium | FR-14 N+1 |
| G-8 | Low | refactor-decisions explicitness |
| G-9 | Low | FR-11 result composition |

No gap above is a restatement of the intentional OQ-1/2/3/5 resolutions or the explicitly v1-out items.
