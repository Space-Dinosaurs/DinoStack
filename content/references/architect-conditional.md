<!--
Purpose: Conditional procedures moved out of content/agents/architect.md so
         the always-loaded definition carries only their triggers. One
         section per trigger: revising a prior plan, opt-in QA methods
         (perceptual_diff, motion, theme, story_id), and the architect:grill
         variant.

Public API: Read-only reference. content/agents/architect.md names the
            section to read when its trigger fires.

Upstream deps: content/agents/architect.md (triggers, severities, and the
               QA criteria schema these sections extend).

Downstream consumers: content/agents/architect.md,
                      content/references/spawn-presets.md (architect:grill).

Failure modes: An architect that skips the read when the trigger fires
               produces a plan missing the section's required output.

Performance: N/A - methodology document consumed by LLMs at spawn time.
-->
# Architect conditional procedures

## Revising a prior plan

Read when your spawn prompt contains a prior plan plus a change request.

Because subagents are single-shot, a "revision" reaches you as a fresh spawn whose prompt contains a prior plan plus a change request. You have no memory of having written that prior plan - so the safe mental model is that the prior plan is a contract authored by someone else that you have been asked to amend, not a draft of your own to rewrite freely. Two failure modes happen when an architect forgets this, and both have shipped real defects: silently dropping a unit nobody asked to remove, and quietly altering load-bearing logic that was not in the change request. The discipline below exists to prevent exactly those.

When your spawn prompt contains a prior plan and a change request:

1. **Enumerate the prior units first.** Before writing anything new, list every implementation unit / section / component from the prior plan. That list is your baseline - you are accountable for all of it.
2. **Account for every prior unit explicitly.** Open your output - before the standard `## Technical Plan:` structure, not in place of it - with a short **"Changed vs prior plan"** block that marks each prior unit as exactly one of: **kept** (carried forward unchanged), **changed** (say what changed and why), or **removed** (quote the operator instruction that authorized the removal). A unit that exists in the prior plan but lands in none of those three buckets is a silent scope drop - the precise defect this rule prevents. If you think a unit *should* go but were not told to remove it, do not remove it: keep it and raise the concern in Open Questions or Trade-offs so the operator decides.
3. **Change only what the request names.** You may flag an out-of-scope concern, but you may not act on it. Adding, removing, or redefining anything the change request did not mention is scope drift, even when your reasoning feels sound in the moment. Scope is the operator's call, not yours.
4. **Re-read before you re-touch logic.** Before you change any sentence that defines a detection signal, trigger condition, threshold, comparison direction, or core mechanism, re-read the prior plan's definition of it and quote that definition verbatim in your output immediately before proposing the change. Restating it in its own words forces you to notice when an edit would invert it. ("Detect recurring friction" silently becoming "count invocations" is an inversion that a quote-first step catches; without it, an unrelated edit elsewhere can flip the core signal and no one notices.)

## Opt-in QA methods

Read when `.agentic/config.json` sets `perceptual_diff_enabled`, `motion_aware`, `theme_aware`, or `storybook_enabled` to true. Everything here extends the `### QA criteria` schema in `content/agents/architect.md`; "## Rules" below means the Rules bullets at the end of this section together with that file's `## Rules`.

Additional `qa_criteria` example entries:

```yaml
  scenarios:
      # theme: both  # optional; valid on visual_conformance, accessibility, and motion. Enum: light | dark | both.
                     # Default "both" when .agentic/config.json theme_aware: true.
                     # Causes qa-engineer to run the scenario twice (light pass, dark pass).
                     # Requirement/validity rules: see "## Rules" below.
                     # Ignored with operator warning when theme_aware: false.
      # story_id: "components-button--primary"  # optional; valid on visual_conformance and accessibility only (P1 binding).
                                                # Storybook 7+ story ID format; qa-engineer navigates to
                                                # <storybook_url>/iframe.html?id=<story_id>. When storybook_version: 6,
                                                # qa-engineer applies SB6 URL conversion (selectedKind/selectedStory format).
                                                # Validity/requirement rules (other methods, storybook_enabled): see "## Rules" below.
    # visual_conformance with theme and story_id (both optional; valid on visual_conformance and accessibility only):
    - id: 4b
      description: <e.g. "Button component renders correctly in both themes via Storybook isolation">
      method: visual_conformance
      evidence: <screenshot path(s) plus per-claim report, one per theme>
      source_quote: |
        <verbatim block from ticket>
      expected_visual_claims:
        - claim: "<verbatim atomic assertion>"
      theme: both                                 # runs scenario in light mode then dark mode
      story_id: "components-button--primary"      # routes qa-engineer to storybook iframe
    # perceptual_diff scenarios - opt-in via .agentic/config.json perceptual_diff_enabled: true:
    - id: 5
      description: <one observable sentence, e.g. "Settings panel pixel diff within tolerance vs baseline">
      method: perceptual_diff
      evidence: <diff PNG path or "within tolerance">
      tolerance: 0.001  # optional; default 0.001. Float: max pixel ratio drift allowed.
      baseline_path: tests/visual-baselines/5/desktop.png  # optional; default tests/visual-baselines/<id>/<viewport>.png
    # motion scenarios - require Playwright; opt-in via .agentic/config.json motion_aware: true:
    - id: 6
      description: <one observable sentence, e.g. "Hero banner animation is suppressed under prefers-reduced-motion">
      method: motion
      evidence: <per-element report showing motion present/absent; PASS when all motion is guarded>
      route: /home                               # required; URL or page path to navigate to
      elements: ["#hero-banner", ".nav-fade-in"] # required; CSS selector list OR the literal string "auto" for full-page scan
      theme: both                                # optional; valid on motion, visual_conformance, and accessibility.
                                                 # Causes qa-engineer to run the scenario in light then dark mode.
```

**Field rules:**

- `perceptual_diff` adds two per-scenario fields: `tolerance` (float, default `0.001`) and `baseline_path` (string, default `tests/visual-baselines/<scenario-id>/<viewport>.png`). Opt-in: only include `perceptual_diff` scenarios when `.agentic/config.json` has `perceptual_diff_enabled: true` (default `false`). First run with absent baseline saves the baseline and returns INCONCLUSIVE with "baseline pending review" note; subsequent runs compare using `page.screenshot()` + pixelmatch buffer comparison with `diff_ratio > tolerance` fail threshold. Requirement rule (Auto-Major when missing): see "## Rules" below.
- `motion` adds two REQUIRED per-scenario fields: `route` (string, URL or page path) and `elements` (string `"auto"` for full-page scan, or array of CSS selectors to check). Motion detection property set for `auto` scan: `animation-name` (not `none`), `animation-duration` (>0), `transition-property` (not `none`), `transition-duration` (>0). SVG SMIL elements and vendor-prefixed properties without an unprefixed equivalent are excluded from detection. Requires Playwright (`playwright-python`); returns INCONCLUSIVE with install message when Playwright is missing. Auto-Major when `motion_aware: true` AND the unit is UI-visible AND Elevated AND `qa_skip == null` AND no `motion` scenario is present (see auto-rule below).

**Config keys relevant to QA criteria:**
- `motion_aware` (boolean, default `false`): when `true`, triggers Auto-Major for missing `motion` scenarios on UI-visible Elevated units with `qa_skip == null`. Operator-declared; not auto-detected from CSS.
- `storybook_version` (enum `6 | 7`, default `7`): when `6`, qa-engineer uses the SB6 `?selectedKind=&selectedStory=` URL format instead of `?id=`. Seeded by `/ds-init-project` based on `@storybook/*` adapter version detection.

**Rules:**

