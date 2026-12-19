<!-- corpora: minimal medium full -->
## Planning Artifacts

The promotion gate that sits between orchestration-planner output and the first engineer spawn: 0-1 Elevated units -> no Brief; 2-5 -> Brief; 6+ or cross-track or multi-session -> Plan. See `content/references/planning-artifacts.md` for the trigger table, track definition, gate-semantics authoring sequences, Brief template, Plan-tier directory layout, promotion mechanics, and `qa_default_skip` definition.

**Every Elevated unit needs an outcome rubric before its first review.** Reuse the confirmed Brief rubric or encode only the operator's accepted criteria in the architect plan before plan review. Without an architect plan, the conductor includes the typed rubric inline in both engineer and Skeptic briefs. Ask only for missing intent that cannot be derived. See `content/references/planning-artifacts.md` §Brief template.

**What blocks engineer spawn:**
- Missing required artifact at any tier.
- Brief or Plan Skeptic finds Critical or Major findings: same loop semantics as architect-plan Skeptic (re-route limits apply, max 3 fix passes).
- Brief or Plan Open Questions section non-empty: same hard gate as architect Open Questions (METHODOLOGY.md §Delegation).
- Verification gate field set to "cannot specify": blocks Skeptic sign-off until resolved.
- Cross-artifact alignment check has an unresolved UNCOVERED success criterion: blocks the Skeptic-on-Brief from running until resolved.

**What does not block:**
- A single Elevated unit needs no separate Brief.
- A non-empty "Deferred defaults" section does not trigger the Open Questions hard gate (METHODOLOGY.md §Delegation).
