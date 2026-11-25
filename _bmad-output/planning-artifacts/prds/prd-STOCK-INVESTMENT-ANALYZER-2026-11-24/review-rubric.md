# PRD Quality Review — STOCK-INVESTMENT-ANALYZER 大幅改革

## Overall verdict
This is an unusually well-sourced PRD for an internal brownfield tool: a file:line-evidenced Appendix A, 14 FRs with mostly concrete consequences, explicit non-goals, and genuine counter-metrics, all respecting the user's deliberate scope choices. It is not yet decision-ready for its chain-top role: the portfolio data source is both questioned (OQ-4) and already committed to (FR-13), cross-cutting a11y/responsive requirements and the UX research in A.6 have no acceptance criteria, and two wiring defects (broken `§ Constraints` ref, unlinked addendum) will make extraction lossy.

## Decision-readiness — thin
The genuine decisions are stated plainly (§1: 4 screens, full modernization; §5/§6.2: auth and fetch-efficiency out), and the `[NOTE FOR PM]` at §1 line 24 marks a real tension — "選定結果が大規模な構成変更や新規インフラを伴う場合は、Correct Course を検討する" — while `addendum.md` records rejected alternatives with reasons. That part is honest, not neutralized.

But the flagship dashboard capability is simultaneously decided and undecided: OQ-4 asks "ポートフォリオ（保有銘柄・評価額）のデータ源はどこか ... v1 で新規追加するかダッシュボードから除外するか", FR-1 demands "評価額と保有銘柄一覧が含まれる", Appendix A.2 reports "API も Repository / Service も皆無", and FR-13 already lists FR-1 as an API to add. There is no default, owner, or decision gate. Separately, §4.1 and §3 pre-decide template reuse ("既存の管理画面 ... を足場に拡張する", "既存 ... を足場とする") although §1/§6.2/OQ-5 delegate template disposition to Architecture. OQ-2 and OQ-3 are genuinely open but have no staging before Stories.

### Findings
- **[critical]** Portfolio capability is committed and questioned at once (§4.1 FR-1; §8 OQ-4; §4.5 FR-13; Appendix A.2) — FR-13 already promises the API while OQ-4 asks whether portfolio is in v1 at all; no fallback, decision owner, or deadline. *Fix:* Resolve OQ-4 before Stories with an explicit decision in §1/§6: either add greenfield portfolio Model/Repository/Service/Schema to FR-13 scope, or remove portfolio from FR-1/UJ-1/SM-1 and mark "dashboard portfolio" as v2 non-goal.
- **[high]** "足場に拡張する" contradicts the delegated tech choice (§4.1 Description; §3 Glossary; §6.2; §8 OQ-5) — full modernization with stack undecided cannot also assert Jinja template reuse as a requirement. *Fix:* Rewrite to capability level ("既存手動トリガと同等の起動・ステータス確認を提供"; 置換／併存は Architecture が判断) and remove "足場とする" from the Glossary.
- **[medium]** Deferred OQ-2/OQ-3 lack a decision stage (§8; §4.4 FR-10; §4.3 FR-8) — "Architecture で判断する" appears, but not when decisions are needed or what Stories should assume meanwhile. *Fix:* Add "Architecture 決定 → Stories 着手" gates with default positions (同期実行／ローカルストレージ) and reversal cost noted.

## Substance over theater — adequate
Persona use is disciplined: one named protagonist (§2.3 "DMARU（PM・本ツールの主要利用者）", 4 short UJs) and JTBDs that name concrete jobs ("決算指標で銘柄を絞り込み、条件を再利用したい"). Appendices A.1–A.5 cite `file:line` evidence and A.6 records specific product patterns and anti-patterns rather than generic "modern UI" claims. The performance numbers trace to `frontend_spec.md` §4.1 via addendum §性能目標の出典, so the NFRs are not boilerplate. Residual theater risk is modest: §1 "Delta" is qualitative only, and no current-state measurements back the "大幅改革" claim.

### Findings
- **[medium]** No baseline or measurement protocol for the headline targets (§7 SM-2/3/4; §4 FR-1/5/7; addendum §性能目標の出典) — targets are inherited from the spec with no "before" values, so improvement cannot be demonstrated and "初期表示時刻" / "操作応答" are undefined events. *Fix:* Record current-state timings (or mark 未計測 explicitly) and define measurement conditions: trigger/end event, dataset size, device/network, and percentile (e.g. p95 on 3 runs).

