# Spine Pair Review — STOCK-INVESTMENT-ANALYZER

## Overall verdict

Both spines are structurally complete: all four UJ journeys land as full flows with named protagonist, numbered steps, climax and failure branches; all eight EXPERIENCE defaults and both triggered sections are present; DESIGN sections are in canonical order; every defined token carries a hex value and the frontmatter sources resolve. The pair is nonetheless **CONDITIONAL PASS at best** for downstream consumption: three load-bearing combination contracts are wrong or unstated (nav focus/active-indicator contrast 2.32:1, a focus ring identical to the primary-button fill, and input borders below 3:1), and the two component sheets are not joinable by name — a consumer can copy the tokens but cannot reliably map a visual spec to its behavior. Fix the contrast contracts and add cross-spine aliases/rows before handing to architecture or story-dev.

## 1. Flow coverage — strong

Checked all four journey names in `imports/source-extract.md` §1 (UJ-1 朝の確認 / UJ-2 銘柄調査 / UJ-3 スクリーニング / UJ-4 戦略検証) against EXPERIENCE Key Flows and the IA landing table. All four have DMARU as named protagonist, numbered steps, a `**クライマックス**` beat, and a failure branch where applicable (Flow 1, 4 explicit; Flow 2, 3 empty states are referenced from State Patterns). Each flow terminates on the IA surface promised in the source extract; the screener↔detail round-trip is stated in IA and executed in Flow 3. No misses.

### Findings
- None.

## 2. Token completeness — thin

Extracted 19 color, 7 typography and 11 component definitions from DESIGN frontmatter and 32 DESIGN + 5 EXPERIENCE `{path}` references. All 19 colors are valid six-digit hex; every real token reference resolves (the only apparent miss, `{code}`, is a URL path template in the IA table). Typography roles are fully structured; platform-independent stacks are stated rather than left semantic — acceptable here. Contrast **targets** are stated for body (4.5:1), primary text (14:1+), large text (3:1) and state colors on tinted surfaces, but the load-bearing combinations below are either miscolored or unspecified. Verified by relative-luminance calculation.

### Findings
- **high** `{colors.ink-link}` `#2B5F8A` serves both the nav active indicator (`nav-sidebar.active-indicator`) and the global focus ring (`button.focus-ring`, Typography §), yet on `{colors.surface-nav}` `#1B2430` it measures **2.32:1** — below 3:1 for non-text UI and far below the 4.5:1 body target the spine claims. Keyboard users cannot perceive the current location or focus inside the fixed sidebar. (DESIGN.md frontmatter `nav-sidebar` / `focus-ring`; Colors §; Typography §) *Fix:* introduce a nav-specific indicator and focus token with a light value (a pale blue such as `#B9D6F2` gives 10.4:1 on the nav) and state its target ratio; keep `#2B5F8A` for light-surface links/focus only.
- **high** `button.primary-background` and `button.focus-ring` resolve to the same `{colors.ink-link}` / `{colors.focus-ring}` value, so a focus ring on the primary action has **1.0:1** contrast — the keyed affordance is invisible exactly where it matters most (trigger, execute, retry). (DESIGN.md frontmatter `button`; Do's and Don'ts row 7) *Fix:* define the ring as an offset outline with a guaranteed 3:1 gap against both the button fill and adjacent surface, or specify an inverse-color ring for filled buttons.
- **medium** `border-strong` `#B7C0CC` is explicitly assigned to input and button borders (Colors §) but is only ~1.7:1 on raised/base surfaces, under the 3:1 non-text requirement; no target is stated for it. (DESIGN.md Colors §; `data-table` / `button` component tokens) *Fix:* darken the token to a value ≥3:1 on `#FFFFFF`, or state and justify the exception only for decorative dividers while keeping a separate accessible control-border token.

## 3. Component coverage — thin

Extracted 11 DESIGN Components rows and 8 EXPERIENCE Component Patterns rows. Both sheets contain real multi-rule descriptions, not one-word stubs, and the core data surfaces (table, filter, chart, status badge, error fragment) map one-to-one. However, coverage is partial in both directions: five visual components have no behavioral row, and two behavioral components have no visual row; two more map only incompletely.

