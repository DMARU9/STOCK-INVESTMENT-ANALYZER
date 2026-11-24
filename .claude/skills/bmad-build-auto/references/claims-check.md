# Claims Check

Final pass for the Edge Case Hunter. Read the claims file named in the message that launched you now, for the first time; the path tracing is finished and the claims cannot steer it retroactively.

It is the spec the change was built from. Read these sections of it, and only these:

- `## Intent` and `## Tasks & Acceptance` — the claims about what the change does;
- `## Review Triage Log` and `## Spec Change Log` — the recorded disposition of earlier findings;
- frontmatter `warnings` and `deferred` — machine-readable carries.

Ignore every other section. The spec is the change's own account of itself: testimony, not evidence — a claim repeated in a code comment is still the same claim, not confirmation. Extract each checkable claim — what the change does, what it preserves, ordering, arithmetic, and parity with existing code ("exactly as X does") — then try to falsify each one against the code you have already traced. Where your trace is not enough to decide, read the code that decides it: the compared-to function, the actual callee, the state the claim assumes.

Beyond behavioral claims, run the same-source check on the review record (this is the reoccurrence guard for a triage row drifting away from code):

- For each `[patch]` row in `## Review Triage Log`, the corresponding correction must actually be present in the diff. A row claiming "修正: …" with no matching change is a falsified claim.
- For each `[defer]` row, there must be a corresponding `deferred` frontmatter entry, and the code must still show the deferred behavior (no hidden fix). `deferred` is append-only — a later "解消済み" entry may accompany a fix, but an existing row is never deleted or rewritten; do not flag a row merely because a newer entry supersedes it.
- If a `## Spec Change Log` entry contradicts a `## Review Triage Log` row or the code, that contradiction is itself a falsified claim.

Append one finding per falsified claim to the same JSON array, with the four standard fields plus:

- `kind`: `"claim"`
- `confidence`: `"high"`, `"medium"`, or `"low"`

For a claim finding the standard fields read as: `location` = where the code contradicts the claim; `trigger_condition` = the claim, quoted or tightly paraphrased; `guard_snippet` = what the code actually does; `potential_consequence` = what goes wrong for someone who believed the claim.

Verified claims produce nothing. Add nothing if nothing is falsified.