## Strategic coherence — adequate
The thesis is explicit and load-bearing: §1 "仕様書に書かれた機能が画面で触れない状態は、本次改革が解決すべき第一の問題である", followed by a coherent two-pronged answer (FR-1〜FR-11 deliver screens, FR-12〜FR-14 make the backend able to support them). SM-1 validates journey completion rather than activity, and SM-C1/C2 genuinely guard against gaming ("情報量を削って目標を達成してはならない", "改造範囲の拡大自体は価値ではない"). This is a coherent problem-solving scope, not a backlog with headings.

What is missing is sequencing: §6.1 lists greenfield backtest (A.2: "API・Service・Schema・Model のいずれも存在せず"), greenfield portfolio, and existing-endpoint UI work as one undifferentiated set, so Stories will invent the critical path. SM-5/SM-6 measure conformance (Pydantic, test command), not thesis outcomes — acceptable as secondary but insufficient as proof of reform.

### Findings
- **[medium]** No intra-MVP priority or dependency order (§6.1; Appendix A.2) — risks Stories being sliced by convenience while the portfolio decision and OpenAPI contract definitions are upstream of several FRs. *Fix:* Add 1–2 sentences ordering slices with rationale (contract/decision first → dashboard → screening → stock detail → backtest) and name which FRs block which.
- **[low]** SM-5/SM-6 are implementation gates presented as success metrics (§7) — "100% Pydantic" and "unit が並列実行可能な状態" describe means, not user value. *Fix:* Keep under Secondary but label "gate, not outcome"; do not cite them as evidence the thesis held.

## Done-ness clarity — thin
By count it looks strong: empty states (FR-1/4/5/7), numeric bounds (3s / 200ms / 1s), a job state machine (FR-3), UTF-8 BOM (FR-9), and schema/pagination/no-ORM rules (FR-12〜FR-14). Several are genuinely verifiable. The weakness is what an engineer cannot declare done for:

(a) WCAG 2.1 AA and 360〜1920px appear only in §1 line 24, §6.1 and addendum — no FR consequence and no SM — while A.6 supplies concrete, testable patterns (keyboard equivalence of hover info, `aria-sort`, non-color up/down distinction, skeleton without layout shift, freshness stamp) that are not requirements anywhere; (b) core inputs are undefined: "評価額" (FR-1) has no formula/currency, "主要インデックス（日経225等）" no enumeration, "指標・期間・複合条件" (FR-7) no domain, "売買ルール" (FR-10) no vocabulary; (c) the timing consequences have no measurement definition; (d) FR-14's "N+1 クエリが検出された場合は" is conditional, so absence of detection passes.

### Findings
- **[high]** No acceptance criteria for a11y/responsive (§1 line 24; §6.1; addendum §UI 基盤の技術選定; Appendix A.6) — these are stated as constraints but trace to no testable FR or SM, so Stories cannot inherit them. *Fix:* Add a cross-cutting FR-15 (or measurable NFR section + SM-7): keyboard-only completion of UJ-1〜4, `aria-sort` and live result count on the screening table, non-color up/down text, no horizontal overflow at 360/1920px, and WCAG AA contrast checks — source the list from A.6.
- **[high]** "評価額" is undefined and its data source is open (§4.1 FR-1; §3 Glossary; §8 OQ-4) — no formula, P/L distinction, or currency, so neither backend response nor dashboard display has a pass condition. *Fix:* Add a Glossary entry with formula and rounding/currency, or remove portfolio parts from FR-1 per the OQ-4 decision.
- **[medium]** Filter and strategy input domains are undefined (§4.3 FR-7 "指標・期間・複合条件"; §4.4 FR-10 "売買ルール") — "条件を満たす銘柄のみ" and "実行できた" cannot be tested without the allowed set. *Fix:* Enumerate supported indicators/operators/period semantics and a minimal rule vocabulary, or set an explicit gate that UX/Architecture must define them before Stories.
- **[medium]** Performance consequences lack measurement conditions (§4 FR-1/5/7; §7 SM-2/3/4) — same root cause as the Substance finding; in particular it is unclear whether external API latency (FR-2 news/Nikkei) is inside the 3s budget. *Fix:* Define measured events, environment and percentile once, and reference that definition from each FR consequence.
- **[low]** Conditional N+1 criterion (§4.5 FR-14) — "N+1 クエリが検出された場合は具体的な解消策が講じられる" makes detection optional. *Fix:* Replace with a pass/fail condition, e.g. "一覧1リクエストの SQL 発行数が結果件数に比例しない" and name the detection method (query log / assertion in tests).

## Scope honesty — strong
This dimension does real work: §5 Non-Goals and §6.2 Out of Scope explicitly attribute the three exclusions to the user; six inline `[ASSUMPTION]` tags round-trip to §9; six OQs are registered; and the addendum records the rejected "既存スタック維持" option, the v1→v2 auth change (memlog entries 8, 10), and the fetch-optimization boundary. De-scoping is never silent, and the deliberately chosen exclusions are not reported as gaps here. Only minor staleness remains.

