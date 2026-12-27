<!--
Purpose: Defines the Skeptic Protocol - the adversarial review loop that governs
         all Elevated-risk changes. Sections are referenced directly by conductors
         and spawn briefs; section numbers are stable identifiers.

Public API: Referenced by section number across the methodology. Key sections:
  Section 2 - Skeptic loop orchestration (conductor entry point)
  Section 4.5 - Global-context input set (required in every spawn brief)
  Section 5 - Re-route limits and convergence failure
  Section 6 - Findings classification (Critical/Major/Minor definitions)
  Section 7 - The Adversarial Brief Requirement (includes the Brief section
              slots subsection defining the three brief slots, and the
              Neutrality requirement subsection, independent of completeness)
  Section 8 - Adversarial brief templates (domain-specific)
  Section 9 - Review scope guidance for decomposed tasks
  Section 11 - Sign-off format and validation rules
  Section 12 - Elevated + Cleanup path (/simplify integration)
  Section 14 - Skeptic calibration and meta-review telemetry

Upstream deps: content/agents/skeptic.md (Skeptic agent identity),
               content/agents/engineer.md (Worker the Skeptic reviews),
               METHODOLOGY.md (risk classification, re-route limits, QA gate)

Downstream consumers: content/agents/skeptic.md (spawned with Section 4.5 block),
                      content/commands/ds-implement-ticket.md (Phase 6 Skeptic loop),
                      METHODOLOGY.md (imports loop semantics and re-route limits),
                      content/agents/architect.md (plan Skeptic references Section 8),
                      content/references/subagent-protocol.md (references Section 7),
                      content/references/agent-team.md (references Section 7's
                      Neutrality requirement and its Brief section slots for the
                      pre-implementation and post-implementation Skeptic-on-plan
                      spawn templates),
                      content/references/delegation-detail.md (points at Section 7's
                      Brief section slots from the Worker Preamble and Execution
                      Contract Template),
                      content/commands/ds-skeptic.md (Step 2 spawn template cites
                      Section 4.5, Section 7's Scope of the ban, and Section 7's
                      Brief section slots)

Failure modes: If this document goes stale, conductors construct incorrect spawn
               briefs (missing Global-context block), Skeptics apply wrong findings
               thresholds, and sign-off format validation fails. Section numbers
               are cross-referenced by string match - renumbering any section
               without a grep-and-replace sweep breaks all in-flight briefs.

Performance: N/A - methodology document consumed by LLMs at spawn time.
-->
# The Skeptic Protocol — Adversarial Review Methodology

## 0. Risk Assessment

Before starting any task, the main agent performs a brief risk assessment. The canonical tier definitions, the Elevated signal table, the Low/Trivial signals, the uncertainty rule, the letter-equals-spirit rule, mid-task reclassification, and the Low-risk self-check all live in `content/sections/04-risk-classification.md` and `content/sections/02-delegation.md` (Elevated signal table); the common-rationalizations table lives in `content/references/delegation-detail.md` §Common Rationalizations to Reject. Those sections are assembled into the METHODOLOGY.md / `/dinostack` skill embed - this Section 0 does not restate them. The outcome is one of three tiers: **Trivial**, **Low**, or **Elevated**, with an optional **Elevated + Cleanup** extension that adds a `/simplify` cleanup pass and narrow-scope second review for substantial implementations (see Section 12).

### Approach by risk level

| Level | Delegation | Review | Declaration |
|---|---|---|---|
| Trivial | Worktree-isolated `engineer` (no Skeptic, no brief file) | None | Silent |
| Low | Shippable edit: one worktree-isolated `engineer`; non-shippable work: conductor-direct | No Skeptic; the engineer checks its diff against the override's bounds | Silent |
| Elevated | Worker | Fresh independent Skeptic | Stated before starting |
| Elevated, single-review route | One worktree-isolated engineer; no architect or planner | One Skeptic pass; fixes re-reviewed only after a Critical | Stated before starting |
| Elevated + Cleanup (full route only) | Worker | Skeptic → `/simplify` → Skeptic (narrow) | Stated before starting |

### Declaration format

When classifying as Elevated, the main agent declares before acting:

```
Risk: Elevated - [specific signal]
Tier: 3 (role default)
Applying adversarial review.
```

---

## 1. Overview

The Skeptic Protocol is an adversarial review loop for multi-agent systems. A Worker implements; the primary agent spawns a fresh Skeptic to critique; if findings remain, the primary agent routes them to a new Worker. The primary agent drives the loop until a clean sign-off is achieved.

The core thesis: **the value of an adversarial reviewer is independence**. A reviewer who has already heard the implementer's justifications is no longer independent — they have been partially anchored to that framing. This is why the Skeptic is always a fresh invocation, never a continuation of a prior round. Workers cannot spawn subagents (platform constraint), so the primary agent is the sole orchestrator: it spawns Workers, spawns Skeptics, and routes findings between them. The Skeptic's independence is guaranteed by its fresh context — it sees only the output and the adversarial brief, never the Worker's reasoning process. Skeptic context freshness (never a continuation of a prior round) is independent of branch/PR identity - a fresh Skeptic reviewing round N still reviews the same open PR's branch; see `content/rules/conventions.md` §Git Workflow for the round-N git mechanic.

This pattern is applicable to any multi-agent system capable of invoking subagents or secondary model calls. The terminology used here is system-agnostic.

**Document hierarchy:** This is the canonical specification for The Skeptic Protocol's adversarial-loop mechanics (Section 2 onward). Risk classification itself is canonical in `content/sections/02-delegation.md` and `content/sections/04-risk-classification.md`, assembled into the METHODOLOGY.md / `/dinostack` skill embed; Section 0 above is a pointer to those sections, not an independent source. When Section 0's summary and the canonical sections diverge, the canonical sections govern.

---

## 2. The Core Loop

**Architecture note:** Workers cannot spawn subagents - the spawn (`Agent`) tool is available only to the main (primary) session agent. This means the Skeptic loop is orchestrated by the main agent, not the Worker. Workers implement and return; the main agent handles review.

### Step-by-step

0. **Assess risk.** If Low, delegate a shippable edit to one worktree-isolated `engineer` with no Skeptic. If Elevated, declare the risk signal and proceed with the loop below.

1. **Primary agent spawns Worker** (background, general-purpose) with:
   - The task description and all relevant context
   - The adversarial brief verbatim (see Section 7)

2. **Worker implements** the task fully and returns its output to the primary agent.

   **If the Worker returns NEEDS_CONTEXT or BLOCKED (Step 2 variants):**
   - `NEEDS_CONTEXT`: the Worker could not proceed because specific information is missing. The primary agent determines whether that context can be obtained (from the codebase, prior session context, or the user). If it can: re-spawn the Worker with the missing context provided. If it cannot: escalate to the human with the Worker's stated gap.
   - `BLOCKED`: the Worker hit a hard blocker requiring an architecture decision or human judgment. Escalate immediately to the human with the Worker's blocker description. Do not spawn a Skeptic on incomplete work.
   - `DONE_WITH_CONCERNS`: proceed with Skeptic review as normal. The Worker's stated concerns become additional context for the Skeptic - surface them in the spawn prompt alongside the adversarial brief.

3. **Primary agent spawns a fresh Skeptic** (background, using the `skeptic` agent at `content/agents/skeptic.md`) with:
   - The adversarial brief verbatim
   - The Worker's complete output (inline or as file paths)
   - The resolved issues preflight list (see Section 4)

   The agent file owns the classification rules, evaluation process, and sign-off format. The orchestrator's job is to supply the brief, the preflight list, and the artifact to review.

4. **Primary agent reads the Skeptic's findings.**
   - If no Critical or Major findings: sign-off is achieved.
     - If no Minor findings: report back.
     - If Minor findings are present: spawn a general-purpose agent (background) to apply them, passing the list of Minor findings and the relevant file paths. No follow-up Skeptic is required - Minors are by definition low-impact, and the Skeptic's classification already identified the issue. This applies regardless of file type; Minor-fix Workers are an intentional exception to the "modifies protocol or infrastructure files" Elevated signal. For Elevated + Cleanup tasks, run the Minor-fix agent before invoking `/simplify`. Wait for it to complete, then report back.
   - If Critical or Major findings remain: route them to a Worker.

5. **Primary agent spawns a new Worker** with:
   - The original task
   - The Skeptic's findings, verbatim, never a prescribed design
   - The prior Worker's output (for context)
   - The session context

6. **Worker addresses findings** — fixes each Critical or Major finding, or documents a specific reason why it is not a real problem — and returns the revised output.

7. **Primary agent updates the resolved issues preflight list** with each addressed finding's identifier and description.

8. **Primary agent spawns a NEW fresh Skeptic** — never a continuation of the prior Skeptic — with the revised output, the same adversarial brief, and the updated preflight list. **When the prior round's unresolved findings were all prose-only and the fix diff carries no code/test/behavior change (§Prose-scoped re-check),** the primary agent names the narrowed mode explicitly in the spawn prompt and supplies the fix commit range `sha1..sha2` (the pre-fix and post-fix SHAs) in addition to the standard inputs - Global-context field 6 (the branch diff) does not by itself convey this range. Otherwise, spawn the standard full-pass Skeptic.

9. **Repeat steps 4–8** until the Skeptic grants sign-off:
   > "No unresolved Critical or Major findings. Sign-off granted."

10. **QA gate check (conditional).** Two paths, depending on whether the diff matches UI-visible trigger patterns:

    - **UI-visible changes (concurrent path):** When QA trigger patterns match a UI-visible diff, spawn `qa-engineer` IN PARALLEL with the Skeptic in a single message (both background). Sign-off requires both to pass. If the Skeptic raises Critical/Major findings, enter the standard fix loop; QA re-runs after Skeptic sign-off is achieved. If QA fails after Skeptic sign-off, spawn a fix engineer and re-run QA only. See `content/references/qa-gate.md` §"QA gate flow (UI-visible - concurrent)" for the full concurrent QA spec.

    - **Non-UI changes (sequential path):** After sign-off is granted and any minor fixes are applied, check the QA gate condition (see METHODOLOGY.md §QA Gate). If the project has qa.md (resolved via `.agentic/qa.md` preferred, legacy `.claude/qa.md` fallback) with trigger patterns matching the diff, spawn `qa-engineer` before reporting back. QA failure routes back to an engineer for fixes, then re-runs QA.

    If no QA gate applies on either path, proceed directly to step 11.

11. **Primary agent reports back** with:
    - The final implementation
    - The full exchange log (round-by-round: findings, fixes, deferrals with reasoning)
    - The verbatim sign-off statement from the final Skeptic round
    - QA result (pass/fail) if the QA gate was triggered

---

## 3. State Management Rules

| Agent | Continuation rule | Rationale |
|---|---|---|
| Worker | New spawn each round — receives accumulated context via prompt | Cannot maintain context across invocations; the primary agent passes findings and prior output explicitly |
| Skeptic | Always a fresh invocation — never continued from a prior round | Needs adversarial independence; prior-round context anchors the reviewer |

**Violation of the Skeptic freshness rule degrades the protocol.** A Skeptic that has already heard the Worker's justifications will unconsciously apply lower scrutiny in subsequent rounds. Independence requires a clean context.

**Primary agent context accumulation:** The primary agent maintains the exchange log across rounds. When spawning each new Worker, it passes: the original task, the current Skeptic findings, the prior implementation output (or file paths to it), and the accumulated exchange log. Workers must not be expected to maintain state across invocations — the primary agent is the stateful coordinator.

**Worker output management:** For implementations producing large outputs, Workers should write results to files and return file paths rather than inline content. This keeps spawn prompts readable and auditable - a brief that embeds full implementation text is harder to review, increases copy-paste error risk when portions are excerpted for the Skeptic, and grows the exchange log past a useful size.

### Exchange log compression

The conductor maintains an exchange log across Skeptic rounds to enforce the 2-re-route escalation limit. In long-running sessions, this log can grow large. The conductor MAY compress the exchange log to preserve context space, provided the compressed format retains all metadata required for escalation correctness.

**Compression rules:**

1. **Always preserve in full:**
   - Round 1 (original plan + first Skeptic findings)
   - The most recent round
   - Any round containing a Critical finding that remains open

2. **Compress middle rounds** (rounds 2 through N-1, where N is the most recent round) into a single summary block:
   ```
   Rounds 2–{N-1} (compressed):
   - Rounds skipped: {count}
   - Findings raised and resolved: [{finding_id}, {finding_id}, ...]
   - Findings deferred: [{finding_id}: {rationale}, ...]
   - Round outcomes: [Round 2: sign-off, Round 3: findings remained, ...]
   ```

3. **Escalation metadata retention:** The compressed log MUST retain:
   - Every finding ID ever raised, its classification (Critical/Major/Minor), and its final resolution status
   - For each finding that was escalated or re-routed, the round number(s) in which it appeared
   - The total re-route count for each finding

4. **When to compress:** The conductor SHOULD apply compression after Round 3 sign-off, or earlier if the compressed log would exceed a single screenful or the preflight list can no longer fit in a single spawn prompt.

5. **Fresh Skeptic invariant:** Compression affects ONLY the conductor's internal exchange log. The Skeptic remains a fresh invocation for every round. The Skeptic never sees the compressed log — it receives only the current round's adversarial brief, preflight list, and artifact.

---

## 4. The Resolved Issues Preflight List

Before invoking each new Skeptic (rounds 2+, any round answering a human review, or any round while a PR with automated-reviewer threads is open), the primary agent adds this block under its own heading (`**Resolved issues preflight:**` or a `##` line), never inside the adversarial brief paragraph, where the neutrality hook reads a quoted review as a steer:

