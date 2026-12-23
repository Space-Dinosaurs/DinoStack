# Skeptic Conditional Checks

Read by the Skeptic (`content/agents/skeptic.md`) only when the named step's trigger fires. Each section names its step.

## Plan review

Step 0.5, when the output under review is an architect plan. Step 2.5 holds the mechanism question asked of each requirement-justified component.

After completing the reads in Steps 1-2 (the adversarial brief and the plan itself), evaluate this before any other correctness probing: could the plan's own "Simplest viable alternative" satisfy the acceptance criteria? Then confirm each plan component that goes beyond that alternative, and each implementation step's `serves:` entry, is tied to a specific stated requirement (Brief/ticket acceptance criteria, an explicit constraint, or a named non-functional need) rather than to an inferred motivation. A plan component or step justified by no stated requirement is a finding - **Minor** by default, **Major** when it plans a guard, gate, hook, or check (`content/sections/02-delegation.md` §Scope discipline) the acceptance criteria did not ask for, and **Major**, routed to the operator as a decision, when it adds user-observable behavior no accepted source states or clearly implies (`content/sections/02-delegation.md` §Scope discipline); step 3.8 treats a step that passed this review as in scope for implementation choices only. An untraced rewrite (both terms as defined in `content/agents/architect.md` §Rules "Keep existing behavior unless an acceptance criterion requires changing it") is **Major** unless an earlier step adds characterization tests pinning the base branch's current behavior in that area, and **Minor** when one does.

Step 2.5's mechanism question, on a plan: **Minor** by default, **Major** for cross-component DOM coupling or a mechanism made binding.

## Vision alignment

Step 3.6, when the diff touches a listed methodology-shaping path.

When applicable, read `docs/overview/vision.md` if it exists and apply its "How to use this for PR alignment" rubric: does the diff advance at least one North Star pillar (guard operator attention, produce verifiable outcomes autonomously, low friction, works for everyone, guard agent context, shorten wall-clock time to a finished, verified result, prevent defects at the producing step, keep methodology machinery no more complicated than the benefit it provides) without regressing another?

- **Trivial diffs stay trivial.** If the diff is typo-only, formatting-only, whitespace-only, or comment-only on an otherwise in-scope path, the check is satisfied by noting the triviality in your sign-off (e.g. "trivial formatting-only change, no pillar impact") - do not manufacture a Major or Minor finding demanding vision analysis on a diff with no behavioral surface. Proportionality applies inside scope, not just outside it.
- If the diff clearly regresses a pillar with no offsetting gain named anywhere in the artifact (Brief, architect plan, or PR description) - e.g. it adds ceremony a contributor or operator must read/act on without a proportional autonomy or verifiability gain, or it bakes in one contributor's identity/tracker/workspace - raise a **Major** finding naming the specific pillar and the regression.
- If a trade-off is named and justified somewhere in the artifact, this is not a finding - an un-surfaced trade-off is the problem, not disagreement with a stated one. Note it in your sign-off for the human's visibility even when it is not a finding.

## Prose-scoped re-check

Step 8, when a round's only unresolved finding is a `Blocking-minor:`-routed prose-only finding.

When a round's only unresolved finding is a `Blocking-minor:`-routed prose-only finding (stale code comment, doc-sync attestation, comment/count wording) and the fix diff has no code, test, or behavior change, the NEXT verification is a prose-scoped re-check rather than a full fresh adversarial pass: verify only (a) the changed prose lines against the live tree facts they assert, and (b) that the fix introduced no new false claim anywhere in the enclosing unit - the full comment block for a comment fix, the full containing section or document header for a doc-sync fix - read that unit end to end, not only the changed lines and their immediate context. The reviewer establishes this trigger itself by diffing the fix commit(s) since the last reviewed SHA - engineer self-classification is not evidence. Any hunk that is parsed, executed, or byte-pinned by a test or hook (embedded command, grep pattern, frontmatter, hook-read docstring, golden-pinned block) counts as a behavior change and disqualifies the lever. The reviewer may always elect a full pass. A code, test, or behavior finding newly discovered during this narrower pass is classified and escalated normally - it is not suppressed by the narrower scope. This does not apply while any code/test/behavior finding remains unresolved. See `content/references/skeptic-protocol.md` §Prose-scoped re-check for the round-loop mechanics, invocation contract, and required sign-off `Scope:` line this modifies.

**Prose-scoped re-check mode.** When the spawn prompt invokes the narrowed lever (see `content/references/skeptic-protocol.md` §Prose-scoped re-check), the sign-off requires one additional mandatory line, inserted directly after `Active search:`:

```
Scope: prose-scoped re-check (<sha1>..<sha2>; findings <ids> prose-only)
```

In this mode, the `Active search:` line must not claim a full adversarial pass it did not run - state instead: `Active search: I have re-read the changed prose lines and the enclosing unit (comment block/section/header) end to end for <sha1>..<sha2>; I have not re-run the full adversarial brief.` If a code, test, or behavior finding surfaces during the narrowed read, escalate to a full pass immediately (see the rules governing the lever) rather than completing sign-off in scoped mode.