### Findings
- **[low]** OQ-4 cites an audit that is already complete (§8 "(Appendix A の監査待ち)" vs Appendix A.2) — misleading about why the question is open. *Fix:* Change to "Appendix A.2 の監査結果（ポートフォリオ backend 皆無）を前提に、v1 採否の判断待ち".
- **[low]** Performance-relaxation path lives only in the addendum (addendum §性能目標の出典: "緩和する場合は Open Question として PM 承認を取る") while §8 registers no such OQ. *Fix:* Add a short "性能目標の緩和は PM 承認必須" line to §7 or a Constraints section referencing the addendum.

## Downstream usability — adequate
Traceability infrastructure is sound: Glossary present (§3), FR-1〜FR-14 contiguous, UJ-1〜UJ-4 with a named protagonist (§2.3), SM-1〜SM-6 plus SM-C1/C2, OQ-1〜OQ-6, and all six assumptions indexed (§9). Cross-references like "付録 A 参照" (FR-14) and "UJ-1" resolve. Two extraction hazards stand out: FR-13 points to a section that does not exist, and the addendum carrying the Correct Course trigger and rejected alternatives is never referenced from the PRD body.

### Findings
- **[high]** Broken cross-reference "§ Constraints 参照" (§4.5 FR-13) — there is no Constraints section anywhere in the PRD; the nearest material is scattered across §1, §5, §6.1 and the addendum. *Fix:* Add a short § Constraints collecting non-breaking API contract, WCAG AA, 360〜1920px and 3s/200ms/1s, and point FR-13 there; otherwise replace with explicit section refs.
- **[medium]** Addendum is not wired into the PRD (§0 lists other inputs but not `addendum.md`) — UX/Architecture may never see the rejected Jinja/Bootstrap assumption, the a11y/performance constraints, or the Correct Course trigger. *Fix:* In §0 add "判断経緯・却下理由は `addendum.md` を参照" and surface its binding constraints into §3/§6.1.
- **[low]** Glossary omits "ポートフォリオ評価額" and "売買ルール" used in FR-1/FR-10 (§3 vs §4) — breaks standalone section reading. *Fix:* Add entries (or fold definitions inline) consistent with the OQ-4 decision.

## Shape fit — adequate
The shape matches the product: internal single-operator brownfield, so four lightweight UJs around DMARU (§2.3) are appropriate rather than over-formalized persona theater, and Appendix A.1–A.5 anchors new work in actual code paths. Chain-top usability matters more than for a standalone PRD, which is why the missing requirement conversion below hurts: A.6's research is filed as "比較ダッシュボード調査（UI 要求の裏付け）" but its load-bearing patterns never reach §4 — only generic "比較機能" and "ツールチップ" survive in §3, and even those lack consequences. Also, "ログイン済みのブラウザで" in UJ-1 presumes an auth flow whose UI is out of scope.

### Findings
- **[high]** A.6 patterns are evidence-only, not requirements (Appendix A.6 vs §4) — sortable headers with `aria-sort`, live result count, virtual scrolling, skeleton without layout shift, and keyboard equivalents are absent from every FR/SM, so UX has nothing source-extractable. *Fix:* Convert the 4–5 load-bearing patterns into FR-7/FR-15 consequences (overlaps the Done-ness a11y finding); leave the remainder in the addendum as design guidance.
- **[low]** UJ-1 assumes login UX (§2.3 UJ-1 vs §5) — ambiguous for a v1 with no auth screens. *Fix:* Write "既存 JWT 認証基盤でログイン済みのブラウザで" to make clear no new UI is implied.

## Mechanical notes
- ID continuity is clean: FR-1〜FR-14, UJ-1〜UJ-4, SM-1〜SM-6 + C1/C2, OQ-1〜OQ-6; all six inline `[ASSUMPTION]` tags appear in §9 and vice versa.
- Broken cross-ref `§ Constraints` in FR-13 (no such section) — see Downstream usability; `付録 A 参照` and `frontend_spec.md 4.1` resolve.
- OQ-4 wording "監査待ち" is stale vs Appendix A.2; §0 "*Working title — confirm.*" is still open although the H1 title is descriptive.
- Minor language: FR-11 "日時・銘柄・売買区分・数量・価格を至少含む" → "少なくとも含む"; §2.3 "内部的single-operator" spacing.
- Required sections for this product/stakes are present except the measurable NFR/Constraints content noted above; the em-dash phrase "(§ Constraints 参照)" is the only dangling reference.