### Findings
- **medium** DESIGN components `nav-sidebar`, `metric-cell`, `button`, `empty-state` and `skeleton` have no EXPERIENCE Component Patterns row. Their behavior is scattered across Foundation, IA, Interaction Primitives and State Patterns, so a consumer cannot source a single behavioral contract per component. (EXPERIENCE.md §Component Patterns vs DESIGN.md §Components) *Fix:* add five rows, even if short (focus behavior, missing-value handling, disabled/focus state, single next action, no-shift metrics).
- **medium** EXPERIENCE components `バックテスト設定／結果` and `CSV 出口` have no DESIGN Components row; `ウィジェットカスタマイズ` and `エラーフラグメント` only partially map to `widget-card` / `error-banner` (no visual spec for the grabbed/reorder state, nor for the full-screen error fragment). (DESIGN.md §Components) *Fix:* add visual rows for backtest config/result layout, CSV export control, reorder affordance and fragment-level error surface.

## 4. State coverage — adequate

Walked all four IA surfaces. Dashboard: cold load, zero holdings, partial index/news failure, whole-screen error, trigger state machine, freshness and widget-save fallback are covered. Stock detail: search zero-hit, no-timeframe-data, missing fundamentals and freshness are covered. Screener: zero hits, duplicate save, cold load are covered. Backtest: cold load is covered globally, validation and calculation failures exist only in the flow. Offline, permission-denied and stale-after-success do not apply to a single-user, JWT-assumed internal tool with a 30s polling freshness stamp.

### Findings
- **medium** The backtest surface's `必須パラメータ欠落`, `計算中…` and `計算失敗（role="alert" + 再試行）` states appear only in Flow 4's failure branch, not in the State Patterns table where a consumer looks first. (EXPERIENCE.md §State Patterns vs §Key Flows Flow 4) *Fix:* add three rows with surface `バックテスト結果`.
- **low** No explicit `取引ログ0件` / flat-equity state for a backtest that produces no trades; the equity curve, trade log and Sharpe cells would all be empty. (EXPERIENCE.md §State Patterns) *Fix:* define a zero-trade state that keeps the three-panel layout and uses `—` rather than `0`.

## 5. Visual reference coverage — adequate

No `mockups/` or `wireframes/` directories exist to audit. The only artifact under `imports/` is `source-extract.md`. Both spines state the conflict rule once — "SPINE と DESIGN が衝突した場合は本文が優先する" (EXPERIENCE preamble) — and the frontmatter `sources` entries point at the final PRD and Architecture spine from which the extract was distilled; both paths resolve from the repo root.

### Findings
- **low** `imports/source-extract.md` is never linked inline or named in either spine, so a downstream consumer cannot tell that a curated constraint extract exists (and that it, not the raw PRD, is the distilled contract). (DESIGN.md / EXPERIENCE.md §Foundation) *Fix:* add one inline reference naming what it contains (UJ/FR/AD constraints) at the frontmatter or Foundation note.

## 6. Bloat & overspecification — adequate

DESIGN prose is allowed editorial voice and uses it purposefully ("精度が主役"); EXPERIENCE prose stays mostly behavioral. No pixel values are restated where tokens exist, no persona re-introduction beyond one Foundation sentence, and the per-surface rules are concise tables rather than paragraphs. Minor cross-layer duplication remains.

### Findings
- **low** DESIGN Components restate behavior owned by EXPERIENCE — `data-table` `aria-sort` update, `widget-card` / `chart-frame` no-shift height lock on load, `chart-frame` tooltip on hover *and* focus — and the "v1 は4画面" scope is repeated in DESIGN Brand & Style, EXPERIENCE Foundation and the IA table. (DESIGN.md §Components, §Brand & Style; EXPERIENCE.md §Foundation, §IA) *Fix:* keep only the visual glyphs (▲/▼) and sizing in DESIGN; defer ARIA state, focus equivalence and scope enumeration to EXPERIENCE.

