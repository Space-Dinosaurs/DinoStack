---
marp: true
theme: default
paginate: true
style: |
  @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;600;700;800;900&family=Nunito+Sans:wght@400;600;700&family=JetBrains+Mono:wght@300;400;500&display=swap');
  section {
    font-family: 'Nunito Sans', system-ui, sans-serif;
    background-color: #02050C;
    background-image:
      radial-gradient(800px 480px at 14% -10%, rgba(24,224,255,0.12), transparent 60%),
      radial-gradient(680px 420px at 100% 0%, rgba(176,107,255,0.10), transparent 58%),
      radial-gradient(720px 560px at 70% 115%, rgba(24,224,255,0.05), transparent 60%);
    color: #eaf1fb;
    color-scheme: dark;
  }
  h1, h2, h3, h4, h5, h6 {
    font-family: 'Orbitron', system-ui, sans-serif;
    color: #ffffff;
    letter-spacing: 0.01em;
  }
  h1 { text-shadow: 0 0 30px rgba(24,224,255,0.35); }
  h2 {
    color: #eaf1fb;
    text-shadow: 0 0 18px rgba(24,224,255,0.20);
    border-bottom: 1px solid rgba(255,255,255,0.12);
    padding-bottom: 0.18em;
  }
  strong { color: #ffffff; }
  a { color: #18E0FF; text-decoration: none; }
  section.lead {
    display: flex;
    flex-direction: column;
    justify-content: center;
    text-align: center;
    color: #eaf1fb;
  }
  section.lead h1 {
    font-size: 2.6em;
    margin-bottom: 0.2em;
    color: #ffffff;
    text-shadow: 0 0 38px rgba(24,224,255,0.45);
  }
  section.lead p {
    font-size: 1.2em;
    color: rgba(234,241,251,0.78);
  }
  section.highlight {
    background-color: #02050C;
  }
  .columns {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1.5em;
    margin-bottom: 0.8em;
  }
  .columns-3 {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 1em;
    margin-bottom: 0.8em;
  }
  .card {
    background: #0A1020;
    border: 1px solid rgba(255,255,255,0.10);
    border-left: 4px solid #18E0FF;
    border-radius: 12px;
    padding: 1.2em;
    box-shadow: 0 2px 14px rgba(0,0,0,0.45), 0 0 22px rgba(24,224,255,0.06);
    color: #eaf1fb;
  }
  .stat {
    font-size: 2.5em;
    font-weight: bold;
    color: #18E0FF;
    font-family: 'Orbitron', system-ui, sans-serif;
  }
  .label {
    font-size: 0.9em;
    color: #9bb0cc;
    margin-top: 0.2em;
  }
  .callout {
    background: rgba(24,224,255,0.06);
    border-left: 4px solid #18E0FF;
    padding: 0.8em 1.2em;
    border-radius: 0 8px 8px 0;
    margin: 0.4em 0 0.8em 0;
    color: #eaf1fb;
  }
  blockquote {
    border-left: 4px solid #18E0FF;
    padding-left: 1em;
    color: rgba(234,241,251,0.78);
    font-style: italic;
  }
  code {
    font-family: 'JetBrains Mono', monospace;
    background: rgba(255,255,255,0.06);
    color: #9be9ff;
    padding: 0.1em 0.35em;
    border-radius: 4px;
  }
  pre {
    background: #04070F;
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 8px;
    color: #eaf1fb;
  }
  pre code {
    background: transparent;
    color: #eaf1fb;
    padding: 0;
  }
  table {
    border-collapse: collapse;
    background: transparent;
  }
  table tr {
    background: transparent;
  }
  table tr:nth-child(2n) {
    background: rgba(255,255,255,0.03);
  }
  th, td {
    border: 1px solid rgba(255,255,255,0.12);
    padding: 0.4em 0.8em;
  }
  th {
    background: rgba(255,255,255,0.05);
    color: #ffffff;
    font-family: 'Nunito Sans', system-ui, sans-serif;
  }
  td {
    color: #eaf1fb;
  }
  section::after {
    color: #6a7c97;
  }
  mark {
    background: rgba(233,181,33,0.22);
    color: #ffffff;
  }
  kbd {
    background: rgba(255,255,255,0.08);
    color: #eaf1fb;
    border: 1px solid rgba(255,255,255,0.18);
    border-radius: 4px;
  }
  hr {
    background-color: rgba(255,255,255,0.12);
  }
---

<!-- _class: lead -->

# The Skeptic Protocol

Adversarial review that stays independent by design

---

## Why adversarial review matters

<style scoped>
  ul { font-size: 0.92em; }
  ul li { margin: 0.25em 0; }
  .callout { font-size: 0.88em; padding: 0.5em 1em; margin-top: 0.5em; }
</style>

- A reviewer who has seen the implementer's reasoning is **anchored** to that framing
- Self-review catches typos. It does not catch flawed assumptions.
- The value of review is **independence** - seeing the output without the justification
- The Skeptic sees only the output and the adversarial brief, never the Worker's reasoning process
- This is not optional polish. It is the protocol's primary quality gate.

<div class="callout">
A resumed Skeptic has heard its own prior criticism - it gets polite and misses things. Fresh context is what gives the review teeth.
</div>

---

<!-- _class: highlight -->

## The core loop

<style scoped>
  pre { font-size: 0.72em; padding: 0.5em 0.8em; line-height: 1.35; margin: 0.3em 0 0.8em 0; }
  ol { font-size: 0.82em; }
  ol li { margin: 0.15em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

```
Primary agent spawns Worker (with adversarial brief + task)
    |
Worker implements, returns output
    |
Primary agent spawns fresh Skeptic (with brief + output)
    |
Skeptic classifies findings: Critical / Major / Minor
    |
No Critical/Major? ──> Sign-off granted ──> Done
    |
Critical/Major found? ──> Route to new Worker ──> Loop back
```

1. The **primary agent** orchestrates - it never implements Elevated work itself
2. Each **Worker** is a fresh spawn (never a resumed one), briefed with prior rounds' context
3. Each **Skeptic** is a fresh spawn - never continued, never resumed
4. The loop repeats until the Skeptic grants sign-off or the re-route limit is hit

---

## The adversarial brief

<style scoped>
  p { font-size: 0.88em; margin: 0.3em 0; }
  blockquote { font-size: 0.82em; }
  ul { font-size: 0.85em; }
  ul li { margin: 0.15em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

The brief defines the **threat model** the Skeptic must adopt. It is domain-specific - not generic.

> "An attacker controls one compromised account and one compromised device. What can they access, modify, or forge? Look for: session fixation, token replay, privilege escalation paths, and any state the server trusts without re-verifying."

- The primary agent writes it (or extends a template) and passes it to both Worker and Skeptic **verbatim**
- The agent must not soften, summarize, or editorialize the brief
- Nor may it inject a conductor hypothesis, suspicion, or attention-steer - neutrality and completeness are independent axes, with no carve-out for an operator-attributed steer
- Mechanically enforced at spawn time (`enforce-skeptic-neutrality.py`): denies an untagged claim in field 7, or a conductor-composed-steer phrase in the brief
- The ban covers every field, every form, tagged or untagged - the hook checks only two bounded surfaces; the reviewing Skeptic's Step 3.9 Neutrality check is the control for the rest
- The underlying rule is general, not Skeptic-only - it binds every spawn brief, to any recipient role; see subagent-protocol.md Section 11 "Spawn-brief provenance"
- The three sections the conductor composes itself (attack surface, questions the review must answer explicitly, repo-specific hazards) are slots with a stated item form, defined once in subagent-protocol.md Section 11 "Brief section form" - the pasted template is not a slot
- Templates exist for: auth, API endpoints, crypto, DB migrations, data pipelines, smart contracts, architecture docs, general code review

<div class="callout">
Generic briefs produce generic findings. The brief is where you aim the Skeptic at what actually matters for this change.
</div>

---

## Findings classification

<style scoped>
  .columns-3 .card { padding: 0.7em 0.9em; font-size: 0.82em; line-height: 1.35; }
  .columns-3 .card strong { font-size: 1.1em; }
  .callout { font-size: 0.85em; padding: 0.5em 1em; margin-top: 0.4em; }
</style>

<div class="columns-3">
<div class="card" style="border-left-color: #ff5d73;">
<strong>Critical</strong><br/>
Blocks sign-off. Must be resolved. Security vulnerabilities, correctness failures, data loss paths.
</div>
<div class="card" style="border-left-color: #ff9d4d;">
<strong>Major</strong><br/>
Blocks sign-off unless the Worker provides a compelling documented reason to defer. Missing error handling, silent failure edge cases, DRY violations and missed abstractions (duplication, copy-paste programming, reinventing existing helpers).
</div>
<div class="card" style="border-left-color: #3ad99a;">
<strong>Minor</strong><br/>
Never blocks sign-off. Applied automatically by a background agent after sign-off. Style, logging gaps, low-impact optimizations.
</div>
</div>

<div class="callout">
Every finding must be classified. Unclassified findings default to Major. The Skeptic cannot wave something through without saying what it is.
</div>

<div class="callout">
<strong>Behavior class determines severity.</strong> Only a behavior finding is eligible for Critical or Major: a defect in the shipped code or its runtime, an unmet acceptance criterion or <code>qa_criteria</code> scenario, a security/data-boundary issue, fabricated evidence, or a code-quality defect in the diff itself. A defect in the methodology's own paperwork about the code - doc-sync, count-sync, attestation wording, plan prose, test strength - is <strong>Minor</strong>. Every check still runs; only the tier changed.
</div>

---

## Escalation and round limits

<style scoped>
  ul { font-size: 0.78em; }
  ul li { margin: 0.1em 0; }
  p { font-size: 0.8em; margin: 0.15em 0; }
  .callout { font-size: 0.78em; padding: 0.35em 1em; margin-top: 0.3em; }
</style>

- **Max 3 fix passes in a Skeptic loop, 3 in a QA loop (hard cap)**: the conductor applies a maximum of **3 fix passes** in a Skeptic loop (Phase 6 and any ad-hoc Skeptic loop) and **3** in the Phase 6b QA loop. At the Skeptic cap, a cap blocker (an open Critical, or an open Major touching security-sensitive or irreversible work) escalates; otherwise one last fix pass, then ship with accepted debt. The round count is mechanically enforced by `hooks/enforce-skeptic-round-cap.py` (denies a 4th Skeptic spawn per unit until the operator's own typed message, after a deny, is just the word "grant", which lifts the cap for every unit for the rest of that session up to 6 rounds per unit; past 6, each "grant" reopens one more round) regardless of caller, when the spawn prompt's "Diff under review" line is present and unambiguous (fails open with no state written otherwise), and denies a spawn whose line does not lead with a stable unit key (`<KEY> | <diff>`, derived per Section 4.5) without charging a round; before persisting an allow, the hook also consults `enforce-skeptic-neutrality.py`, `enforce-tier.py`, `enforce-background-spawn.py`, and `enforce-orchestrator-singularity.py`'s own deny decision on the identical payload, but only when that sibling's registration on the Task/Agent matcher is positively confirmed against the settings files Claude Code would load - an unconfirmed registration or a sibling import/call failure falls back to charging the round exactly as before this consultation existed; in each of those fallback cases the counter can still advance on a spawn rejected at the PreToolUse boundary, not only on a completed review, so a cap reached when the latest spawn returned no completed review is not a cap exit: that spawn is resent once, uncharged, and escalates if it fails again, because unreviewed work never ships; known residual: a first pipe-separated path lacking a file-extension-shaped suffix (e.g. `LICENSE | a.py`) still passes the stable-key shape gate and becomes a wrong-but-stable key shared across units. The hook does not enforce Critical-never-ships.
- **2 re-route limit (per finding)**: same finding contested across 2+ rounds without resolution - the loop stops and takes the cap exit
- **Simple changes**: capped at **1 round** - a cap blocker escalates; other findings get one fix pass
- **Standard Elevated changes**: the 2-re-route rule applies
- **Single-review route**: findings fixed once; re-reviewed only after a Critical
- **Architect-plan review**: at most 2 rounds; then a cap blocker goes to the operator, else the plan is revised and built
- The primary agent tracks each finding by its text across all rounds

**Loop-context override (inside `/ds-implement-ticket` Phase 6):** the 2-re-route rule is replaced by a stricter contract - **1 re-raise of a Critical finding after a claimed fix** triggers convergence failure escalation immediately. Outside a named loop, the 2-re-route rule is unchanged.

**Prose-scoped re-check:** when the round's only unresolved finding is a `Blocking-minor:`-routed prose-only finding (stale code comment, doc-sync attestation, comment/count wording) and the fix diff has no code/test/behavior change, the next verification is narrowed to the changed prose lines plus a full end-to-end read of the enclosing comment block/section - not a full fresh round. The reviewer establishes the trigger itself by diffing the fix commit(s), never from engineer self-classification; any parsed/executed/byte-pinned hunk disqualifies the lever. The conductor names the mode and supplies the `sha1..sha2` fix range at spawn; sign-off carries a mandatory `Scope:` line. A code/test/behavior finding found during the narrower pass still escalates normally. Verification-cost lever only; severity tiers are unchanged.

**Round budget and value-per-round gate:** the 3-round Skeptic cap (2 on the single-review route and on plan reviews) decides when a loop must stop; the value-per-round gate decides whether round N+1 is worth spawning at all. Before spawning it, the conductor states one line of what shipped value that round buys (`[round-value: ...]`). If the honest answer is only "hardens infrastructure" or "improves a gate" with no behavior change reaching a user, defer the remaining findings to a follow-up instead. A unit whose sole output is enforcement must not block the change it enforces - ship behavior-changing units first, enforcement-only units in a later PR.

<div class="callout">
The 3-pass Skeptic cap (2 on the single-review route and on plan reviews) and the per-finding 2-re-route rule are separate ceilings. Either can end the loop first. Inside a persistence loop, convergence failure ends it even faster.
</div>

---

## The resolved issues preflight + findings_log

<style scoped>
  p { font-size: 0.77em; margin: 0.12em 0; }
  pre { font-size: 0.65em; padding: 0.28em 0.6em; line-height: 1.22; margin: 0.12em 0 0.28em 0; }
  .callout { font-size: 0.74em; padding: 0.28em 0.9em; margin-top: 0.2em; }
</style>

On round 2+, or any round answering a human or bot review, the primary agent adds a preflight list under its own heading, outside the brief paragraph, so the fresh Skeptic doesn't re-raise a prior finding as a new one:

```
The following findings were raised in prior rounds (fix since claimed) or
in a human or automated review (H<n>). Determine whether each is resolved:

[C1: Missing auth check on /admin endpoint]
[M1: No error handling on payment callback]
```

**Inside the persistence loop:** the preflight list is backed by `findings_log` - a structured in-context accumulator tracking every finding across all iterations (`id`, `description`, `severity`, `first_raised`, `status`, `re_raised`); the brief carries id and description only. When the Skeptic re-raises an addressed finding it uses `[PREV: <id>]` so the conductor can mechanically detect it and update `re_raised: true`.

**Auto-close rule:** an entry the Skeptic marks CLOSED closes that round; on sign-off (zero new findings), ALL remaining `status: open` or `status: addressed` entries close. The absence of re-raise is an implicit confirmation that all fixes were accepted.

<div class="callout">
Fresh context for independence. Preflight list for efficiency. findings_log for accountability across iterations.
</div>

---

## Four new Skeptic obligations (1/2)

<style scoped>
  .columns { gap: 1.2em; margin-bottom: 0.5em; }
  .columns .card { font-size: 0.82em; line-height: 1.4; padding: 0.9em 1.1em; }
  .columns .card strong { font-size: 1.05em; }
  .callout { font-size: 0.82em; padding: 0.5em 1em; margin-top: 0.4em; }
</style>

<div class="columns">
<div class="card">
<strong>Comment-discipline check</strong><br/>
Every comment the diff adds or changes, plus supplied PR or tracker text: a comment that restates the code, an added file or module header block, or review exhaust = <strong>Minor</strong>, naming the exact span.<br/><br/>
A missing comment is a finding only for an undocumented non-obvious constraint the diff introduces. Deleting a constraint comment that guards correctness or security is routed through the <code>Blocking-minor:</code> sign-off line.
</div>
<div class="card">
<strong>Regression test verification</strong><br/>
Before granting sign-off on any round where a Critical or Major behavior-defect finding was fixed: verify a regression test was added - a test that would have failed without the fix.<br/><br/>
Missing test without a documented exception = <strong>Minor</strong> finding.
</div>
</div>

<div class="callout">
These checks run alongside existing findings classification - not instead of it. Comment, regression, CI-wiring, and observability gates layered on top of Critical/Major/Minor.
</div>

---

## Four new Skeptic obligations (2/2)

<style scoped>
  .columns { gap: 1.2em; margin-bottom: 0.5em; }
  .columns .card { font-size: 0.82em; line-height: 1.4; padding: 0.9em 1.1em; }
  .columns .card strong { font-size: 1.05em; }
  .callout { font-size: 0.82em; padding: 0.5em 1em; margin-top: 0.6em; }
</style>

<div class="columns">
<div class="card">
<strong>Telemetry emit check</strong><br/>
At every instrumented boundary (engineer/skeptic/qa spawn): verify <code>.agentic/events.jsonl</code> received the matching <code>spawn_start</code>/<code>spawn_complete</code> events (or, for ad-hoc sessions, the hook-emitted <code>spawn_start</code>). <code>conductor_direct</code> is retired and its absence is not a finding.<br/><br/>
Missing emit = <strong>Minor</strong> (non-blocking; keeps <code>/ds-cost</code> dashboards accurate).
</div>
<div class="card">
<strong>New-test-CI-wiring check</strong><br/>
For each new test file in the diff: verify a matching reference exists in a CI workflow (an exact file reference, a covering glob, or an auto-discovering runner). The result is output-required via a fixed <code>Test-CI-wiring check:</code> sign-off line.<br/><br/>
No matching CI invocation = <strong>Minor</strong> finding - a test that never runs provides no regression protection.
</div>
</div>

<div class="callout">
All four obligations run alongside the standard Skeptic pass. Comment discipline keeps restatement and review exhaust out of the permanent record; regression tests close the fix loop; CI-wiring checks close the "silent dead test" gap; telemetry keeps cost and calibration dashboards accurate.
</div>

---

## Cognitive surrender check

<style scoped>
  .columns { gap: 1.2em; }
  .columns .card { font-size: 0.82em; line-height: 1.4; padding: 0.9em 1.1em; }
  .columns .card strong { font-size: 1.05em; }
  .callout { font-size: 0.82em; padding: 0.5em 1em; margin-top: 0.4em; }
</style>

<div class="columns">
<div class="card" style="border-left-color: #3ad99a;">
<strong>Cognitive offloading (good)</strong><br/>
Delegating mechanics to the agent - boilerplate, search, transformation. Judgment stays with the human and the Skeptic.
</div>
<div class="card" style="border-left-color: #ff5d73;">
<strong>Cognitive surrender (bad)</strong><br/>
Treating the LLM as System 3. A Skeptic that agrees with the Worker on every point with zero findings across two iterations is a rubber-stamp signal.
</div>
</div>

<div class="callout">
Cure: an <strong>audit-note Minor</strong> attesting the Skeptic re-read the diff end-to-end with independent attention. Documents what was checked, not what was wrong. Exempt from <code>/ds-implement-ticket</code> Phase 6 re-raise and convergence-failure detection - bookkeeping, not contested findings.
</div>

---

## Calibration layer (1/2)

<style scoped>
  ul { font-size: 0.84em; }
  ul li { margin: 0.15em 0; }
  p { font-size: 0.86em; margin: 0.25em 0; }
  .callout { font-size: 0.81em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

The audit-note Minor is the per-spawn defense against rubber-stamping. The **calibration layer** is the long-horizon backstop - it detects drift in aggregate over time without enlarging the per-spawn review surface.

- **Findings counters in `events.jsonl`** - every Skeptic **conductor-emitted** `spawn_complete` carries `findings_count`, `diff_lines`, `signed_off`, and `iteration` inside `data`. Conductor builds the merged JSON inline; subagents do not write to `.agentic/`. (A separate, deterministic hook-emitted `spawn_complete` variant also exists as of DS-160 - as of DS-178 it ALSO best-effort resolves these same calibration fields, plus `agent_source`/`unit_key`/`model`, directly from the completed subagent's own transcript and round-cap state - see the Events Log reference.)
- **5% sampled meta-Skeptic** - deterministic bucket from `hash(task_id+iteration) % 100 < 5`. Background fire-and-forget; conductor declares the unit complete without waiting. Meta-Skeptic returns text only; conductor parses and emits `meta_review_complete`.

<div class="callout">
Threat model: drift detection in a non-adversarial conductor relationship. Not a cheating-prevention mechanism - a compromised conductor can mis-emit. The target is operator self-deception over time, not adversarial spoofing.
</div>

---

## Calibration layer (2/2)

<style scoped>
  ul { font-size: 0.84em; }
  ul li { margin: 0.15em 0; }
  p { font-size: 0.86em; margin: 0.25em 0; }
  .callout { font-size: 0.81em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

- **Surfacing** - Critical/Major divergence on a sampled spawn surfaces as one inline `META-DIVERGENCE:` line. Original sign-off remains binding; the notice is advisory. Surfacing fires both in-session (Phase 6 turn boundaries) and at session start (catches async returns from prior sessions). The sweep paginates via `.meta-divergence-last-sweep` timestamp tracker.
- **Inspection CLI** - `ds-calibrate density` (findings per 100 diff-lines, excludes zero-diff rows) and `ds-calibrate divergence` (meta-Skeptic rubber-stamp rate). Warming-up line shown until 10 qualifying spawns observed.

<div class="callout">
Per-spawn: audit-note Minor attests the Skeptic re-read the diff end-to-end. Long-horizon: calibration layer catches aggregate drift across sessions. Two layers, two timescales.
</div>

---

<!-- _class: lead -->

# Fresh. Independent. Classified.

Every finding named. Every round tracked. Every escalation clean.

github.com/Space-Dinosaurs/DinoStack