```
The following findings were raised in prior rounds, with a fix since claimed,
or in a human or automated review (H<n>). Determine for yourself whether each is now resolved; do not
raise one as a new finding without saying which prior finding it is.

[C1: <description of finding>]
[C2: <description of finding>]
[M1: <description of finding>]
[H1: "<human review comment, verbatim, line breaks collapsed to ' / '>"]
[H2: (bot: cursor) "<automated-reviewer thread comment, verbatim, line breaks collapsed to ' / '>"]
...
```

The preflight list exists so that a fresh Skeptic does not re-raise an already-addressed finding as a new Critical or Major item. It carries each prior finding's identifier and description and nothing more: whether a finding is actually resolved is the reviewer's own determination, made from the diff, never a fact the brief supplies. Re-raising a listed finding is legitimate whenever the diff does not resolve it, provided the Skeptic says which prior finding it is.

**Loop context extension:** When the Skeptic is invoked inside the `/ds-implement-ticket` persistence loop, the conductor draws the preflight list from the findings_log entries whose status is open or addressed, and passes each entry's id and description only - `status` is the conductor's own bookkeeping and stays out of the brief, exactly as the standard Section 4 bracket carries no disposition. The findings_log id field is used as the finding identifier for `[PREV: <id>]` tagging. The preflight list format is identical to the standard Section 4 format; the findings_log schema is the structured backing store.

### Automated-reviewer threads

When a PR is open, each review thread on it whose first comment is authored by an automated reviewer (Bugbot and similar: GraphQL author `__typename == "Bot"`; its login carries no `[bot]` suffix) is also an `H<n>` entry: that comment verbatim, tagged with its author's login as above. List every such thread, open or resolved by a claimed fix; GitHub's resolved flag is not the reviewer's determination, and step 13's resolution rule applies unchanged. A thread the conductor or operator declines (false positive or out of scope) is omitted, and the decline is recorded as a reply on that thread stating the reason. Fetch the threads with:

```
gh api graphql -f owner=<owner> -f repo=<repo> -F pr=<number> -f query='query($owner:String!,$repo:String!,$pr:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$pr){reviewThreads(first:100){nodes{id isResolved comments(first:50){nodes{author{login __typename} body path}}}}}}}'
```

---

## 4.5. Global-Context Input Set

Every Skeptic spawn prompt MUST include the following block in this order, after the adversarial brief and before the artifact under review:

```
## Global-context inputs

1. Architect plan: <absolute path to plan.md, OR "n/a - <enumerated reason>">
2. Brief / Plan tier artifact: <absolute path, OR "n/a - <enumerated reason>">
3. qa_criteria block (verbatim YAML, OR "n/a - <enumerated reason>")
4. Per-consumer impact table (verbatim, OR "n/a - <enumerated reason>")
5. Related files (list of absolute paths the diff touches OR is logically coupled to; for a diff that changes existing behavior, plus each pre-existing touched file's base-branch ref `origin/<base>:<path>`, labeled existing behavior)
6. Diff under review: <KEY per §Stable unit key contract, identical every round of this unit's review> | <git diff command OR file paths>
7. Conductor spawn brief (claim-bearing text only): <the conductor-composed sentences that assert a value, path, count, or rationale - excluding the pasted execution-contract boilerplate, .agentic/context.md content, and SESSION_KEY line - a sentence narrating the conductor's own process (e.g. "I told the engineer...", "the conductor relayed...") is itself a claim: tag it [per conductor, unverified] or omit it if not load-bearing>, OR n/a - <reason>
```

**Field 5 base-branch refs.** Each ref is listed, never pasted, and read with `git show origin/<base>:<path>`: it is the existing behavior the diff must preserve or deliberately change. The Skeptic checks the diff's behavior against that reference, not only against the plan. A file the diff creates has no base ref.

### Stable unit key contract (field 6)

`hooks/enforce-skeptic-round-cap.py` keys its per-unit round counter on the KEY that field 6 MUST lead with: `6. Diff under review: <KEY> | <diff command or file paths>` (file paths on a pre-implementation review), e.g. `DS-180 | git diff origin/main...fix/ds-180-round-cap-key`. The hook denies a present field 6 that carries no valid KEY. That deny writes no round state, so the retry with a KEY starts at the true round count. An absent or ambiguous field 6 fails open.

**Deriving KEY.** The rule is mechanical so that two conductors derive the same KEY for one unit.

- **BASE:** `$LOOP_KEY` inside `/ds-implement-ticket`. Elsewhere, the ticket id passed through `$LOOP_KEY`'s sanitizer (`ae_sanitize` in `bin/ds-ticket-setup`, which `/ds-implement-ticket`'s Resume check runs: every character outside `A-Za-z0-9._-` becomes `-`). With no ticket, the name of the unit's own feature branch through the same sanitizer, never the base branch it merges into; if that branch does not exist yet, use the name it will be created under. Naming it does not require creating it.
- **KEY** is BASE plus the review kind's suffix:

| Review kind | KEY |
|---|---|
| Whole-change diff (single-unit, integration, Phase 6, QA-fix) | BASE |
| One unit of a multi-unit ticket | BASE`-u-<unit_slug>` |
| Architect-plan review | BASE`-plan` |
| Single-review route's Phase 6 review | BASE`-single` |
| Brief review | BASE`-brief` |
| Assembled-Plan pass | BASE`-assembled-plan` (per-unit overflow pass: BASE`-assembled-plan-u-<unit_slug>`) |
| Meta-Skeptic | the reviewed spawn's KEY plus `-meta` |
| `/ds-ticket-triage` | the triage artifact's filename stem |
| `/ds-init-project` | `init-project-<run id>-e<N>`: run id is 4 hex characters minted once at the start of the run, N the `edit` iteration (0 first) |
| `/ds-wrap` (only when spawned as `skeptic`; the command specifies a general-purpose spawn, which the hook does not gate) | `wrap-<run id>` (4 hex characters minted once per run), plus `-memory` for the memory-curation review |
| Document work (`content/references/worktree-lifecycle.md` §Document work) | `doc-<id>`: 4 hex characters minted once at classification |

- If the composed KEY ends in `.` plus 1-5 letters or digits, append `-review`: the hook reads such an ending as a file extension.
- Inside `/ds-implement-ticket`, `$UNIT_KEY` is this KEY for the review at hand: BASE for a whole-change review, BASE`-u-${unit_slug}` for a per-unit review, BASE`-single` for the single-review route's Phase 6.

Use the identical KEY on every round of one unit's review - never append a round number, a "rework" suffix, or a commit SHA, and never substitute a rolling `base..head` range for it. A KEY may contain only letters, digits, `.`, `_`, `-`, `/`, or `#`, with no whitespace and no `..`; the hook rejects anything else, so a shell-piped diff command (`git diff a1b2c3d..e4f5a6b | head -200`) or two pipe-separated file paths are never read as a KEY.

**Counter lifecycle.** Every spawn with the same KEY shares one counter. A re-spawn that is not a new review round (format re-invocation, Step-0 BLOCKED, resume) is still charged unless its `What to review:` body is byte-identical to the last allowed round's, in which case the hook reuses that round's decision. A reworked ticket keeps its keys and continues their counters: a review kind the prior attempt took to the cap needs an operator grant on its next round.

Known residual: a first path with no extension-shaped suffix (e.g. `LICENSE | a.py`) is accepted as a KEY and shared with any other unit whose first path is identical.

### Set-shaped claim discipline

When composing field 4 (per-consumer impact table) and field 5 (related files), or any adversarial-brief prose that enumerates a set (a file list, a count of instances or call sites, a "related files" enumeration), present the enumeration as navigational context, never as a proven result. State the search method or property a reviewer can use to verify the set, not the claimed enumeration as settled fact - the Skeptic independently re-derives any set-shaped claim before relying on it (see `content/agents/skeptic.md` §Rules and Step 7).

On a pre-implementation review (e.g. Skeptic-on-plan, Skeptic-on-Brief), field 6 leads with the review's KEY (§Stable unit key contract above, with the `-plan` or `-brief` suffix) followed by " | " and the paths the plan proposes to modify, since no diff exists yet.

**Rejected design (signed rationale, recorded as a remark):** field 7's value is required to carry the claim-bearing text itself, not a pointer to it - a path-to-persisted-brief-file form was rejected because a worktree-isolated Skeptic cannot resolve primary-checkout paths.

Fields 4 and 5 are conductor/architect-supplied navigational context, not verified evidence - the Skeptic independently re-derives any set-shaped claim before relying on it (see §Set-shaped claim discipline above).

**Neutrality:** field 7 carries provenance-tagged factual claims only - never a conductor hypothesis, suspicion, or attention-steer. See Section 7 "Neutrality requirement (independent of completeness)" below for the Skeptic-specific elaboration, the completeness/neutrality distinction, and worked examples - the full statement of the general rule lives at `content/references/subagent-protocol.md` §11 "Spawn-brief provenance".

### Enumerated `n/a` rationale set

A bare `n/a` is invalid - every `n/a` value MUST carry a specific reason in the shape `n/a - <reason>`. The strings below are the canonical, preferred wording for their recurring situations and MUST be used verbatim when one applies. This list is not exhaustive: a situation none of them covers may supply its own `n/a - <reason>` string, provided the reason is specific and truthful for the unit under review (see Step 0 check 2 below for how this is assessed).

- `n/a - Trivial direct edit`
- `n/a - permission-blocked carve-out`
- `n/a - Brief tier (per-consumer lives in architect plan path above)` (per-consumer table only, on Skeptic-on-Brief)
- `n/a - non-shared-utility surface (importer count below 5 threshold)` (per-consumer table only)
- `n/a - architect plan deferred to Plan-tier second pass` (Brief field only)
- `n/a - Skeptic-on-Brief (Brief is the artifact under review)` (Brief field only)
- `n/a - Skeptic-on-plan (Brief authoring gated on this sign-off)` (Brief field only)
- `n/a - single Elevated unit (no Brief required by the promotion gate)` (Brief field only)
- `n/a - architect skipped (judgment-based: well-understood, self-contained change)` (architect plan field only; see `content/references/agent-team.md`)
- `n/a - architect skipped (mechanical: simple/targeted-unit metric)` (architect plan field only; see `content/sections/04-risk-classification.md` §Simple/targeted unit (mechanical metric))
- `n/a - assembled Plan review (per-unit plans listed inline)` (architect plan field only, on Plan-tier second-pass)
- `n/a - single-review route (no architect plan)` (architect plan field only)
- `n/a - single-review route (acceptance text is the criteria)` (qa_criteria field only)
- `n/a - Worker was self-directed with no conductor-composed brief text beyond a ticket ID reference` (field 7 only)
- `n/a - internal scaffolding artifact (no conductor claim-bearing brief text distinct from the artifact itself)` (field 7 only)

**Why this is open rather than closed:** the set above was previously treated as exhaustive. Four legitimate situations were discovered in two days, each while fixing the one before it (Skeptic-on-plan; single Elevated unit; mechanical architect skip; judgment-based architect skip). Completeness by enumeration does not hold for an evolving methodology with this many valid spawn shapes - a closed vocabulary guarantees a fifth instance. Do not re-close this list by reverting to string-membership checking; assess rationales on the merits instead (Step 0 check 2).

### Review-environment freshness precondition

A Skeptic comparing a PR against a base branch MUST work from a live, synchronized git state - never a stale local checkout whose `main` may lag the remote or reflect files from unrelated branches. Two failure modes to prevent: (1) a reviewer that sees fewer files than the live PR (stale local tree) raises "X is missing" when X was added in a commit the reviewer cannot see; (2) a reviewer that diffs against `FETCH_HEAD` or a stale symbolic ref picks up files from other in-flight PRs, producing spurious "was reverted" or "renamed back" findings.

**Required approach:** Use `gh pr diff <n>` or `gh pr view <n> --json files,headRefName,baseRefName` to obtain the canonical PR diff. If using local git, run `git fetch origin <base> <head>` first and diff fully-qualified remote refs (`origin/<base>..origin/<head>`) - never `main..HEAD` or `FETCH_HEAD` unless you have just fetched and confirmed the ref resolves to the expected commit.

**Commit-SHA attestation (when reviewing a PR against a base branch):** When the Skeptic is reviewing a PR diff - not an inline/non-PR worktree diff - it MUST state the head commit SHA and base commit SHA it reviewed. Unified format: `Reviewed: <base-sha>..<head-sha> - ` followed by the Section 11 `Reviewed:` slots. The conductor confirms these match the live PR before acting on the findings. A Skeptic output that omits the SHA range on a PR review is treated as unverified and the conductor re-spawns with explicit instructions to include it. For inline/non-PR reviews (the common `/ds-implement-ticket` worktree case), the Section 11 `Reviewed:` form is used; the Skeptic MAY optionally include the commit SHA(s) under review.

### Skeptic Step 0 - Input validation (BLOCKED on incomplete inputs)

Before reading any artifact or producing any findings, the Skeptic verifies the Global-context input set is complete and well-formed:

1. All 7 fields are present.
2. Every `n/a` value carries a specific reason after the `n/a - ` prefix. The Skeptic BLOCKS when a value is a bare `n/a`, has an empty or vacuous rationale (e.g. `n/a - not applicable`), or states a rationale that is factually false for the unit under review (e.g. citing "Trivial direct edit" on an Elevated unit, or citing a skip path that did not occur). A truthful, specific rationale that is NOT one of the enumerated strings above is valid and must NOT be BLOCKED on that basis alone - the enumerated set is canonical preferred wording for recurring situations, not an exhaustive whitelist.

When the diff under review amends this section itself - the enumerated `n/a` rationale set, the Step 0 checks, or any other Section 4.5 validation rule - the Skeptic validates every field against the branch's own copy of this section, not the copy installed in its own environment. The trigger is "this diff changes how Section 4.5 validates", not the narrower "this diff edits an enumerated string": a PR that rewrites a Step 0 check without touching the enum is validated against the branch copy for the same reason.

If either check fails, the Skeptic returns immediately with:

```
BLOCKED - Global-context input set incomplete: <missing or invalid fields listed>
```

No review content follows the BLOCKED line. The Skeptic does NOT produce findings, a "Reviewed:" line, or a sign-off.

**Falsity discovered after Step 0.** Step 0's checks run at spawn-brief validation time, before any artifact is read. If a rationale passes Step 0 and the Skeptic later discovers, from the diff or the plan, that it was factually false for the unit under review, the disposition is a **finding, never a retroactive BLOCKED** - BLOCKED carries no findings and would discard review work already completed. Complete the review, then raise it: **Major** by default, and **Critical** when the false rationale caused a required artifact to go unread (e.g. field 1 carried `n/a` so the architect plan was never read, making the step-3 API/interface compliance check unperformable - that check is then not merely failed but unattempted). Withhold sign-off, and in the resolution list name the field's true value. State explicitly in the finding that the defect lives in the **spawn prompt, not the diff** - routing it to an engineer cannot resolve it.

**BLOCKED return semantics for the conductor:**

- the ticket's own `loop-state-<LOOP_KEY>.json` (legacy: `loop-state.json`) has its `last_phase_action` set to `skeptic_blocked_input`.
- Resume re-spawns the Skeptic with corrected inputs; iteration counter does NOT advance.
- Step-0 BLOCKED is conductor-fault, not engineer-fault. Does NOT count toward the 3-fix-pass re-route cap (Section 5). Consumes a separate counter capped at 3, tracked in a per-unit-slug counter file.
- The CONDUCTOR fixes the spawn brief, NOT the Engineer.

**Per-unit-slug counter files (Q-C=C1):**

The conductor tracks Step-0 BLOCKED returns per spawn target using counter files at `.agentic/.spawn-block-counter-<unit_slug>`. For single-unit spawns, `unit_slug` is `single`. Each BLOCKED return increments the counter. After 3 BLOCKED returns on the same target, the conductor escalates to the human operator and does NOT retry.

Cleanup: after Phase 6 loop terminates with sign-off, run `rm -f .agentic/.spawn-block-counter-*` to clear all counter files for the session.

### Plan-tier second-pass overflow fallback

When the combined Global-context input set for a Plan-tier second-pass Skeptic exceeds 60K input tokens, the conductor switches to per-unit second-pass mode: one Skeptic per unit (each with that unit's Global-context subset, field 6 keyed BASE`-assembled-plan-u-<unit_slug>`) plus one lightweight integration Skeptic receiving the combined findings list only (not the full Global-context). Documented in `content/references/planning-artifacts.md` §Gate semantics. The 60K limit is a prompt-assembly threshold for review focus, not a model context constraint; it applies regardless of the underlying model's window size, because adversarial review signal degrades as the assembled prompt grows.

### Supplemental-context block for multi-dimensional supplemental reviewers

`security-auditor` and `perf-analyst` in the multi-dimensional fan-out (`multi-dimensional` skeptic_strategy, see Section 13) receive a **Supplemental-context** block instead of the Global-context input set. This block uses a different heading (`## Supplemental context`) and is informational only - Step 0 BLOCKED enforcement does NOT apply.

```
## Supplemental context (informational, NOT Step-0 enforced)

- Architect plan: <absolute path>
- Brief / Plan tier artifact: <absolute path or omitted>
- qa_criteria block: <verbatim YAML or omitted>
- Per-consumer impact table: <verbatim or omitted>
- Related files: <list>
- Diff under review: <STABLE-UNIT-KEY> | <as today>
```

Fields may be omitted without triggering any block. The `n/a` enum does not apply. See `content/agents/security-auditor.md` and `content/agents/perf-analyst.md` for the Reading-your-spawn-prompt item enumerating this block.

**Heading distinction:** `## Global-context inputs` is the correctness-Skeptic heading (Step-0 enforced). `## Supplemental context` is the supplemental-reviewer heading (no enforcement). These headings are lexically distinct by design; a future reviewer class that requires a third contract receives its own heading rather than reusing either existing one.

### `visual_conformance` enforcement (auto-Critical rule)

When reviewing a Brief or architect plan whose unit is UI-visible AND the ticket text contains an "Expected Result" block, a "Visual spec" block, or an equivalent enumeration of visible properties (colors, positions, copy, typography, element presence), the Skeptic raises a **Critical** finding if `qa_criteria.scenarios[]` does not contain at least one scenario with `method: visual_conformance`, a verbatim `source_quote`, and at least one `expected_visual_claims[]` entry. Individual claims marked `advisory: true` are opted out of auto-fail and auto-Critical enforcement but remain auditable in the review surface. This rule does NOT fire when `qa_skip` is set to one of the 5 valid enum values. The canonical statement of the schema, field rules, and trigger predicate lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### `accessibility` enforcement (auto-Critical rule)

When reviewing a Brief or architect plan whose unit is UI-visible AND the unit is Elevated AND `qa_skip == null`, the Skeptic raises a **Critical** finding if `qa_criteria.scenarios[]` does not contain at least one scenario with `method: accessibility`. `wcag_level` defaults to `AA` - no additional field is required when targeting AA. This rule does NOT fire when `qa_skip` is set to one of the 5 valid enum values. When both `wcag_level` and `axe_tags` are explicitly set on the same scenario, the Skeptic raises a **Minor** finding (redundant declaration - explicit `axe_tags` wins at runtime; remove `wcag_level` or `axe_tags` to eliminate the redundancy). The canonical statement of the schema, field rules, and trigger predicate lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### `perceptual_diff` enforcement (auto-Major rule)

When reviewing a Brief or architect plan where `.agentic/config.json` has `perceptual_diff_enabled: true` AND the unit is UI-visible AND the ticket text contains a visual spec (Expected Result block, design mockup reference, explicit "matches design" criterion), the Skeptic raises a **Major** finding if `qa_criteria.scenarios[]` does not contain at least one scenario with `method: perceptual_diff`. This rule is opt-in: when `perceptual_diff_enabled` is absent or `false`, this rule does NOT fire. The canonical statement of the schema, field rules, and trigger predicate lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### `viewport` enforcement (auto-Major rule, Skeptic judgment)

When reviewing a Brief or architect plan whose unit is clearly responsive - mobile breakpoint changes, new Tailwind responsive prefixes touching layout, explicit "works on mobile" or "responsive" success criterion - the Skeptic raises a **Major** finding if `qa_criteria.viewport` is absent, null, or `[desktop]`-only. This is a **Skeptic judgment call, not a regex**: the Skeptic reads the ticket text and architect plan holistically and raises the finding only when the work is clearly responsive. Trying to mechanize this with keyword matching produces false positives (prose words like "automobile" or "Markdown" containing responsive-prefix patterns) and misses synonyms ("phone layout", "small screens", "narrow viewport"). The canonical statement of the schema and viewport canonical sizes lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### `theme` enforcement (auto-Major rule)

When reviewing a Brief or architect plan where `.agentic/config.json` has `theme_aware: true` AND a scenario's method is `visual_conformance`, `accessibility`, or `motion` AND the `theme` field is absent on that scenario, the Skeptic raises a **Major** finding. This rule is opt-in: when `theme_aware` is absent or `false`, this rule does NOT fire. When `theme` is present on any scenario whose method is NOT in `{visual_conformance, accessibility, motion}` (i.e., `perceptual_diff`, `browser`, `api`, or `runtime-required`), the Skeptic raises a **Critical** finding - `theme` is restricted to these three methods only. Valid `theme` values are `light`, `dark`, and `both`; any other value is a Major finding. The canonical statement of the schema, field rules, and trigger predicate lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### `story_id` enforcement (auto-Critical for compatibility)

When reviewing a Brief or architect plan where any scenario has `story_id` set AND that scenario's method is NOT `visual_conformance` or `accessibility` (i.e., the method is `perceptual_diff`, `browser`, `api`, or `runtime-required`), the Skeptic raises a **Critical** finding regardless of config state. Rationale: `perceptual_diff` would have ambiguous baseline-path semantics when the story render and live-app render differ; `api` and `runtime-required` have no browser surface; `browser` interaction flows do not compose with Storybook's isolated component render. `story_id` on a config-disabled project (`storybook_enabled: false` or absent) while using a compatible method (`visual_conformance` or `accessibility`) is NOT a plan-time finding - the runtime gate (INCONCLUSIVE with operator message) handles that case. The canonical statement of the schema, field rules, and trigger predicate lives in `content/references/planning-artifacts.md` (Field guidance, QA criteria entry) - this section mirrors only enough to ensure a Skeptic reviewer cannot miss the rule.

### FE-discipline findings (auto-apply on FE diffs)

**Trigger:** the diff touches one or more files matching
`**/*.{tsx,jsx,vue,svelte,astro,css,scss,html,mdx}` AND the file is NOT in the
exclusion set: `content/**`, `docs/**/*.{mdx,html}`,
`**/docs/**/*.{mdx,html}`, `**/*.stories.{tsx,jsx,ts,js}`,
`**/*.test.{tsx,jsx,ts,js}`, `**/*.spec.{tsx,jsx,ts,js}`.

When the trigger fires, the Skeptic applies the findings table below. Every
finding MUST cite (a) the file:line and (b) the matching section in
`content/references/frontend-discipline.md`. Findings missing either citation
are invalid.

| Finding ID | Severity | Trigger condition |
|---|---|---|
| `semantic-html-misuse` | Major | non-semantic element used where a native semantic element exists (e.g., `div onClick` instead of `button`) |
| `aria-needs-no-aria` | Major | ARIA attribute that only repeats the element's native role or visible text (e.g., `<button role="button">`); ARIA that supplies a missing name is not this finding |
| `missing-focus-management` | Major | modal/drawer/popover-style component lacks focus trap or focus restore to trigger |
| `hardcoded-token-instead-of-design-token` | Major | hardcoded color/spacing/font value in a codebase where a token system is detected (heuristics in `content/references/frontend-discipline.md` §6); the finding MUST cite which heuristic triggered detection |
| `missing-keyboard-support` | Major | element with `onClick` handler is not a native interactive element and lacks both `onKeyDown` handler and `tabIndex` |
| `motion-not-reduced-motion-aware` | Major | CSS animation or transition present without a `prefers-reduced-motion: reduce` media query guard |
| `outline-none-without-replacement` | Major | `outline: none` or `outline: 0` applied without a `:focus-visible` replacement focus indicator |
| `missing-responsive-class` | Minor | fixed-width or single-breakpoint sizing on a surface that is otherwise responsive (often intentional on desktop-only surfaces; Skeptic judgment required) |

### motion enforcement (auto-Major)

**Trigger:** `.agentic/config.json` has `motion_aware: true` AND the unit is UI-visible AND risk is Elevated AND `qa_skip == null` AND no scenario with `method: motion` is present in `qa_criteria.scenarios`.

When all trigger conditions hold, the Skeptic raises a **Major** finding. Rationale: a motion-aware project has declared that reduced-motion behavior is a testable concern; omitting a `motion` scenario from an Elevated UI-visible change leaves the `prefers-reduced-motion: reduce` path unverified. The finding must cite `content/references/frontend-discipline.md` §5 (Reduced motion).

This rule is opt-in: when `motion_aware` is absent or `false`, this rule does NOT fire. When the unit is not UI-visible (e.g., `qa_skip: pure-backend-library`), this rule does NOT fire.

Note: P2 motion scenarios do not support `story_id`; see `content/references/planning-artifacts.md` per-method table.

---

## 5. Escalation Protocol

If the same finding is contested for **2 or more re-routes** without resolution, the primary agent must stop re-routing it and take the cap exit (`content/sections/05-qa-gate.md` §Re-route limits). The cap exit wins: raising a finding twice decides when the loop stops, never who decides. A cap blocker goes to the human operator with:

```
Unresolved after N re-routes. Contested finding: [exact finding text].
Worker position: [Worker's documented reasoning for deferral].
Skeptic position: [Skeptic's repeated objection].
Human decision needed.
```

The primary agent tracks contested findings across rounds. After 2 re-routes on the same finding without resolution, it stops routing and takes the cap exit. This prevents infinite loops on genuinely ambiguous findings.

**Re-route counter:** The primary agent tracks each finding by its text across all rounds. If the same finding appears in 2 or more Skeptic responses without the Worker resolving it (regardless of whether the rounds are consecutive), the re-route limit is met and the finding takes the cap exit. Use the finding's text as the identifier.

### Complexity-based round limit

The number of permitted Skeptic rounds scales with task complexity:

- **Simple/targeted changes** - a unit that meets the simple/targeted-unit mechanical metric (`content/sections/04-risk-classification.md` §Simple/targeted unit (mechanical metric)): Skeptic loop is capped at **1 round**. This overrides the 2-re-route rule above for this category. The Skeptic still runs at least once - this lever caps loop depth, it does not skip review. After round 1 a cap blocker (`content/sections/05-qa-gate.md` §Re-route limits) escalates to the human. Otherwise one fix pass covers the clear findings, the rest ship as accepted debt under the PR's `## Limits we accept`, and there is no re-review.
- **Standard Elevated changes**: the 2-re-route rule above applies - if the same finding appears in 2 or more Skeptic responses without resolution, take the cap exit.
- **Single-review route** (`content/sections/04-risk-classification.md` §Elevated routes): at most 2 rounds. If a round has no open Critical, one engineer fix pass covers every open finding except deferred Minors, then the loop exits clean with no re-review. If round 1 has a Critical, one fix pass, then round 2. A Critical still open after round 2 escalates (`cap_reached`). On this route this rule replaces the simple/targeted 1-round cap.
- **Architect-plan review** (KEY `-plan`): at most 2 rounds. Never a round 3. An open cap blocker (`content/sections/05-qa-gate.md` §Re-route limits) goes to the operator as one `## Operator decisions` item tagged `[stop: ratify - plan-review cap]`, and the answer stands in for the sign-off. With none, revise the plan for the open findings and build it without asking; code review and QA are the check, and this exit stands in for the sign-off.

**Uncertainty rule for categorization:** The simple/targeted-unit metric is computed mechanically from the actual diff, not estimated. If the unit fails any clause of the metric - touches more than 1 file (or more than 1 file plus its colocated test/snapshot), exceeds 40 changed lines, or matches any of the 5 Mandatory Tier-3 escalation signal categories - apply the standard Elevated round limit (the 2-re-route rule). "Looks simple" is not a sufficient basis for the simple/targeted category; the metric's clauses are the only basis.

**Loop contract override:** When operating inside the `/ds-implement-ticket` persistence loop (Phase 6), the loop contract overrides this rule. One re-raise after a claimed fix (convergence failure as defined in the loop contract) is sufficient to end the loop and take the cap exit. The loop already consumes iteration budget on each fix pass; requiring a second re-raise would waste an additional pass on a finding the Engineer has already failed to address. Outside the loop context (ad-hoc Skeptic re-routes not inside a named loop), the 2-re-route rule applies unchanged.

### Round budget and value-per-round gate

**Why this exists.** A single session spent ~10 hours and ~15 Skeptic rounds on a 6-unit change. Seven of those rounds went to ONE unit whose entire output was an enforcement gate that shipped zero user-visible behavior change, and it blocked the three units that carried the actual value. Every finding, including Minors, got its own full engineer+Skeptic cycle. The conductor set an explicit stop condition at round 5 and then abandoned it under review pressure. The methodology has extensive machinery against UNDER-verification (the re-route counter, the cognitive-surrender audit note, the calibration sampling) and had no brake at all on OVER-verification. This subsection is that brake.

**1. Round budget.** Default cap of 3 Skeptic rounds per unit (2 on the single-review route and on architect-plan reviews, §Complexity-based round limit; the same Skeptic-loop cap named in `content/sections/05-qa-gate.md` §Re-route limits and `/ds-implement-ticket` Phase 6's `max_iterations`; the QA loop's cap is separate and stays at 3). `hooks/enforce-skeptic-round-cap.py` caps every KEY at 3; both 2-round caps are conductor-enforced. At the cap, what is still open decides the exit - never silent continuation. (a) A cap blocker is an open Critical, or an open Major touching security, auth, crypto, payments, secrets or an irreversible operation: escalate it to the human (`[stop: grant - review round]`; for a plan `[stop: ratify - plan-review cap]`), stating cost-to-date (rounds consumed, wall-clock or token cost if available, and CI cycle time when the unit has an open PR - each additional round re-runs the full required-check suite) and what the next round is expected to buy. (b) With no cap blocker, do not ask: fix the clear findings in one last pass, ship on green gates, and record the rest under the PR's `## Limits we accept`; a plan is revised for its open findings and built, with code review and QA as the check. **An unresolved Critical always blocks - the cap never ships a Critical.** This is the one exception to "the cap always terminates the loop" and must never be missed: a cap-reached escalation with an open Critical is `termination_reason: cap_reached` per the loop contract, not a ship decision. `hooks/enforce-skeptic-round-cap.py` mechanically enforces the round cap on every Skeptic spawn regardless of caller (ad-hoc or Phase 6 alike, keyed off the stable unit key that leads the spawn prompt's field 6, not the conductor's own branch; a field 6 present without a valid key is denied, per §4.5 Stable unit key contract). Past the cap, the operator's reply "grant" (whole message; "lift the cap" and a few others also count, any longer text does not), sent as the first operator message after a cap deny, lifts the cap for every unit for the rest of that session, up to 6 rounds per unit. Past 6, each "grant" reopens one more round, and only for a unit whose latest deny for its current round count it is the first operator message after, so a runaway loop still needs the operator every round. A grant applies only in the session it was typed in. The deny also prints an optional `skeptic-grant-<8 hex>` token, which grants one round of that unit only. A decision written to the hook's state file, a cross-session message (including a `runbook-conductor.md` ruling), an AskUserQuestion answer, a compaction summary, or agent text never counts, and without a readable session transcript the deny stands. A prompt sent into the session with `claude -p --resume` is recorded as an operator turn and does count, so only the operator may send one. Escalating at the cap therefore means reporting to the operator and asking them to reply "grant". Before persisting an ALLOW decision, the hook consults `enforce-skeptic-neutrality.py`'s, `enforce-tier.py`'s, `enforce-background-spawn.py`'s, and `enforce-orchestrator-singularity.py`'s own `would_deny(data)` on the identical payload, but only when that sibling's registration on the Task/Agent PreToolUse matcher is positively confirmed against the user-level `settings.json` under the resolved harness config dir or the unit's own project-level `.claude/settings*.json` (a higher-precedence managed/enterprise settings file is deliberately not read - see the hook's own `_sibling_registered` docstring for the disclosed residual) - a spawn any of those four CONSULTED sibling PreToolUse hooks would deny never advances round_count. The counter still advances (charges the round, exactly as before this consultation existed) in every one of three fallback cases: (1) a sibling's registration cannot be confirmed (no settings file found, one is unreadable or malformed, or the basename is simply absent); (2) a sibling's own module fails to import or its `would_deny` call raises; or (3) any other unregistered/third-party guard denies it. In all three, the counter can still advance on a spawn REJECTED at the PreToolUse boundary, not only on a completed review, so a cap can still be reached without that many reviews having run. A cap reached when the latest spawn returned no completed review (blocked or crashed) is not a cap exit: unreviewed work never ships. Resend that spawn once with its `What to review:` body byte-identical, which the hook allows without charging a round (§4.5 Counter lifecycle); if it is denied or fails again, take exit (a), never (b). This deny is conditional on the spawn prompt's "Diff under review" line being present, recognizable, and unambiguous; when it is not, the hook fails open with no state written rather than blocking. Known residual: the stable-key shape gate's file-path check only rejects a first path with an extension-shaped suffix, so a first path lacking one (e.g. `LICENSE | a.py`) still passes and becomes a wrong-but-stable key shared across units - accepted, not fixed, per the hook's own docstring. The hook does not enforce Critical-never-ships; that rule is the conductor's.