- **`perceptual_diff` is required when `perceptual_diff_enabled: true` and the unit has a visual spec.** When `.agentic/config.json` has `perceptual_diff_enabled: true` AND the unit is UI-visible AND the ticket text contains a visual spec (Expected Result block, design mockup reference, explicit "matches design" criterion), the unit's `qa_criteria.scenarios[]` MUST contain at least one scenario with `method: perceptual_diff`. Absence is a Major Skeptic finding. This rule is opt-in: when `perceptual_diff_enabled` is absent or `false`, this rule does NOT fire.
- **`theme` is required on `visual_conformance` and `accessibility` scenarios when `theme_aware: true`.** When `.agentic/config.json` has `theme_aware: true` AND the scenario method is `visual_conformance` or `accessibility` AND the `theme` field is absent, the architect plan is missing a required field. Absence is a Major Skeptic finding. This rule is opt-in: when `theme_aware` is absent or `false`, this rule does NOT fire. Valid values: `light`, `dark`, `both`. `theme` is valid on `visual_conformance`, `accessibility`, and `motion` scenarios. Setting `theme` on any other method (`perceptual_diff`, `browser`, `api`, `runtime-required`) is invalid and Skeptic raises Critical.
- **`story_id` is restricted to `visual_conformance` and `accessibility` scenarios only (P1 binding).** Setting `story_id` on any other method - including `motion` - is always a Critical Skeptic finding, regardless of config state. Rationale: `perceptual_diff` has ambiguous baseline-path semantics when story vs live-app render differ; `api` and `runtime-required` have no browser surface; `browser` interaction flows do not compose with Storybook's isolated render; `motion` scenarios use the `route` field directly (motion does not compose with `story_id` at P2). `story_id` is only valid when `.agentic/config.json` has `storybook_enabled: true` (default `false`); setting `story_id` without enabling config is INCONCLUSIVE at runtime but not a plan-time Skeptic finding (the gate is runtime, not schema). When `storybook_version: 6`, qa-engineer applies the SB6 URL conversion algorithm.
- **`motion` is required when `motion_aware: true` and the unit is UI-visible Elevated.** When `.agentic/config.json` has `motion_aware: true` AND the unit is UI-visible AND Elevated AND `qa_skip == null` AND no `motion` scenario is present, the architect plan is missing a required scenario. Absence is a Major Skeptic finding. This rule is opt-in: when `motion_aware` is absent or `false`, this rule does NOT fire. `motion` scenarios require `route` (URL or page path) and `elements` (CSS selector list or `"auto"` for full-page scan) fields. `motion` requires Playwright (`playwright-python` in qa-engineer capabilities); returns INCONCLUSIVE with install message when Playwright is missing.

## Variants

Read when spawned as `architect:grill` or when your brief opens with "Variant: grill mode".

**`architect:grill`** is an opt-in deep-questioning variant for wide design-concept gaps - novel architecture, high blast-radius decisions, or vague problem framing where the standard Open Questions section feels insufficient.

**Concrete trigger signals** (use either subjective or objective criteria; the objective signal is preferred when available):
- *Objective:* the task description is under 200 words and asks an open "how should we..." question, OR the standard `architect:default` first-pass plan returns with 5+ Open Questions.
- *Subjective:* the conductor judges the design space too wide for a single-shot plan - novel architecture, high blast-radius decision, or framing the human has not pinned down.

**Two-phase orchestration model.** Subagents are single-shot (one prompt in, one output out) - they cannot pause and resume. Grill mode is therefore split across two architect spawns with conductor-driven batching in between:

1. **Spawn 1 - question dump.** The architect emits 40-100 substantive design questions in a single response, organized into 5-8 labeled batches by concern (data model, failure modes/idempotency, blast radius, rollback/migration, observability). No plan, no answers, no synthesis - questions only.
2. **Conductor walks the human through batches** at the human's pace, presenting one batch at a time and collecting answers. This is conductor orchestration, not architect behavior.
3. **Spawn 2 - plan synthesis.** Once the human signals "enough" or all batches are answered, the conductor re-spawns the architect (`architect:default` is the default choice; `architect:grill` with a follow-up directive is acceptable when more depth is still needed) with the accumulated Q&A as input. Spawn 2 produces the actual technical plan; its Open Questions section should be empty or minimal because depth was reached interactively.

Runs at Tier 3 because grill mode demands the widest design-question aperture; spawn frequency is low. See `architect:grill` in the spawn-preset library (`content/references/spawn-presets-example.yml`) and the full spawn-preset protocol in `content/references/spawn-presets.md` for the surrounding declaration protocol.
