<!-- corpora: minimal medium full -->
## QA Gate

**QA fires for every full-route Elevated unit unless `qa_skip` is one of the 5 valid enum values: `pure-backend-library`, `config-only`, `type-only-refactor`, `dep-bump-no-runtime-change`, `docs-only`.** On the single-review route QA fires only for a user-visible UI change, with the acceptance text as criteria (§04 Elevated routes). The rationale is logged in the Brief / architect plan. A project having no `qa.md` is NOT a reason to skip QA. The `qa_default_skip` key in `.agentic/config.json` is reserved and inert (canonical definition in `content/references/planning-artifacts.md`).

**Concurrent QA + Skeptic for UI-visible changes.** When a unit's `qa_criteria` indicates QA fires (`qa_skip == null`, scenarios non-empty), spawn `qa-engineer` IN PARALLEL with the Skeptic in a single message (both background). Sign-off requires both to pass. For non-UI or deferred-QA paths, the post-Skeptic QA flow applies. See `content/references/qa-gate.md` for the full step-by-step gate flows, per-ticket in-flow rules, conductor env preflight, INCONCLUSIVE classification, parallel-by-worktree fan-out, and the dev-server boot pattern.

### Diff-read rule and review ordering

**For Elevated correctness, security, auth, crypto, or payments units, the Skeptic MUST read the diff in full before sign-off. QA evidence is supplementary - it confirms runtime behavior but does not substitute for line-by-line diff review. On these units the review order is fixed: diff first, QA evidence second.**

For behavior-visible Elevated units that are not in the exclusion set above (UI changes, behavioral feature additions), the Skeptic SHOULD read the diff AND the QA evidence. When both are present, the Skeptic may use QA evidence as the primary signal for UI correctness claims, but diff review remains required for logic, side effects, and security surface.

For Low or Trivial units, no Skeptic runs. QA is not spawned for Trivial units; QA for Low units follows the standard flow above.

**Reading 'diff is secondary' as 'diff is optional' on any Elevated unit is a protocol violation.** The diff obligation is unconditional for Elevated units; only the ordering and primary-signal weight differ by risk class.

### Re-route limits

**Re-route limits.** Within any loop (Skeptic re-route or QA re-route), the conductor applies a max of 3 fix passes in a Skeptic loop (single-review route and architect-plan review: `content/references/skeptic-protocol.md` §Complexity-based round limit), then takes the cap exit below, and 3 in a QA loop, then escalates to the human. This applies to loops inside `/ds-implement-ticket` Phase 6 and 6b, and to any ad-hoc Skeptic loop the conductor runs outside that command. The conductor tracks re-route count in-context.

**At the cap, what is still open decides the exit - never silent continuation.** If the latest spawn returned no completed review, that is not a cap exit: unreviewed work never ships. Resend it once, `What to review:` byte-identical (uncharged); if it fails again, take (a). (a) A cap blocker is an open Critical, or an open Major touching security, auth, crypto, payments, secrets or an irreversible operation: escalate it to the human (`[stop: grant - review round]`; for a plan `[stop: ratify - plan-review cap]`), stating cost-to-date and what the next round is expected to buy. (b) With no cap blocker, do not ask: fix the clear findings in one last pass, ship on green gates, and record the rest under the PR's `## Limits we accept`; a plan is revised for its open findings and built, with code review and QA as the check. **An unresolved Critical always blocks - the cap never ships a Critical.** This governs ad-hoc Skeptic loops and `/ds-implement-ticket` Phase 6 alike. **The 3-round cap is mechanically enforced by `hooks/enforce-skeptic-round-cap.py` regardless of caller; the 2-round caps and the Critical-never-ships rule are conductor-enforced.** Full policy - including the hook's fail-open condition, its known residuals, the value-per-round gate that governs whether a round is spawned at all, and the ordering rule for enforcement-only units - is in `content/references/skeptic-protocol.md` §Round budget and value-per-round gate.

**Convergence failure.** A convergence failure occurs when a Skeptic raises the same finding unchanged after the Engineer claimed to have addressed it. A convergence failure ends the loop at once and takes the cap exit above. Within the persistence loop, one re-raise after a claimed fix is sufficient (overrides the 2-re-route rule in skeptic-protocol.md Section 5 - see that section for the override note).