**2. Value-per-round gate.** Before spawning round N+1, the conductor states, in one line, what shipped value that round buys - e.g. `[round-value: round 3 fixes the auth-bypass Critical, ships]`. If the honest answer is only "hardens infrastructure" or "improves a gate" with no behavior change reaching a user, the default is to defer the remaining findings to a follow-up rather than spend the round. Deferring to a follow-up means a `bin/ds-defer` entry plus a line in the end-of-run candidate list, never an unconfirmed ticket (`content/references/delegation-detail.md` §Follow-up Ticket Creation Discipline). This gate applies per round, independent of whether the 3-round cap has been reached - a unit can be argued out of round 2 on value grounds alone.

**3. Infrastructure-after-value ordering.** A unit whose sole output is enforcement (a gate, a pin, a spec test, a CI check with no accompanying behavior change) must NOT block the change it enforces. Ship the behavior-changing units first; enforcement follows in a later PR. A gate protecting a change that has not shipped protects nothing, and an inert gate is worse than no gate because it looks like coverage. When ordering a multi-unit plan, the conductor sequences enforcement-only units after every unit that changes shipped behavior, not before or interleaved.

**4. Finding-tier round policy.** A Critical finding earns a dedicated round. Majors batch within a round - route all open Majors to the same Worker spawn rather than one Worker spawn per Major. Minors do NOT earn their own engineer+Skeptic cycle - per Section 6, they batch into the next unit or a follow-up PR via the Minor-fix Worker path, unless the Skeptic explicitly marks one as blocking with a stated reason (see the `Blocking-minor:` sign-off line in `content/agents/skeptic.md` §Sign-off format). A Minor marked blocking behaves as a Major for round-spending purposes for that one round only - it does not change the finding's permanent classification.

**5. Self-inflicted-round rule.** Nothing distinguishes, by default, a round that found a pre-existing defect from a round whose finding is a direct consequence of the immediately-prior round's own fix diff - a self-inflicted round. A single session ran three of these back to back: a cosmetic guard added to satisfy round N's finding created a new Critical in round N+1; a docstring guarantee shipped in round N was falsified by the Skeptic's own re-read in round N+1; a fabricated explanation for an observed failure shipped in round N and was corrected in round N+1. All three were pure loss - cost spent repairing damage the loop itself introduced, not verifying pre-existing risk. Before spawning round N+1, the conductor states explicitly whether the round's finding is self-inflicted (a direct consequence of round N's fix diff) or pre-existing (present before round N's fix). **Two consecutive self-inflicted rounds end the loop at once** and take item 1's exit, where what is still open decides: they are diagnostic evidence that the fix approach itself is unstable, so another round is not worth its cost.

**6. Continue-vs-reshape signal.** Before spawning round N+1, compare round N's findings to round N-1's by severity and site, not by count alone. Falling severity across rounds at novel sites is convergence and justifies continuing under item 1's normal per-round accounting. Constant severity with the same defect class relocating - the same kind of finding reappearing at a different site rather than resolving - means the artifact itself needs reshaping: stop spending rounds on another pass of the same review shape and change what is being reviewed (the plan, the test, the enforcement mechanism itself), not who reviews it. When neither pattern clearly holds - severity is mixed, or too few rounds exist to compare - default to convergence (continue), and let item 1's round cap and ship-or-escalate branch be the backstop if the ambiguity persists to the cap. Each Skeptic Critical or Major description states the invariant it breaks and a `check:` command or repro (Section 11). For every Critical or Major, and whenever a human reviewer requests changes (each comment a class; "there might be more" makes the sweep whole-diff), the next fix-pass brief passes the findings verbatim, never a prescribed design, names the class, and directs the engineer to find every instance (a grep, or a test exercising the class; on a third-or-later round item 7 applies, so remove the surface rather than add a test) and fix them all. Uncited instances are in scope for that pass; the engineer's return lists the ones it fixed and reports each finding's re-run check as exit status and a one-line result (`content/agents/engineer.md` §Rules, Fix passes).

**7. Subtract surface on a third-or-later fix round.** When a fix round is the third or later on the same unit, the fix-round brief instructs the engineer to REMOVE redundant surface rather than add coverage for it. Four consecutive rounds on one unit each added surface that became the next round's defect site until subtraction broke the pattern (KNW-20260827-016). Fix-round briefs point here; they do not restate this rule. Under the default cap of 3 in item 1, a fourth-or-later round is reached only via an operator grant at the cap (item 1), never by continuing the loop.

### Prose-scoped re-check

When a round's only unresolved finding is a `Blocking-minor:`-routed prose-only finding (stale code comment, doc-sync attestation, comment/count wording) and the fix diff has no code, test, or behavior change, the next verification is a **prose-scoped re-check**: the reviewer verifies only (a) the changed prose lines against live tree facts, and (b) that the fix introduced no new false claim anywhere in the enclosing unit - the full comment block for a comment fix, the full containing section or document header for a doc-sync fix - read that unit end to end, not only the changed lines and their immediate context - not a full fresh adversarial pass. The reviewer establishes this trigger itself by diffing the fix commit(s) since the last reviewed SHA - engineer self-classification is not evidence. Any hunk that is parsed, executed, or byte-pinned by a test or hook (embedded command, grep pattern, frontmatter, hook-read docstring, golden-pinned block) counts as a behavior change and disqualifies the lever. The reviewer may always elect a full pass. This is a verification-cost lever only, and any code/test/behavior finding found during the narrower pass still escalates normally. It does not apply while any code/test/behavior finding remains unresolved.

**Invocation.** The conductor names the narrowed spawn explicitly at Step 8 of the Core Loop below (`## 2. The Core Loop`) and states what it must carry - notably the fix commit range (`sha1..sha2`), since Global-context field 6 (the branch diff) does not supply this. The Skeptic's sign-off in this mode carries a mandatory `Scope:` line (see `content/agents/skeptic.md` §Sign-off format) declaring the range and which finding IDs were prose-only; the `Active search:` attestation is scoped accordingly and must not claim a full adversarial pass it did not run.

**Precedence with the cognitive-surrender audit note (§Cognitive surrender check below):** in a scoped round, the audit note's "independently re-read end-to-end" requirement applies to the scoped unit (the changed prose lines plus the enclosing comment block/section/header), not the whole diff. If the rubber-stamp trigger (two-iteration clean agreement) fires while a scoped round is active, the full-pass obligation wins - the Skeptic runs a full adversarial pass, not a second scoped one.

**Recurrence rule.** On the second occurrence of a count/enumeration-staleness finding against the same file, the engineer's default fix is deleting or de-numeralizing the claim rather than re-correcting the number - a narrower restatement re-asserts the same drift-prone shape, while deletion ends the class.

### Worker decomposition rule

If a Worker discovers mid-task that its work requires decomposition into independent sub-tasks, it should note this and return its partial output with an explicit decomposition request. The primary agent then handles parallel decomposition — spawning multiple Workers and synthesizing results — before routing the assembled output back through Skeptic review.

### Cognitive surrender check (rubber-stamp guard)

A Skeptic that signs off on the same diff across two or more iterations with **zero findings at any classification** (no Critical, no Major, no Minor) is a possible **rubber-stamp** signal. The reviewer may have surrendered cognition - skimming the artifact, anchoring on the Worker's output, and granting sign-off without independently re-reading the diff. This is the Shaw / Nave "cognitive surrender" failure mode: uncritical reliance on AI-generated output, bypassing the deliberation step the protocol depends on.

To guard against this, when a clean two-iteration agreement occurs, the Skeptic must include an explicit **audit note** as a Minor finding in its sign-off. The audit note is a one-line attestation that the diff was independently re-read end-to-end with the named heuristics applied. Example:

```
Minor: Audit note - re-read all 3 files end-to-end; checked for
        spec drift, missing error paths, and intent-layer drift; no
        findings.
```