## 7. Inheritance discipline — thin

Both `sources` frontmatter lists resolve. UJ short labels are verbatim from the PRD/source extract. Token references in EXPERIENCE resolve to DESIGN tokens by name. The failures are vocabulary and alias-level: component names, state vocabularies and one color-usage rule are not identical across the spines (and one is not internally identical within DESIGN).

### Findings
- **medium** Component names differ across spines with no alias table: DESIGN uses kebab-case English (`data-table`, `error-banner`, `widget-card`) while EXPERIENCE uses Japanese (`データテーブル`, `エラーフラグメント`, `ウィジェットカスタマイズ`). `エラーフラグメント` vs `error-banner` in particular are not the same concept (fragment vs inline banner). (both §Components / §Component Patterns) *Fix:* adopt one canonical name per component and show the paired name in parentheses at first use.
- **medium** Status vocabulary mismatch: DESIGN frontmatter `status-badge` defines three states (`running` / `success` / `failed`), but EXPERIENCE Component Patterns and State Patterns define four (`未開始` → `取得中…` → `取得完了 HH:MM` → `取得失敗`); `未開始` has no visual token. (DESIGN.md `status-badge`; EXPERIENCE.md §Component Patterns) *Fix:* add a `not-started` foreground/background token pair with a stated contrast target.
- **medium** Contradictory ink rule: Colors § states "Muted はキャプション専用で、数値には使わない", yet `chart-frame.axis-foreground` is `{colors.ink-muted}` (axis numbers are numbers) and EXPERIENCE assigns 据え置き (a state value) to `{colors.ink-muted}`. (DESIGN.md frontmatter `chart-frame`; EXPERIENCE.md status-badge row) *Fix:* narrow the prose rule to "caption and non-value chrome only" or add a dedicated neutral state token.
- **low** Glossary not identical for the chart crosshair: `crosshair` token, `十字カーソル` in DESIGN §Components, `クロスヘア` throughout EXPERIENCE. (DESIGN.md / EXPERIENCE.md chart sections) *Fix:* pick one term and use it in both spines.
- **low** Font stack restatement differs: typography tokens begin with `system-ui,`, while Typography § and Bootstrap inheritance note begin with `-apple-system`. (DESIGN.md frontmatter `typography`; §Typography, §Brand & Style) *Fix:* quote the token stack verbatim in prose or state that prose lists the Bootstrap fallback only.

## 8. Shape fit — strong

DESIGN.md contains all eight body sections in canonical order: Brand & Style → Colors → Typography → Layout & Spacing → Elevation & Depth → Shapes → Components → Do's and Don'ts. EXPERIENCE.md contains all eight required defaults (Foundation, IA, Voice and Tone, Component Patterns, State Patterns, Interaction Primitives, Accessibility Floor, Key Flows). Triggered sections earn their place: Inspiration & Anti-patterns maps to PRD Appendix A.6 comparison research cited in the extract; Responsive & Platform maps to the explicit 360–1920px multi-breakpoint requirement. No invented sections.

### Findings
- None.

## Mechanical notes

- All actual token references resolve; `19 colors / 7 typography roles / 11 components` in `.memlog.md` match the frontmatter exactly. The regex false-positive `{code}` is a route parameter in `/stocks/{code}` (EXPERIENCE IA table), not a token reference.
- `sources` frontmatter resolves for both spines: PRD `prd-STOCK-INVESTMENT-ANALYZER-2026-11-24/prd.md` and `ARCHITECTURE-SPINE.md`. Both files carry `status: final` and `updated: '2026-11-24'`.
- EXPERIENCE declares an extra `description` frontmatter key relative to the example spines; harmless for consumers but note the two spines do not use identical frontmatter key sets.
- No Mermaid diagrams or inline image embeds exist in either spine, so no diagram syntax to validate.
- Naming to watch when merging with the parallel accessibility lens: the nav-contrast and border-contrast defects above are the same root cause as its findings — keep one fix list.