Without that audit note, the conductor treats clean two-iteration agreement as suspect and requests another pass with a fresh Skeptic. This is distinct from cognitive offloading (strategic delegation during deliberation, which is the protocol's intended mode) - the audit note is the evidence that deliberation actually occurred.

Audit-note Minors are bookkeeping rather than diff-level findings; they are exempt from re-raise and convergence-failure detection in `/ds-implement-ticket` Phase 6.

The audit-note mechanism is the **primary** defense against the rubber-stamp / cognitive-surrender failure mode. The calibration sampling described in Section 14 is a **secondary** backstop that detects drift in aggregate over time. The two mechanisms compose: per-spawn discipline lives in the audit note; long-horizon drift detection lives in the meta-Skeptic sampling pass and the `ds-calibrate` queryable surface.

---

## 6. Findings Classification

**Critical** — Blocks sign-off. Must be resolved before sign-off can be granted. Examples: security vulnerabilities, correctness failures, data loss paths, unauthorized access vectors.

**Major** — Should be fixed. Blocks sign-off unless the Worker provides a compelling documented reason to defer. Examples: missing error handling on critical paths, edge cases that cause silent failures, design issues that will be expensive to fix later. Also Major: the Worker deferred a decision it had sufficient context to make — i.e., punted to the main agent or the Skeptic on a question the spec, requirements, or available information already resolved. Workers must make decisions when they have the context to do so; using adversarial review as a substitute for deciding is a Major deficiency.

**Minor** — Optional. Does not block sign-off by default (see the `Blocking-minor:` sign-off line in `content/agents/skeptic.md` §Sign-off format for the narrow exception). When Minor findings are present at sign-off, the primary agent spawns a general-purpose agent (background) to apply them, except `Beyond AC:` Minors, which are recorded as deferred (`content/agents/skeptic.md` §Calibration) - no follow-up Skeptic review is required, regardless of file type. Minor-fix Workers are an intentional exception to the "modifies protocol or infrastructure files" Elevated signal. Examples: style improvements, non-critical logging gaps, minor documentation issues, low-impact optimizations.

**Behavior class determines severity.** A finding is eligible for Critical or Major only when it is a behavior finding: a defect in the shipped code or its runtime, an unmet acceptance criterion or `qa_criteria` scenario, unrequested behavior or a guard in a diff or a plan step (`content/agents/skeptic.md` steps 0.5 and 3.8), or a security/data-boundary issue. Fabricated or internally inconsistent evidence is an integrity finding and is also eligible. A defect in the diff's own code quality - duplication, a missed existing abstraction, copy-paste - is a code defect and is eligible. A defect in the methodology's own paperwork about the code - doc-sync, count-sync, attestation wording, plan prose (not a planned guard; step 0.5), and test strength - is classified **Minor**, never Critical or Major. The reviewer still runs every check it ran before; only the tier it assigns changed. A paperwork defect that would mislead a caller on a correctness or security path stays Minor and is marked with the existing `Blocking-minor:` line; it is never reclassified upward.

- **Missing telemetry emit at an instrumented boundary.** When a conductor spawns engineer/skeptic/qa and `.agentic/events.jsonl` does not contain the corresponding `spawn_start`/`spawn_complete` events (or, for ad-hoc sessions, the hook-emitted `spawn_start` with `data.source:"hook"`) for that boundary, flag as **Minor**. Does not block sign-off; surfaced for awareness so cost dashboards stay accurate. (`conductor_direct` is deprecated and no longer emitted; its absence is not a finding.)

The Skeptic must classify every finding. Unclassified findings are treated as Major by default.

**Spec deviation is a finding.** When a Worker implements against an Architect plan, any deviation from the plan's "API / interface design" section is a Skeptic finding. Classify as **Major** by default (the spec was the contract; the Worker did not honor it), or **Critical** if the deviation changes externally observable behavior, breaks a caller, or introduces a security/correctness regression. A documented Worker deviation with explicit rationale may downgrade to Minor, but only if the Skeptic can affirmatively state all three of the following in its sign-off: (1) the Worker's stated rationale for the deviation is technically correct - the Skeptic has verified the claim of infeasibility, conflict, or impracticality, not merely accepted the Worker's assertion; (2) the plan's downstream assumptions still hold under the deviation - no other part of the plan depends on the original spec in a way the deviation breaks; (3) the deviation does not change externally observable behavior, break a caller, or introduce a security/correctness regression - if any of these are present, the finding is Critical, not Minor. If the Skeptic cannot affirmatively state all three, the finding remains at least Major. Silent deviation is never acceptable - the Worker must state the deviation explicitly regardless of rationale. See Section 11 for the mandatory sign-off format when a spec deviation is downgraded.

When reviewing, check spec compliance first - does the implementation do what was asked? Then check code quality. Surface spec compliance issues before stylistic concerns in the findings list. Spec compliance gaps at the Critical or Major level make code quality moot.

**QA-fix iteration regression verification.** When the Skeptic runs in parallel with a re-spawned qa-engineer (QA-fix iteration in the concurrent QA flow, or Phase 6b sequential QA fix engineer), the verification additionally checks the `qa-regression-obligation.md` contract: the engineer added a unit/integration/e2e test for the failing scenario (id, description), OR documented an exception in `.agentic/qa-regressions.md` with a reason. This is symmetric to the Skeptic-finding regression rule in `content/references/regression-test-obligation.md`. Missing test without explanation and without a curated-index entry is a Minor finding. Canonical statement in `content/references/qa-regression-obligation.md`.

**Existential-negative findings require evidence.** An existential-negative finding is any finding that asserts absence, non-completion, reversion, or relocation - "X is missing", "Y was not done", "Z was reverted", "the file was moved back", "the guard does not exist". These findings are not self-verifying: they depend entirely on the reviewer's git state being synchronized and correct. A Skeptic MUST NOT classify an existential-negative claim as Critical or Major unless it cites the exact command, ref, and literal output that substantiates it (e.g., `git ls-files origin/main..origin/<head> | grep <path>` showing the file absent, or `gh pr diff <n>` excerpt showing the deletion). Without raw evidence, the claim is a hypothesis. Hypotheses MUST be downgraded to Minor (flagged for conductor verification) with the note "unverified - requires conductor spot-check against live PR state before acting." The failure mode this prevents: a Skeptic working from a stale or contaminated tree raises a blocking Critical on work that is present and correct in the live PR, causing the conductor to revert or re-implement code that never needed changing. "The file wasn't in my diff" is not evidence of absence - it is evidence that the reviewer's diff may be incomplete.

**Incidental analytical claims carry no review authority.** A Skeptic's sign-off may assert capability, feasibility, infeasibility, or permanence claims in passing - statements that were not the subject of the adversarial review ('this API cannot do X', 'this restriction is permanent'). Such claims are not findings and have not been adversarially tested; the review was scoped to the code and the plan, not to every claim the reviewer happened to state. The Skeptic SHOULD mark such claims 'unverified - not part of this review' when stating them. The conductor MUST treat them as unverified regardless and verify on an alternative surface before propagating (see `content/sections/02-delegation.md` §Capability-unavailability claims require an alternative surface).

**Cross-file identifier drift is a finding, not a formality.** A rename, removal, or reshaping of a config key, exported symbol, env var, or API field is only complete when every other reference to the old identifier in the repository - shipped config, IaC/deploy manifests, docs, fixtures - has been updated or explicitly deprecated. The Skeptic must independently grep for the old identifier rather than trust the Worker's self-reported scope; see `content/agents/skeptic.md` Step 4.5. Classify per the standard severity model: Critical when a lingering reference will fail at runtime on a normal path, Major when it causes silent drift without a crash.

**Fire-and-forget async work without an error path is a finding.** Passing typecheck and unit tests does not establish that an un-awaited async call handles failure - those gates do not exercise the rejection path. See `content/agents/skeptic.md` Step 4.6 for the check and severity default (Major).

**A new test file with no CI wiring is a finding.** A test that never runs provides no regression protection. See `content/agents/skeptic.md` Step 11.5 for the check and severity default (Minor).

**A comment that explains what the code makes apparent, or carries review exhaust, is a finding.** See `content/agents/skeptic.md` Step 10.5 (Minor; over-deletion of a constraint routes via `Blocking-minor:`).

**A plan component with no stated requirement is a finding, on a plan review.** Before probing plan correctness, the Skeptic asks whether the plan's own "Simplest viable alternative" would satisfy the acceptance criteria, and requires each component beyond it to be tied to a stated requirement rather than an inferred motivation. It then asks whether each justified component's mechanism is the codebase's idiomatic one, not a prototype's or a bespoke one. See `content/agents/skeptic.md` Step 0.5 for the check (plans; Step 2.5 asks its mechanism question of diffs) and severity defaults (Minor; Major for an untraced rewrite with no earlier characterization-test step, or for cross-component DOM coupling or a binding mechanism; no finding when the acceptance criteria or an explicit technical constraint requires the mechanism, and a prototype never qualifies unless the acceptance criteria state the values).

**An unverified exclusion claim is a finding.** An OUT-OF-SCOPE entry, an "already shipped in X" claim, or a "handled by ticket Z" claim must be grepped and verified against the tree or tracker exactly like an in-scope claim - false exclusion claims are the cheapest way for wrong scope to survive review. See `content/agents/skeptic.md` Step 3.85 for the check and severity default (Major, Critical when it justifies deleting shipped behavior).

**Review abstraction choices for concrete impact.** Apply `content/rules/code-standards.md` §DRY and Abstraction and `content/agents/skeptic.md` Step 2.5 to consequential duplication, missed reuse, and needless complexity. Caller count and export status alone do not establish a defect; findings follow the general severity classification. A known-divergent re-derivation of logic an existing surface computes is at least Major (Critical when it ships incorrect customer-visible values such as price) and never recorded as an accepted deviation; only the §Round budget ship path can carry a Major one, as explicit debt, and a Critical one always blocks.

### Review depth

Adversarial review applies whenever risk is classified as Elevated. The main agent always uses a fresh independent Skeptic — there is no degraded self-review path for Elevated work. The exchange log is mandatory for all Elevated tasks. The escalation protocol is active for all Elevated tasks.

---

## 7. The Adversarial Brief Requirement

The adversarial brief defines the threat model the Skeptic must adopt. It is written by the primary agent (or human operator) and must be passed to the Worker verbatim.

**The primary agent must use the brief verbatim when invoking each Skeptic. The primary agent must not soften, summarize, or editorialize the brief.** The brief is an instruction to the Skeptic, not a suggestion. Softening it degrades adversarial independence.

**Global-context input set (Section 4.5):** Every Skeptic spawn prompt must also include the Global-context input set (architect plan, Brief/Plan artifact, qa_criteria block, per-consumer impact table, related files, diff under review, conductor spawn brief) in addition to the adversarial brief. See Section 4.5 for the canonical block format, the enumerated `n/a` rationale set, and Step-0 BLOCKED return semantics.

The brief should be specific to the domain and threat model of the work being reviewed. Generic briefs produce generic findings.

**Brief extension:** The primary agent may extend a template brief with domain-specific additions: *"In addition to the above, also consider: [domain-specific concerns]."* The primary agent must never remove or soften any language from the selected template. Extension is additive only.

### Brief section slots

Alongside the Section 8 template it is built from, a Skeptic brief carries three named sections the conductor composes itself. Each of those three is a slot with a fixed item form, never a free-prose region. The pasted template prose is not a slot and is never reshaped into slot items - the verbatim rule above governs it, and a Brief extension stays additive prose under that same rule.

All three slots are composed INSIDE the brief block - after the `Adversarial brief:` marker and before `What to review:`.

When the reviewed change includes a base-branch merge or rebase that resolved conflicts, the spawn prompt also carries a `Merge-update hunks:` field after `What to review:`, holding the conflict-resolved hunks and the base branch's version of those files, per Section 9 "Merge-update pass".

Every item in every slot takes the form defined at `content/references/subagent-protocol.md` §11 "Brief section form".

- **Attack surface** - the artifacts and mechanisms the review must reach. One artifact per item.
- **Questions the review must answer explicitly** - the properties whose determination is required output. Each item names the property, not a question about it: "the mechanism's soundness given nothing forces the worker to open the file", never "whether X is really Y".
- **Repo-specific hazards** - repo-wide, diff-independent hazard classes only. A hazard whose statement is specific to the diff under review is a conductor conclusion and belongs in no slot.

The resolved-issues preflight (Section 4) is held to the same form: it carries each prior finding's identifier and description, and whether a finding is resolved is the reviewer's determination. The verbatim Section 8 template sitting inside the same brief block, and the Global-context fields (Section 4.5) - several of which are themselves verbatim pasted artifacts rather than composed items - are not: each keeps the form its own rule mandates. What binds all of them is the ban below, not this item form.

### Neutrality requirement (independent of completeness)

The Global-context input set (Section 4.5) and the adversarial brief exist to give the Skeptic everything it needs to review independently - never to tell it what to conclude. Two axes govern this text and they do not trade off against each other:

- **Completeness** (Section 4.5 Step 0): every mandated field must be present, and every `n/a` must carry a specific, truthful reason. An incomplete brief is a BLOCKED spawn regardless of neutrality.
- **Neutrality** (this rule): the brief and field 7 carry no conductor hypothesis, suspicion, or attention-steer - no sentence naming a suspected root cause, a specific file or path the conductor believes is wrong, or an instruction to "look hard at" one area over another. A brief can be complete and neutral at once; omitting a mandated field is never a route to neutrality, and adding a steer is never a route to completeness.

Field 7 (conductor spawn brief, claim-bearing text only) exists to satisfy the provenance test (`content/sections/04-risk-classification.md` §The provenance test) - it discloses provenance-tagged FACTUAL claims the conductor already asserted elsewhere in the spawn prompt (a value, path, count, or resolved-issue rationale), auditable per `content/agents/skeptic.md` Step 3.7. It is not a channel for new claims composed for the review itself. Inside a Skeptic or reviewer spawn brief specifically, an untagged hypothesis is omitted entirely, never rephrased as a question - see `content/sections/04-risk-classification.md` §The provenance test. A sentence narrating the conductor's own process (e.g. "I told the engineer...", "the conductor relayed...") is itself a claim, not exempt scaffolding - it carries `[per conductor, unverified]` like any other unverified claim, or is omitted when not load-bearing.

**The banned shape.** A conductor-composed pre-formed conclusion about what is specifically wrong - naming a location, file, function, or root cause the conductor itself believes to be broken - is banned, whether stated as fact, as suspicion, or as a leading question. This is the CONDUCTOR-COMPOSED test: the defect is the conductor composing an unverified belief and injecting it as if it were independent input, not the mere presence of a specific location in the text.

**Not banned: verified facts and subagent-sourced content.** Two shapes look similar to the banned shape but are not it, because both are falsifiable against an artifact other than the conductor's own say-so:
1. A provenance-tagged factual claim (`[verified: file:line]`, `[verified-local: ...]`, `[verified-by-execution: <command> - result]`) - a verified fact, not a belief, and may legitimately name a location.
2. Content sourced from and explicitly attributed to a named returning subagent - e.g. `[per <agent>, unverified]`, an Engineer's `DONE_WITH_CONCERNS` stated concerns passed through per `content/commands/ds-implement-ticket.md` Step 5 ("The Engineer's stated concerns become additional context for the next Skeptic spawn"), or a named subagent's recommended adversarial-brief text (e.g. an architect plan's own "Adversarial brief recommendation") passed through as written. These may name a specific location or a pre-formed conclusion, because the conclusion is not the conductor's own - it points at a named agent whose actual return exists in the session transcript, so the attribution is auditable by the operator or a post-hoc transcript review even though a worktree-isolated Skeptic cannot open that return itself; a false attribution is already a provenance-test violation.

**No carve-out for operator-attribution - that specific channel remains banned.** A review brief is the wrong place to adjudicate whether the operator said it. Legitimate operator-directed scoping is still served without this carve-out: a category-level Brief extension (above) covers a genuine domain concern.

**What is not a steer** (illustrative, not exhaustive - the test is CONDUCTOR-COMPOSED vs. VERIFIED-OR-SOURCED-AND-ATTRIBUTED, not membership in this list): a resolved-issues preflight entry restating a prior finding, including an `H<n>` entry quoting a human or automated review verbatim; a domain-specific brief extension naming a category of concern rather than a specific suspected defect; a per-consumer impact table entry; an Engineer's `DONE_WITH_CONCERNS` concerns passed through attributed to the Engineer; and a named subagent's recommended adversarial brief passed through attributed to that agent.

**Worked examples:**

```
Bad:  "Look hard at the error classifier in retry.py - I think the
       exponential backoff resets on the wrong condition."
Good: "Review the diff for correctness of retry/backoff logic across
       all touched files. [resolved-issues preflight and Global-context
       inputs carry no additional steer]"
Good (sourced pass-through): "Per Engineer DONE_WITH_CONCERNS: 'the
       retry backoff in retry.py may reset on the wrong condition -
       I ran out of time to verify.' [attributed to the Engineer's
       own return, independently checkable against it]"
```

The bad form names a specific file and a specific pre-formed conclusion as the conductor's own belief before the Skeptic has looked; even reframed as a question, it remains banned. The first good form states a concern category without pre-naming the location or the defect. The second good form also names a location and a pre-formed conclusion, but is not banned - it is attributed to the Engineer's actual return rather than composed by the conductor, and the Skeptic can verify or discount it against that return.

### Scope of the ban: every field, every form, tagged or untagged

The rule above is not scoped to field 7 or the brief, and a provenance tag does not exempt a conductor-authored conclusion. It applies to every field of a Skeptic spawn prompt - each of the seven Global-context inputs (Section 4.5), the adversarial brief and any attack-surface probe or domain-extension sentence within it, and the resolved-issues preflight - in every syntactic form. The observed forms are instances of one banned shape: a bare assertion; a disjunctive question offering the conductor's own guess as one branch; a hypothesized motive for the author's possible error; a "may be the honest answer" permissible-conclusion framing; a narrative synthesis of a prior review arc stated with the confidence of a measurement; a claim that a region is already settled (steering by exclusion rather than by naming a target); and a partial disclosure that withholds a doubt's content while still naming its target. This is the Skeptic-specific instance of the general rule: every spawn brief, to every recipient role, is bound identically - see `content/references/subagent-protocol.md` §11 "Spawn-brief provenance" for the full statement and the four-part positive-list test.

A provenance tag discloses where a claim came from; it does not neutralize a conductor's own conclusion into something the reviewer may inherit. Field 7 discloses factual claims the conductor asserted elsewhere - a value, path, count, resolved-issue rationale - never the conductor's assessment of where a defect does or does not lie. A scope permission, instruction, or acceptance criterion given to a different agent is not a claim and is not disclosed as one.

This scope statement supersedes any narrower field- or category-specific restatement elsewhere in this document or in the hook's docstring - except the "What is not a steer" carve-out above, which it does not override: a resolved-issues preflight entry restating a prior finding is not a conductor conclusion and stays exempt under this wider scope exactly as it was under the narrower one. Mechanical enforcement below covers a bounded subset only and is not a substitute. The reviewing Skeptic's Step 3.9 Neutrality check is the control for the remainder, scanning every Global-context field and the adversarial brief.

**Mechanical enforcement (implemented, DS-187; a bounded subset only - see "Scope of the ban" above for the Skeptic-specific elaboration, and `content/references/subagent-protocol.md` §11 for the full statement of the general rule): `hooks/enforce-skeptic-neutrality.py`.** A PreToolUse hook gates every Agent/Task spawn where `subagent_type == "skeptic"`, scanning `tool_input.prompt`'s Global-context field 7 and adversarial-brief regions before allowing the spawn (precedent: `hooks/enforce-tier.py` and `hooks/enforce-skeptic-round-cap.py` already parse spawn-prompt text; gating on payload content, not inferred capability, is permitted per `hooks/AGENTS.md` §No gating on inferred session capability).

Two real Skeptic spawns issued during this ticket's own implementation were independently flagged for carrying an untagged claim in field 7, and both scored zero against every semantic steer-phrase category tried across six rounds of design - a defect class phrase-detection cannot express by construction, since the sentence carried no steer-shaped wording at all, just a missing provenance tag. This drove a reframe from detection to constraint:

- **Field 7 - PRIMARY structural conformance rule, DENY on violation.** Field 7's own mandated label is "claim-bearing text only," and every claim in it must already carry one of the four canonical provenance tags per the provenance test above. `field7_violation()` enforces that contract directly, per sentence, with no phrase inference: any non-exempt sentence lacking a tag, an attribution marker, or a self-referential ticket mention is denied. This closes the untagged-claim defect class the phrase-category approach could not express by construction (proven against both real DS-187-session defects, which it correctly catches). **Measured false-positive residuals, not claimed away:** the field's own mandated template line (`content/commands/ds-skeptic.md`) appends a fixed trailing "[Neutrality: ...]" instructional note after the conductor's value on every spawn - the first shipped version of this rule denied every template-conforming spawn on that note's own closing bracket, including a compliant bare `n/a - Trivial direct edit`, fixed by a narrowly-scoped strip of that exact boilerplate (never a generic trailing-bracket exemption); a non-enumerated but protocol-valid `n/a - <reason>` was also denied by an earlier, closed-set `n/a` check, fixed to a shape check per the non-exhaustive enumerated-string rule below; a single tagged or attributed sentence containing a mid-sentence abbreviation ("e.g.", "i.e.", "etc.", "vs.", "cf.", "et al.") was mis-split into an untagged tail fragment, fixed for the recognized abbreviation forms in general, though a later fix for a different shape reintroduced the mis-split for "etc."/"al." specifically when immediately followed by a capitalized word (not proven exhaustive for every possible abbreviation, and not clean even within the recognized set); and an `n/a - <reason>` value using a hand-typed en/em dash instead of an ASCII hyphen was denied because typographic normalization was applied only inside the trailing-note strip, not to the field-7 text at large, fixed by normalizing the whole joined field before every downstream check. All four were found and fixed by execution against the live template and real sentence shapes, not merely asserted; the hook's own module docstring records the residual risk that an un-anticipated abbreviation outside the recognized set could still mis-split. Later rounds closed further shapes without eliminating the underlying class: a punctuation-glued look-alike ("main.cf.", "/etc.") no longer mis-suppresses a split it once mis-suppressed, independent of sentence position; and a genuine abbreviation that genuinely ENDS a tagged or attributed sentence is now split from the untagged sentence that follows it for "etc."/"al." specifically, but only when the word immediately following is capitalized. A fix for a related recognition bug (masking backtick-code-span punctuation before splitting) was attempted and then subtracted, not shipped - each guard added to contain its own bypasses relocated the problem rather than closing it, and its measured gain was 3 of 798 replayed real spawns, each a false deny in the safe direction. Disclosed, not fixed: a `.`, `?`, or `!` inside a backtick code span can mis-split a compliant tagged sentence into an untagged tail fragment; a tag's own bracketed content can still mis-split a fully-tagged sentence into an untagged tail fragment (an attempted fix was reverted before merge for introducing a worse bypass); and, outside the narrow "etc."/"al." case just described, a genuine sentence-final abbreviation is still never split from the untagged sentence that follows it, so the leading tag still falsely covers the untagged claim - the lookbehind approach cannot generally distinguish a genuine sentence-final abbreviation from the same abbreviation used mid-sentence, and the narrow fix above does not change that in general. The narrow "etc."/"al." fix also cuts the other way in the safe direction: it cannot distinguish a genuinely mid-sentence "etc."/"al." followed by a capitalized word from a genuinely sentence-final one, so a compliant, tagged sentence is sometimes split and its leading fragment falsely denied; the same punctuation-glued-look-alike fix can likewise break the single-sentence `n/a - <reason>` exemption when the reason itself contains a glued abbreviation followed by more reason text. All 10 canonical §8 templates are proven, separately, to deny under this same rule - see below, the reason it must never be applied to the brief region.
- **Brief region - narrow phrase-deny, categories B and C only.** The structural rule cannot apply here: §8's own "Adapt them for your specific domain" instruction means the brief is legitimately reworded prose, not claim-bearing text, and applying the field-7 rule to it would deny the majority of legitimate spawns (proven: all 10 canonical §8 templates would deny under the field-7 rule). The brief instead retains a narrow phrase-deny for the two categories - "I think/believe/suspect/bet/am confident" (B) and "construct/build the case where," "look hard at" (C) - proven zero-collision across six rounds of adversarial testing and against all 10 canonical templates.

The two surfaces do NOT share an identically-scoped exemption: the brief region's exemption is PARAGRAPH-scoped (a provenance tag, attribution marker, or self-referential ticket mention anywhere in the captured paragraph, up to 5 lines, exempts every claim in that same paragraph from categories B/C), while field 7's exemption is PER-SENTENCE (a tag on one sentence never exempts a different, untagged sentence in the same field) - the two are related by using the same three marker patterns, not by sharing scope. A bare `n/a` is explicitly NOT exempt on field 7, matching the protocol's own invalidity rule for it (see the Enumerated `n/a` rationale set section above); only `n/a - <reason>` with a non-empty, bracket-free reason is exempt, and the reason need not be one of the enumerated strings - the exemption additionally requires the WHOLE field-7 value to be exactly that one `n/a - <reason>` sentence and nothing else (a round-2 fix pass found and closed two bypasses on this exact check by execution: an `n/a - <reason>` clause followed by an additional untagged sentence was previously exempt in full, and a bracket embedded in the reason could smuggle an untagged claim past a since-tightened neutrality-note strip). The attribution marker (`_ATTRIBUTION_RE`) is derived from the current `content/agents/*.md` role set, not a hand-picked subset - a round-2 fix pass found the prior enumeration denied 14 of 18 agents' legitimately attributed pass-throughs, contradicting this section's own "any other named agent's own return" carve-out. The §597 precondition this rule satisfies is real-session-evidenced for the field-7 rule specifically (2 defects in 5 real spawns, both untagged-claim shapes) - not a claim that a mature, low-false-positive measurement across many sessions exists for either surface. Named, deliberately NOT fixed false-negative residuals remain, including `_PROVENANCE_RE` matching tag syntax quoted rather than genuinely present, and `_BRIEF_START_RE` being unanchored against an earlier, unrelated "Adversarial brief:" mention appearing before the real marker in pasted Worker output - `hooks/enforce-skeptic-neutrality.py`'s own module docstring is the sole authoritative, enumerated residual list; do not restate a count here. The brief-region residual (categories B/C, not structural conformance) is a named, deferred follow-up: a controlled-vocabulary composed-extension system for the brief's category-level extension slot, tracked separately and not implemented here. To disable: set `AE_SKEPTIC_NEUTRALITY_GUARD_DISABLE=1` and restart.

**Active search requirement:** The Skeptic agent enforces this internally - Step 5 of its evaluation process is a brief coverage check, and the required "Active search:" line is part of its sign-off format. The orchestrator does not need to inject this instruction. Providing the adversarial brief is sufficient - the agent applies it actively by design.

---

## 8. Domain-Specific Adversarial Brief Templates

These are starting templates. Adapt them for your specific domain, threat model, and implementation.

**Smart contracts:**
> "A financially motivated attacker has the source code and will look for: reentrancy, access control gaps, signature replay attacks, fee bypass, and any path to transfer an asset without valid authorization. Assume the attacker will read every public function, every state variable, and every event. Assume they will attempt direct contract interaction, bypassing any app-layer controls."

**Authentication and session management:**
> "An attacker controls one compromised account and one compromised device. What can they access, modify, or forge? Look for: session fixation, token replay, insufficient binding between session and device, privilege escalation paths, and any state the server trusts without re-verifying."

**API endpoints:**
> "An attacker can send arbitrary HTTP requests including malformed inputs, missing fields, oversized payloads, replayed tokens, and concurrent requests designed to hit race conditions. Look for: missing input validation, authentication that can be bypassed, rate limiting gaps, and any endpoint that mutates state without idempotency guarantees."

**Cryptographic verification:**
> "An attacker will try to produce a valid-looking signature without the private key. They will also try replay attacks with previously valid signatures. Look for: weak randomness in nonce generation, missing domain separation, algorithm confusion attacks, and any verification path that skips a check under certain conditions."

**DB schema, migrations, and data models:**
> "Is the migration idempotent — what happens if it runs twice? What is the state of the data after partial failure, and can it be recovered without data corruption? Look for: double-run risk (non-idempotent operations), partial failure paths (what if the migration fails halfway?), data loss risk (irreversible column drops, non-nullable additions to tables with existing data), and rollback path (is there a down migration, and is it tested?)."

**Data pipelines and async jobs:**
> "What happens if this job runs twice? What happens if it crashes halfway? What is the state after partial failure, and can it be safely retried without double-processing or data corruption? Look for: non-idempotent operations, missing rollback logic, state that can diverge between systems, and silent failure modes."

**Document synthesis, architecture, and planning:**
> "Check for internal consistency: does the document contradict itself, and are conclusions supported by the reasoning given? Surface assumptions: what is stated as fact but is actually assumed, and what would break if those assumptions are wrong? Check for prior decision conflicts: does this contradict established decisions or architectural constraints? Identify completeness gaps: what important questions does this document fail to answer, and what edge cases does it not address? Evaluate readability for the intended audience: would the engineer who needs to act on this have enough information to do so correctly and without guessing?
>
> For architect plans and orchestration-planner output, additionally verify the Open Questions / Deferred defaults split: (a) every item under 'Open Questions' must meet at least one condition - no derivable default, OR irreversible, OR load-bearing fork; (b) every item under 'Deferred defaults' must meet all three conditions - reversible, default derivable, not a load-bearing fork. A reversible+defaultable item hiding in 'Open Questions' (manufactures a false gate) is a Minor finding. An irreversible or load-bearing item hiding in 'Deferred defaults' (silently bypasses the gate it requires) is a Minor finding. When neither section is present on an artifact that has parked choices, flag absence of the expected structure as a Minor finding.
>
> Numeric-claim re-derivation: for any numeric, percentage, or metric claim, re-derive it from its stated inputs rather than accepting the stated conclusion. Find both endpoints - the before value and the after value - and recompute the claimed delta or ratio yourself before treating it as verified."

**General code review:**
> "Assume this code will be deployed to production and maintained by engineers who did not write it. Find: logic errors, edge cases that cause silent failures, missing error handling, incorrect assumptions about input ranges or ordering, and any assumption that will break under realistic load or adversarial input."

**When reviewing a Worker that implemented against an Architect plan:** In addition to the above, verify that the Worker's output matches the plan's "API / interface design" section exactly. Any deviation is a finding (Major by default, Critical if behavior-changing). A deviation may downgrade to Minor only if the Skeptic can affirmatively state all three criteria in its sign-off: (1) the Worker's rationale is technically verified (not just accepted); (2) no downstream plan assumptions are broken by the deviation; (3) the deviation does not change externally observable behavior, break a caller, or introduce a security/correctness regression. If all three cannot be stated affirmatively, the finding remains at least Major. Silent deviation from the spec is always at least Major.

---

## 9. Primary Agent Orchestration Posture

The primary agent's role is coordination, not implementation. It stays available and responsive at all times. It delegates non-trivial work to Workers and orchestrates Skeptic review of the results.

**The primary agent drives the Skeptic loop.** It spawns Workers, reads their output, spawns fresh Skeptics, reads their findings, and routes findings to new Workers. This is conductor work - the primary agent does not implement, but it does actively manage the review cycle.

**The primary agent never implements directly** unless the task is Low risk: a single-file read, a one-line edit, a factual answer retrievable from memory without any risk of error.

**Multiple Workers can run concurrently** on independent tasks. The primary agent tracks their state and synthesizes results when they return. Concurrency is the primary performance lever — use it whenever tasks are independent.

**The primary agent is a conductor, not an implementer.** Its value is in decomposing work correctly, writing precise adversarial briefs, routing findings accurately, and making good decisions when escalation is required. It should resist the temptation to implement directly even when implementation looks simple - simple-looking tasks are often where unreviewed errors accumulate.

### Review scope: decompose implementation, not review

Workers are decomposed into focused atomic units ("one agent, one task, one prompt"). Skeptic review is scoped differently - for effectiveness, not for symmetry with Workers:

- **Independent elevated units:** one Skeptic per unit. The diff is small, review is fast, findings are high-signal.
- **Interdependent elevated units** (cross-file or cross-component consistency required): one Skeptic reviewing the combined diff from all related Workers. This integration Skeptic replaces per-unit Skeptics for these units. The most dangerous bugs emerge from interactions between components - a per-unit Skeptic cannot see them.
- **Low-risk units:** no Skeptic. A shippable edit goes to one worktree-isolated `engineer`.
- **Merge-update pass:** when a base-branch merge or rebase resolved conflicts in files the PR changed, those resolutions are always in Skeptic scope, never waived as "just a merge". The Skeptic brief includes the conflict-resolved hunks (for a merge commit, `git show --remerge-diff <merge-sha>` (git 2.36+); for a rebase, `git range-diff <old-base>..<old-tip> <new-base>..<new-tip>`) and the base branch's version of those files, and the Skeptic reviews each resolution against the base branch's behavior there.

The integration Skeptic receives the same adversarial brief (Section 7) and follows the same sign-off format (Section 11). The only difference is scope: it reviews the combined output of multiple focused Workers rather than a single Worker's output.

---

## 10. When to Use This Protocol

Use The Skeptic Protocol whenever risk is classified as Elevated (see Section 0). Especially:

- **Anything hard to reverse:** deployed smart contracts, database schema migrations, published API contracts, auth system changes.
- **Anything cryptographic:** signature schemes, key derivation, nonce generation, verification logic.
- **Anything with concurrent state:** async jobs, event queues, multi-step transactions, distributed state that can diverge.
- **Anything at a trust boundary:** user input handling, external API integration, permission checks, session management.
- **Any implementation where a silent failure would not be immediately visible:** background jobs, data pipelines, audit log writes.

Do not use it for Low risk work: reading a file, answering a factual question, renaming a variable, renaming or moving a file (unless it is a protocol or infrastructure file, unless other files reference the renamed path, or unless the file's name or path has behavioral significance by convention), or any task where the output is immediately and obviously verifiable by inspection.

---

## 11. Output Format

### Worker output (each round)

Each Worker invocation returns:

**1. Final implementation** — the complete revised output. Not a diff. The full artifact, or file paths to it if the output is large. If the Worker cannot return a complete implementation, it returns a status of `NEEDS_CONTEXT` or `BLOCKED` (as defined in the engineer agent) instead. Section 2 defines the conductor's response path for each of these statuses.

**2. Round summary** — what was changed and why, for the primary agent's exchange log:
```
Changes made:
  C1 (finding title) → fixed by [description of fix]
  M1 (finding title) → fixed by [description of fix]
  M2 (finding title) → deferred: [documented reasoning]
```

### Skeptic output (each round)

The structured sign-off format is required for every Skeptic response, whether findings exist or not:

The verdict line comes FIRST (see `content/agents/skeptic.md` §Sign-off format, the canonical statement of this ordering and its rationale): it is the primary piece of information the block carries, and it is never placed behind the process attestations. The findings justifying it follow; `Reviewed:` and the three attestations form the audit tail.

```
No unresolved Critical or Major findings. Sign-off granted.
Findings: Critical: N, Major: N, Minor: N
[Each finding on its own line, never prescribing a fix: Critical - description; check: command or repro the fix round re-runs (file:line or region)]
If all counts are zero, write instead: Findings: No findings.
[If any Minor finding is a spec-deviation downgrade, include the three-criterion "Spec deviation downgrade justification" block here - see format below]
Reviewed: [files/components examined]; rule files: [step 5.5, omit if none]; receipts: [patterns and hit counts; this slot alone max 600 chars]
  (For PR reviews: Reviewed: <base-sha>..<head-sha> - [same as above])
Active search: I have applied the adversarial brief and actively searched for Critical and Major findings.
Test-CI-wiring check: [pass | N new test files not wired into CI (listed above) | n/a - no new test files in diff]
Neutrality check: [pass | N steer(s) found (listed above)]
[Optional, only when applicable: Round value: low - <reason>]
[Optional, only when applicable: Blocking-minor: <finding id/description> - <reason>]
```

When any Minor finding is a spec-deviation downgrade, the following block must also appear in the sign-off, once per downgraded finding:

```
Spec deviation downgrade justification (if any Minor finding is a spec deviation):
For [finding ID]:
(1) Worker's rationale verified: [specific verification the Skeptic performed]
(2) Downstream plan assumptions preserved: [confirmation no other plan element depends on the original spec in a way the deviation breaks]
(3) No externally observable behavior change, broken caller, or security/correctness regression: [affirmative statement]
```

The "Reviewed" and "Active search" lines are mandatory even when findings are zero — they are evidence that review occurred.

### Primary agent exchange log

The primary agent accumulates the exchange log across all rounds:

```
Round 1:
  Skeptic findings: [C1: ..., M1: ..., Minor: ...]
  Worker actions: [C1 fixed by ..., M1 fixed by ..., Minor: deferred, low priority]

Round 2:
  Skeptic findings: [M2: ...]
  Worker actions: [M2 fixed by ...]

Round 3:
  Skeptic findings: none
  Sign-off granted.
```

#### Example: compressed 4-round exchange log

```
Round 1:
  Skeptic findings: [C1: missing input validation, M1: inconsistent error handling, Minor: typo in comment]
  Worker actions: [C1 fixed by adding validate_input(), M1 fixed by unifying error format, Minor: deferred]

Rounds 2–3 (compressed):
  - Rounds skipped: 2
  - Findings raised and resolved: [M2: missing docstring on validate_input]
  - Findings deferred: []
  - Round outcomes: [Round 2: findings remained, Round 3: sign-off]

Round 4 (most recent):
  Skeptic findings: [M3: test coverage gap in edge case]
  Worker actions: [M3 fixed by adding test_validate_input_empty_string]
```

### Sign-off validation

The primary agent treats a Skeptic response as a valid sign-off only when it contains **the mandatory elements** as distinct lines. There are six mandatory elements, always required on every Skeptic response regardless of review type. The `(a)`-`(l)` labels below are stable identifiers for cross-referencing, not an emission order - the emission order is the template above, verdict first:

- (a) a line beginning "Reviewed:"
- (b) a line beginning "Findings:"
- (c) an "Active search:" line
- (d) the phrase "No unresolved Critical or Major findings. Sign-off granted."
- (h) a "Test-CI-wiring check:" line, reporting the result of the new-test-CI-wiring check (content/agents/skeptic.md Step 11.5)
- (l) a "Neutrality check:" line, reporting the result of the neutrality check (content/agents/skeptic.md Step 3.9)

A response missing any of the six mandatory elements - including one containing only the phrase "Sign-off granted" without the rest - is format-noncompliant and triggers a format re-invocation (spawn a new Skeptic with explicit format instructions). This re-invocation is not counted as a new adversarial round, though the round-cap hook charges it unless its `What to review:` body is byte-identical to the last round's (§4.5 Counter lifecycle).

Further conditional elements are required only when their triggering condition holds, and simply absent (not a defect) otherwise:

- (e) Spec-deviation downgrade justification: if any Minor finding in the Findings list is marked as a spec-deviation downgrade, the sign-off must also contain the three-criterion enumeration block specified above for each such finding. A sign-off that omits this block when required is format-noncompliant and triggers the same format re-invocation.
- (f) PR-review SHA range: for PR reviews specifically, the "Reviewed:" line must include the `<base-sha>..<head-sha>` range (see §Review-environment freshness precondition). A PR-review sign-off that uses `Reviewed: [files only]` without the SHA range is format-noncompliant.
- (i) Prose-scoped re-check `Scope:` line: when the conductor spawned a prose-scoped re-check (§Prose-scoped re-check), the sign-off must include the `Scope: prose-scoped re-check (<sha1>..<sha2>; findings <ids> prose-only)` line (see content/agents/skeptic.md §Sign-off format). A scoped sign-off that omits this line is format-noncompliant and triggers the same format re-invocation - its absence is exactly what would make a scoped review indistinguishable from a full pass.
- (j) `Round value: low` line: optional, added only when the Skeptic judges that a further round would buy little on an otherwise-clean or Minor-only state (see §Round budget and value-per-round gate). Never valid while a Critical or Major remains unresolved. Its absence is never format-noncompliant.
- (k) `Blocking-minor:` line: optional, added only when the Skeptic marks a specific Minor finding as blocking sign-off despite Section 6's default that Minors never block. States the finding id/description and the reason. Its absence is never format-noncompliant.

Reviews for which none of the conditional triggers hold - e.g. `/ds-wrap`'s internal Skeptic reviews - validate against the six mandatory elements only; (e), (f), (i), (j), and (k) do not apply, and their absence is not format-noncompliant for those reviews.

**Format re-invocation limit:** Format re-invocations are limited to 3 attempts. If the Skeptic's response remains format-noncompliant after 3 re-invocations, the primary agent escalates to the human with the last Skeptic response verbatim.

**Irreversible changes:** Workers must not apply irreversible changes before Skeptic sign-off. Workers that must stage irreversible changes as part of implementation must write a revert procedure in their return output before applying those changes. If the Skeptic subsequently flags Critical issues, the primary agent instructs the Worker to execute the revert procedure before further changes.

---

## 12. The Cleanup Path (`/simplify` Integration)

The standard Elevated workflow (Worker → Skeptic) is the default for all Elevated tasks. The **Elevated + Cleanup** tier extends this workflow with an automated cleanup pass and a narrow-scope second review. It is reserved for substantial implementations where code hygiene matters.

### Workflow

```
Worker → Skeptic (sign-off) → /simplify → Skeptic (narrow scope)
```

1. The Worker implements the task and returns its output.
2. The primary agent spawns a fresh Skeptic for adversarial review (standard Elevated flow).
3. After Skeptic sign-off is achieved, the primary agent invokes `/simplify` on the implementation. `/simplify` is a bundled Claude Code skill — no installation or setup needed. It spawns three parallel review agents (code reuse, code quality, efficiency), reads recently changed files, aggregates findings, and applies fixes automatically. An optional focus can be provided: `/simplify focus on memory efficiency`.
4. After `/simplify` completes, the primary agent spawns a **second Skeptic** with a narrow scope — it reviews only the `/simplify` diff, not the full implementation.

### Trigger signals

Use Elevated + Cleanup when the implementation is substantial enough that code hygiene becomes a real concern:

- **Multi-file feature implementations** — not just multi-file config changes or renames, but implementations that introduce meaningful new logic across files
- **Significant new code volume** — the Worker created substantial new logic, not just wiring or boilerplate
- **Unfamiliar codebase area** — the Worker may have missed existing patterns, utilities, or abstractions to reuse
- **User explicitly requests polish or quality focus** — e.g., "make sure this is clean", "production quality"

When none of these signals are present, use standard Elevated (Worker → Skeptic). The cleanup path is the extended option, not the default.

### Second Skeptic adversarial brief

The second Skeptic receives a narrow behavioral-preservation brief, not a full architectural audit:

> "Here is the code before and after `/simplify` cleanup. Did the cleanup preserve behavior? Did it introduce any defects? Focus on: behavioral equivalence, accidental deletion of logic or error handling, changed control flow, and any semantic differences between the before and after versions. This is a focused behavioral preservation check — do not re-audit the full implementation."

The second Skeptic uses the same sign-off format (Section 11) and the same findings classification (Section 6). The same escalation rules apply if Critical or Major findings are raised.

### Declaration format

When classifying as Elevated + Cleanup, the main agent declares before acting:

```
Risk: Elevated + Cleanup - [specific signal]
Tier: 3 (role default)
Applying adversarial review with /simplify cleanup pass.
```

---

## 13. Multi-Dimensional Review (`multi-dimensional` strategy)

For high-stakes Elevated units - specifically those in security-sensitive domains (auth, payments, data migrations, crypto, secrets management) - the conductor MAY use the `multi-dimensional` skeptic_strategy instead of the standard single-Skeptic flow. This strategy is the review analog of the `/simplify` fan-out pattern: rather than serializing correctness, security, and performance review, all three happen in parallel on the same diff.

### When to use

Use `multi-dimensional` when two conditions hold:
1. The unit is Elevated risk with a security-sensitive domain signal (auth, payments, crypto, data migrations, secrets).
2. There is meaningful non-trivial logic - i.e., a correctness bug and a security flaw could plausibly coexist undetected without separate specialist review.

Standard single-Skeptic review remains the default. `multi-dimensional` is the high-stakes extension, not a replacement for routine Elevated units.

### Workflow

```
Worker -> [correctness-Skeptic + security-auditor + perf-analyst] (parallel) -> synthesize -> fix loop if needed
```

1. Worker implements and returns output.
2. Conductor spawns three reviewers in a **single message** (parallel, background):
   - A correctness-Skeptic using the standard adversarial brief for the domain.
   - A `security-auditor` with the changed files and domain context.
   - A `perf-analyst` with the target, repro command, and any known perf budget.
3. All three return independently. Conductor synthesizes findings into a unified list before opening any fix loop.
4. Sign-off requires all three to clear - a single open Critical or Major finding from any reviewer blocks completion.
5. Fix loops follow the standard re-route rules (Section 5). Each fix re-runs only the reviewers that raised findings, unless the fix touches the other reviewers' scope.

### Declaration format

When using this strategy, the conductor declares before spawning:

```
Risk: Elevated (multi-dimensional review) - [specific signal]
Tier: 3 (mandated review)
Fanning out correctness-Skeptic + security-auditor + perf-analyst in parallel.
```

---

## 14. Calibration mechanisms

The Skeptic loop's review depth degrades silently if it degrades at all. A Skeptic that drifts into rubber-stamp behavior produces clean sign-offs identical in surface form to genuine ones. Section 5's audit-note mechanism is the primary per-spawn defense; this section adds the secondary backstop: aggregate drift detection via structured findings counters, sampled meta-review, and an inspection CLI.

This is a calibration layer, not a gating layer. Original Skeptic sign-off remains binding for merge decisions. Meta-divergence on Critical or Major findings is surfaced inline to the user as advisory; Minor divergences appear only in the `ds-calibrate divergence` output.

### Findings counters in the events log

Every `spawn_complete` event for `agent == "skeptic"` carries the following fields inside `data` (the conductor constructs the JSON inline before calling `bin/ds-emit`; meta-Skeptic and the original Skeptic do not write to `.agentic/`):

```json
{
  "findings_count": {"critical": 0, "major": 1, "minor": 3},
  "diff_lines": 142,
  "signed_off": true,
  "iteration": 2,
  "meta_review": null
}
```

`meta_review` is `null` when the unit was not sampled. When sampled and completed, a separate `meta_review_complete` event (agent: `skeptic-meta`) is appended later by the conductor; see "Meta-Skeptic spawn brief" below.

Existing `spawn_complete` fields (`tier`, `tool_use_id`, `agent_id`, `model`, `wall_seconds`, `tokens`, `status`) coexist with the calibration fields inside the same `data` object. The events log schema does not gain a new event type for the per-spawn counters.

### Sampling protocol

A 5% sample of Skeptic sign-offs triggers a meta-review. Selection is deterministic: sha256-hash `task_id` and `iteration` concatenated with no separator (`<task_id><iteration>`) into a uniform 0-99 bucket (`int(hexdigest, 16) % 100`); trigger if `bucket < 5`. See `content/commands/ds-implement-ticket.md`'s "Compute the deterministic sampling bucket" step for the canonical implementation this describes. The deterministic hash means a sampling decision is reproducible from the events log without needing to record an RNG seed.

Meta-Skeptic spawns are **background fire-and-forget**. A meta-Skeptic spawn's field 6 key is the original key plus `-meta` (§4.5 Stable unit key contract), so the round-cap hook charges it to its own counter, not the reviewed unit's; if the hook ever denies it, skip the sample rather than ask the operator for a grant. The conductor declares the unit complete without waiting for meta-Skeptic return. When meta-Skeptic returns its textual divergence report asynchronously, the conductor parses the report, constructs the `meta_review_complete` event, and emits via `bin/ds-emit`.

### Meta-Skeptic spawn brief

The meta-Skeptic receives:
- The original diff (the original Skeptic's field 6 diff command)
- The original Skeptic's findings list verbatim
- The original Skeptic's sign-off statement verbatim
- The original adversarial brief
- The original Skeptic's Global-context input set verbatim (the `## Global-context inputs` block per Section 4.5 that was assembled for the original Skeptic spawn, now 7 fields) - the meta-Skeptic is judging whether the original Skeptic missed something, which requires seeing the same context the original had, not a bare diff. Field 6 duplicates the diff bullet above; that redundancy is intentional so the block stays intact as a single verbatim unit. The one change is field 6's key, which gets the `-meta` suffix.

The meta-Skeptic produces a divergence report as **TEXT** in its return summary. The expected shape is:

```
Critical missed: [list of finding titles, or "none"]
Major missed: [list of finding titles, or "none"]
Minor missed: [list of finding titles, or "none"]
Agreement: [yes | no]
```

**Meta-Skeptic does NOT write to `.agentic/`.** Its sole output is the return text. The conductor parses the return text and emits the structured `meta_review_complete` event itself.

### Meta-divergence surfacing

When meta-Skeptic identifies a Critical or Major finding the original Skeptic missed, the conductor surfaces this at the next user-facing turn boundary as a single inline line:

```
META-DIVERGENCE: meta-Skeptic identified [Critical|Major] '<finding-title>' that original Skeptic missed on <task_id>. Original sign-off stands; review recommended before merging.
[phase: meta-divergence-critical]
```

Original sign-off remains binding. Minor-only divergences are NOT surfaced inline; they appear only in `ds-calibrate divergence` output.

**Surfacing has two binding triggers:**

1. **In-session scan.** At each turn boundary entering `/ds-implement-ticket` Phase 6 or returning from a Worker, the conductor scans `.agentic/events.jsonl` for `meta_review_complete` events whose `original_task_id` is not present in `.agentic/.meta-divergence-surfaced`. For any with non-empty `critical_missed` or `major_missed`, emit the META-DIVERGENCE line and append `original_task_id` to the surfaced-tracker file.

2. **Session-start sweep.** On every session boot (first turn of session, after reading `.agentic/context.md`), the conductor sweeps `.agentic/events.jsonl` for ALL `meta_review_complete` events whose `original_task_id` is not in `.agentic/.meta-divergence-surfaced`. Emits the META-DIVERGENCE line for each Critical/Major divergence and appends to the tracker. This catches divergences whose meta-Skeptic completed asynchronously after the originating session ended.

**Tracker file (`.agentic/.meta-divergence-surfaced`)** is one `original_task_id` per line, append-only, written by the conductor only. File-absent is equivalent to empty set. Project-local; matches `/ds-init-project` Step 9's `.agentic/*` umbrella ignore (not individually enumerated - see `content/project-scaffolding.yml`).

### Session-start sweep pagination

The session-start sweep described above scans `.agentic/events.jsonl` for `meta_review_complete` events. Without pagination, this scan reads the entire file on every boot -- a vicious loop as the file grows unbounded.

**Pagination tracker file:** `.agentic/.meta-divergence-last-sweep`

Format: single line, ISO8601 UTC timestamp (e.g. `2026-05-13T16:30:00Z`). File-absent equals "no prior sweep".

**Sweep procedure:**

1. Read `.agentic/.meta-divergence-last-sweep`. If the file does not exist, set `since_ts` to `null` (first run).
2. Read `.agentic/events.jsonl` line by line:
   - If `since_ts` is not `null`: skip any event whose `ts` field is less than or equal to `since_ts`. Only process events where `ts > since_ts`.
   - If `since_ts` is `null` (first run on a legacy file): read only the **last 100 lines** of the file. This caps cold-start cost on projects with large pre-existing event logs.
3. Process the filtered events as described in the "Meta-divergence surfacing" subsection above.
4. After the sweep completes (whether or not any divergences were found), write the current ISO8601 UTC timestamp to `.agentic/.meta-divergence-last-sweep` (atomic: write to tmp, then `mv`). This timestamp becomes the `since_ts` for the next sweep.

**In-session scan pagination:** The in-session scan (at Phase 6 boundaries) uses the same pagination tracker. It reads only events with `ts > since_ts` and updates the tracker after completion. Both sweep points share the same `.agentic/.meta-divergence-last-sweep` file; the last write wins, which is correct because sweeps are serialized per session.

**No events missed:** Because `meta_review_complete` events are appended to the JSONL file with monotonically increasing `ts` fields, scanning `ts > since_ts` is exhaustive for new events. Events with `ts == since_ts` were already processed in the prior sweep and their `original_task_id` values are already in `.agentic/.meta-divergence-surfaced`.

**Legacy file handling:** The 100-line cap on first run means a single cold-start sweep is bounded. After that first sweep writes the tracker, all subsequent sweeps are incremental. If the file has fewer than 100 lines total, the first sweep processes all of them -- no events are skipped.

### Inspection CLI

`bin/ds-calibrate` is the queryable surface for calibration data:

```
ds-calibrate density   [--since <ISO8601>] [--task <unit>]
ds-calibrate divergence [--since <ISO8601>]
ds-calibrate help
```

`density` reads `.agentic/events.jsonl` (with `$AGENTIC_DIR` unset, run from a linked worktree, plus the primary checkout's hook spawn rows), filters Skeptic `spawn_complete` events, and prints findings-per-100-diff-lines aggregates plus a per-iteration breakdown. Each row is keyed on `data.unit_key` (the DS-178 unit-A calibration field), falling back to the event's `task_id` for older rows that predate it - the rendered/filtered `unit` column reflects whichever resolved. Spawns where `diff_lines` is `0` OR absent are excluded from the aggregate denominator; per-row output prints `N/A` in the density column for those rows, and prints `-` (never `0`) in the lines column when `diff_lines` is absent, distinguishing "not measured" from a real zero. When fewer than 10 spawns have been observed (after zero/absent-diff exclusion), the command prints `warming up: N/10 spawns observed; baseline not yet established.` to indicate that drift signals are not yet meaningful.

`divergence` reads `meta_review_complete` events and prints the divergence rate (Critical/Major/Minor missed counts and percentage of sampled spawns).

### Threat model

The deterministic counters and findings-density metrics are designed for **drift detection in a non-adversarial conductor relationship**. They are not cheating-prevention mechanisms. A conductor that wishes to mis-emit findings counts can do so; the threat model is operator self-deception over time, not adversarial spoofing. If the conductor itself is compromised, calibration data from that conductor is unreliable by construction - this is an explicit accepted limitation.

Cross-references: Section 5 (audit-note as primary rubber-stamp defense; calibration sampling as secondary backstop), Section 6 (findings classification feeding the counters), Section 11 (sign-off format that must be present for an event to be recorded with `signed_off: true`).
