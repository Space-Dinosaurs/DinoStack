<!--
Purpose: Detailed risk-classification reference blocks extracted from
         content/sections/04-risk-classification.md. Contains: the
         twenty-five-toggle project config catalog (behavioral toggles only),
         plus the unseeded `cache_keepalive` key;
         and the full Tier declaration detail including role-default
         tier table, model-param mapping, mandatory Tier-3 escalation (with
         enforce-tier.py hook note), frontmatter defaults, enforcement, and
         adapter-specific routing (Codex/Gemini, Pi/oh-my-pi, cross-harness
         teams).

Public API: Read-only reference document. Cross-referenced from:
            content/sections/04-risk-classification.md (inline pointers
            replacing each verbose block).

Upstream deps: content/sections/04-risk-classification.md (parent section;
               read that section first for risk levels, profiles, and
               signal table); content/references/planning-artifacts.md
               (canonical qa_default_skip definition).

Downstream consumers: conductor (reads config toggles before classifying
                      and spawning; reads tier table at every Elevated
                      spawn); content/sections/12-protocol-details.md
                      (Risk Classification Protocol Details entry);
                      bin/tests/test_role_default_tier_sync.py (pins the
                      Role-default tier table to agent frontmatter).

Failure modes: Prose reference; does not auto-execute. The project-config
               toggle descriptions here shadow the conventions.md version
               (which covers the same toggles from the conventions angle);
               both must stay in sync with .agentic/config.json defaults.

Performance: Standard.
-->

> Parent section: `content/sections/04-risk-classification.md`. Read that section first for the risk levels, profiles, and the full signal table.

## Config Toggle Catalog (behavioral)

### Project config (`.agentic/config.json`)

The conductor reads `.agentic/config.json` to resolve twenty-five project-level orchestration toggles before classifying and spawning (one, `qa_default_skip`, is reserved/inert - documented for schema completeness but does not currently alter behavior). The catalog below also lists a twenty-sixth key, `cache_keepalive`, which is read from the same file but deliberately not seeded. The file is **committed, not gitignored** (like `qa.md` / `deploy.md`), is seeded with defaults by `/ds-init-project`, and is optional - if absent, every toggle takes its default and behavior is unchanged.

- `debugger_on_failure` - boolean, default `false`. When `true` AND the path is Elevated, `/ds-implement-ticket` Phase 7 interposes a Debugger diagnosis step before each engineer fix pass on a quality-gate failure. A Trivial-path ticket never invokes the Debugger regardless of this toggle (the gate is `debugger_on_failure == true` AND Elevated; both must hold).
- `qa_default_skip` - reserved; documented for schema completeness; does not currently alter QA-gate behavior - canonical definition in `content/references/planning-artifacts.md` §`qa_default_skip (canonical definition)`. This entry is a cross-reference only; conventions.md likewise cross-references and neither redefines it.
- `model_profile` - enum (`default` | `budget`); **absent-key default: `"default"`**. Unrecognized values also fall back to `default`. When `budget`, the conductor passes a `model` param one tier below the tier the spawn would otherwise get, whether that is the role default or a requested tier (Fable -> `opus` for any `fable` request, Opus -> `sonnet`, Sonnet -> `haiku`, Haiku unchanged). **Carve-out:** `budget` NEVER applies to `security-auditor`, to a reviewer the Mandatory Tier-3 review escalation has elevated for this unit, to a Plan+ADR-tier authoring spawn, to the Tier 4 request at 2+ prior rework attempts (`content/references/ticket-rework.md`), or to a tier a project requires (below) - each keeps the tier it would get without `budget`, and the first three never drop below Tier 3. `budget` acts only through the spawn-call param; it never rewrites an agent's frontmatter `model:`.
- `auto_merge_on_ci_green` - boolean, default `false`. When `true`, `/ds-implement-ticket` Phase 12 squash-merges the PR after all CI checks pass, the PR is marked ready, and no reviewer has requested changes. The default `false` preserves typical team git workflow (draft -> CI -> ready -> reviewers -> human merges). Also governs the event-keyed "Auto-merge follow-through" rule (not scoped to `/ds-implement-ticket`) - full three-mechanism detail, verified against the code: `content/references/conventions-detail.md` §Auto-merge follow-through.
- `capability_preflight_mode` - enum (`advisory | blocking`); default `blocking` as of P2 (all agent manifests are populated). The conductor reads this before every Agent spawn to decide whether missing required capabilities warn-and-proceed (`advisory`) or halt the spawn (`blocking`). Canonical reference: `content/references/capability-preflight.md`.
- `perceptual_diff_enabled` - boolean, default `false`. Opt-in for the `perceptual_diff` QA scenario method; when `true`, qa-engineer runs Playwright `page.screenshot()` + pixelmatch comparison against committed baselines.
- `theme_aware` - boolean, default `false`. Opt-in for per-theme QA tuples; when `true`, qa-engineer runs `visual_conformance` and `accessibility` scenarios in both light and dark themes and reports per-(scenario x viewport x theme) results. The conductor reads this toggle when inspecting `qa_criteria` to determine whether theme enforcement auto-Major rules apply.
- `storybook_enabled` - boolean, default `false`. Opt-in for `story_id` on `visual_conformance` and `accessibility` scenarios; when `true`, qa-engineer targets the Storybook iframe for isolated component verification. Requires Storybook 7+; init-project sets the related `storybook_url` config key when SB7+ is detected.
- `motion_aware` - boolean, default `false`. Opt-in for the `motion` scenario method auto-Major Skeptic rule; when `true`, qa-engineer runs CDP-emulated reduced-motion checks per scenario.
- `storybook_version` - enum (`6 | 7`), default `7`. Selects Storybook URL format for `story_id` scenarios; `6` uses `?selectedKind=&selectedStory=` format. Set automatically by init-project.
- `commit_telemetry` - boolean, default `true`. When `true`, `/ds-implement-ticket` Phase 8 commits the per-developer session-log file (`.agentic/session-log/<developer_id>.jsonl`) as a separate commit on the PR branch, enabling cross-developer team visibility via `ds-cost team` after pull. Set to `false` to opt out of telemetry commits on this project.
- `knowledge_commit_on_pr` - boolean, default `true`. When `true`, `/ds-implement-ticket` Phase 11e commits any changed `MEMORY.md`, `decisions.md`, `.agentic/learnings.md`, `AGENTS.md`, and `.agentic/tracking.md` onto the ticket's PR branch (checkout-free, via a temporary index plus `commit-tree`), so a session's durable knowledge ships with the work that produced it. Set to `false` as a kill switch: the phase pushes operator-authored markdown onto a branch whose checks have already passed, which re-runs CI at a point where no phase revisits a red result.
- `knowledge_commit_exclude` - list of strings, default `[]` (empty, no built-in entries). Each entry must EXACTLY match one of the five knowledge-commit candidate-set strings - `MEMORY.md`, `decisions.md`, `.agentic/learnings.md`, `AGENTS.md`, `.agentic/tracking.md` - to exclude that file from Phase 11e and `/ds-wrap` Part G commits; an entry that does not match any of the five is a silent no-op. Absent/malformed config is treated as an empty list (nothing excluded). Set by editing `.agentic/config.json` directly - not exposed via the settings CLI (same as its sibling `knowledge_commit_on_pr`). DinoStack's own repo sets this locally (gitignored, never committed) to `["AGENTS.md"]` to preserve the 2026-08-11 operator decision that session learnings never write to AGENTS.md here.
- `deferred_wrap_daemon` - boolean, default `false`. Opt-in for the daemon-driven deferred-wrap workflow; when `true`, an out-of-session daemon picks up deferred `/ds-wrap` jobs, tuned by the `deferred_wrap_*` related keys (`deferred_wrap_idle_minutes`, `deferred_wrap_heartbeat_seconds`, `deferred_wrap_timeout_minutes`, `deferred_wrap_inprogress_reclaim_minutes`, `deferred_wrap_pending_ttl_days` - see `content/rules/conventions.md` §Project Config). The default `false` preserves the in-session synchronous `/ds-wrap` behavior.
- `abdication_guard_enabled` - boolean; requires an explicit `true` to run (absent/malformed config = guard does not fire; the shipped template and `/ds-init-project` set it). When active, a Stop hook detects four shapes of conductor abdication - a permission-seeking interrogative, a surface-and-proceed default announced and then not acted on, a prose co-equal ballot in an `## Operator decisions` block, or a recommended item there without a `[stop: <label>]` tag - and blocks the stop, injecting a directive. Mechanizes the Proactive autonomy / default-and-proceed rule in §Delegation. Set to `false` to opt out once enabled. See `content/rules/conventions.md` §Project Config for full semantics.
- `skill_candidate_detection` - boolean, default `true`. Master toggle for the skill-candidate detector. When `true`, the Stop hook scans `.agentic/events.jsonl` and `.agentic/learnings.md` for recurring friction patterns and writes candidates to `.agentic/skill-candidates.md`; the conductor emits a session-start notice when new candidates are found (Layer 1). When `false`, the detector exits immediately and all layers are dark. Set to `false` to opt out of skill-candidate tracking entirely.
- `skill_candidate_nudge` - boolean, default `false`. Layer-2 opt-in. When `true` AND `skill_candidate_detection` is `true`, a `PostToolUse(Task)` hook emits an in-session nudge the first time a domain crosses the candidate threshold during the current session. Requires the master toggle to be enabled; `skill_candidate_nudge` alone has no effect. Default `false` (matches the `deferred_wrap_daemon` opt-in precedent).
- `ticket_driven` - enum (`off` | `offer` | `require`). Controls whether the conductor creates a tracker ticket before spawning any subagent (exemptions apply) on net-new work. **Absent-key resolution:** when absent, effective value is `offer` when `TRACKER != none` and `off` when `TRACKER == none` - explicit value always wins. `offer`: surface-and-proceed before first-spawn (exemptions apply); operator can reply STOP to skip. `require`: hard gate - no subagent spawns before a ticket exists (exemptions apply); create failure surfaces and waits. `off`: gate disabled. Existing-ticket arrivals and `TRACKER=none` projects are always exempt. Cross-ref: `content/commands/ds-implement-ticket.md` §Tracker Create Helper, `content/sections/02-delegation.md` §Ticket-offer gate. Any other ticket needs an explicit operator yes: `content/references/delegation-detail.md` §Follow-up Ticket Creation Discipline.
- `rework_detection` - boolean, default `true`. Absent key resolves to `true`. When `false`, disables the Phase 9 ledger write, the Phase 1 detection read, the operator notice, the `/ds-ticket-triage` badge, and the escalation (risk floor and Tier-4 bump) - the feature goes fully dark with one flag. Canonical reference: `content/references/ticket-rework.md` §Config toggle.
- `pending_merge_sweep` - boolean, default `true`. Absent key resolves to `true`. Controls the session-start pending-merge sweep that pushes the dev-complete transition (`TRACKER_STATE_DEV_COMPLETE`, which defaults to the resolved `TRACKER_STATE_DONE` value) to the tracker once a ticket's PR merges; set `false` to disable.
- `tracker_state_diagnostic` - boolean, default `true`. Controls whether the tracker writeback subagent emits a live diagnostic naming currently-available states when a configured `TRACKER_STATE_*` name cannot be used; set `false` to disable.
- `turn_shape_guard_enabled` - boolean, default `true` (absent key resolves to on - the inverse of the abdication guard's fail-open-to-inactive default). Controls the Stop hook (`hooks/enforce-turn-shape.py`) that checks the conductor's final turn against the fixed-shape/warranted-turn rule. As of DS-156 this is NOT uniformly advisory: `_execution_prose_flag` (structural shape of a non-Answer turn) is BLOCKING and can block the stop; `_decision_item_sprawl_flag` (operator-decisions per-item shape) remains advisory-only and only logs. As of DS-ANSWERFIRST the zero-warrant status-only check (`_status_only_flag`) is RESTORED to this hook and BLOCKING - it fires only when all three of: zero warrants, the turn is not the first assistant turn following a genuine operator message (so it follows a tool result, a background task-notification, or the conductor's own prior turn - a transcript-POSITION predicate, not a test of the operator's grammar or message length), and the message is not answer-shaped prose. The same ticket added `SLOT_LINE_MAX_COUNT` (3), a blocking count and duplicate-label bound on the general branch's status slot lines (the sole-stoppage branch's `Waiting:` count stays unbounded). Two prior checks remain retired from this hook: the answer relevance check (`_answer_relevance_flag`, opening-preamble/closing-recap) and the whole-message turn-volume check (`_turn_charge`/`_volume_flag`). Their always-loaded carrier is the kernel paragraph in `content/sections/02-delegation.md` - NOT the `dinostack` Claude Code output style (`content/output-styles/dinostack.md`), which `.claude/install.sh` installs but never selects; DS-171 assumed that style was always injected and it was not, which is why those rules ran on no harness until this ticket. The style stays a real secondary carrier once selected via `/config`, and additionally carries two rules with no hook-mechanized form: self-narrating candor, and editorial addenda (the ban on any conductor-selected item that carries none of the four turn warrants, in any position in the turn and whether or not it is bundled - a labelled package of such observations is the canonical form, not the boundary). Set to `false` to opt out of the surviving hook checks; also disable per-session via `AE_TURN_SHAPE_GUARD_DISABLE=1`. Canonical reference: `content/references/conductor-turn-format.md`.
- `cache_keepalive` - boolean, default `false` (opt-in); deliberately not seeded and not one of the twenty-five (absent key resolves to off; only a literal `true` enables it, and `~/.claude/agentic-engineering.json` is the machine-wide fallback); `AE_CACHE_KEEPALIVE_DISABLE=1` disables it per-session even when enabled. Governs the UserPromptSubmit prompt-cache keepalive (`hooks/cache-keepalive.py`, Claude Code only) for idle conductor sessions: a session-only 20-minute cron that keeps the 1h prompt cache warm, then, after 2h idle with no subagent in flight, wraps the session (in the `auto` or `bypassPermissions` permission mode; in `default` and `acceptEdits` the wrap's Bash calls were measured to stop at a permission prompt, so in every mode outside those two the cron only deletes itself) and leaves it open for the operator to exit. Details: `docs/configuration-reference.md` (Cache keepalive).
- `worktree_read_guard_exemptions` - list of strings, default `[]` (empty, no built-in entries). Each entry is a path prefix relative to the primary checkout root; a `Read` target whose normalized-relative-path starts with an exempt prefix (path-segment aware) is allowed even when it would otherwise be flagged as a worktree-isolated subagent reading outside its own worktree. Read by `hooks/enforce-worktree-read.py` (PreToolUse(Read) guard, DS-150); absent/malformed config is treated as an empty list. Disable the guard entirely per-session via `AE_WORKTREE_READ_GUARD_DISABLE=1`.
- `worktree_write_guard_exemptions` - list of strings, default `[]` (empty, no built-in entries). SEPARATE from `worktree_read_guard_exemptions` - writes carry a different risk profile than reads. Each entry is a path prefix relative to the primary checkout root; a `Write`/`Edit`/`MultiEdit` target whose normalized-relative-path starts with an exempt prefix (path-segment aware) is allowed even when it would otherwise be flagged as a worktree-isolated subagent writing outside its own worktree. Read by `hooks/enforce-worktree-write.py` (PreToolUse(Write/Edit/MultiEdit) guard); absent/malformed config is treated as an empty list. Disable the guard entirely per-session via `AE_WORKTREE_WRITE_GUARD_DISABLE=1`.
- `memory_shard_mode` - boolean, default `false` (opt-in). Ships inert as of DS-221 Unit 1: the memory-shard compiler (`bin/ds-memory-shard`, `hooks/lib/memory-shard.js`) exists and splits/regenerates `MEMORY.md` against `.agentic/memory-shards/`, but nothing reads this toggle. Capture writers route through shards only in a two-tier project, detected from shard state (`bin/ds-memory-capture`). Full semantics: `content/references/memory-shard-convention.md`.

## Tier Declaration Detail

### Tier declaration

Conductors declare the model tier at spawn time to route lightweight tasks to lower-depth models and critical reviews to maximum-reasoning-depth models. Tier is declared in the same block as Risk, immediately below the Risk line.

**Declaration format:**
```
Risk: Elevated - security adversarial brief
Tier: 4  (mandated security review; falls back to Tier 3 opus when fable is not allowed)
Spawning security-auditor.
```

**Tier is a required field of the spawn declaration.** Every Elevated spawn carries a `Tier:` line directly below `Risk:`. The conductor either (a) names a tier explicitly with a justification, or (b) writes `Tier: <n> (role default)` to consciously accept the spawned agent's role-default tier from the Role-default tier table below. "Forgetting" to think about tier is no longer available: an Elevated declaration with no `Tier:` line is malformed. Role defaults follow the Role-default tier table below. Also put the `Tier: <N>` line near the top of the spawn prompt, so the spawn telemetry hook records the request as declared (`requested_tier_source: prompt`) rather than inferred from the agent's `model:` default (`content/references/events-log.md` Telemetry v2).

**Model param mapping (Claude Code):**

| Tier | Claude Code `model` param | Use when |
|---|---|---|
| 1 | `model: "haiku"` | Bookkeeping and shallow mechanical work: existence checks, simple reads, format-only operations |
| 2 | `model: "sonnet"` | Gather/execute roles whose output an Opus agent re-checks |
| 3 | `model: "opus"` | Output acted on without independent re-verification |
| 4 | `model: "fable"` | Top tier: mandated Tier-3 reviews when available, rework at 2+ prior attempts, a role or task class a project requires at Tier 4 |

**Tier resolution and fallback.** Tiers are provider-neutral; each harness maps the tiers it has (Claude Code: the table above; Codex/Gemini: the tier-map; Pi/omp: role-models). A requested tier resolves to that tier's model when the provider has one and it is allowed (Claude Code: the effective `availableModels` key is absent or lists it); otherwise to the highest allowed tier below it (4 -> 3 -> 2 -> 1). Resolution never goes upward and never fails a spawn for lack of a tier. A floor of "Tier 3 or above" is met by any result at or above it; only a result below a floor makes the conductor surface to the operator instead of spawning. When the resolved model differs from the request, note it on the `Tier:` line, e.g. `Tier: 4 (resolved: opus - fable not allowed)`. To resolve, run `bin/ds-models --resolve-tier <N> [--floor <F>] --harness claude|codex|gemini` (pass `--harness`; it is detected only in Claude Code and Codex, and an undetected harness exits 2): it prints that `Tier:` line, reads the effective `availableModels` (Claude Code; it cannot read MDM or server-managed settings, so pass `--available-models` when those set the allowlist) or the tier-map (Codex/Gemini), and exits 3 when the result is below the floor.

**Project tier requirements.** A project may require a tier for a role or task class in its own `AGENTS.md` or project skill (e.g. "first builds of a promo film are Tier 4"); the conductor declares that tier, resolves it by the fallback rule above, and `model_profile: budget` never lowers it. A project requirement can raise a spawn's tier but never lowers a mandated Tier-3-or-above floor (Mandatory Tier-3 review escalation and Plan+ADR-tier authoring floor, below); on Claude Code `hooks/enforce-tier.py` backstops those floors.

**Mandatory Tier-3 review escalation.** When a unit is Elevated AND matches any of the following signals, the Skeptic (or security-auditor) reviewing that unit MUST be Tier 3 or above (`opus`, or Tier 4 `fable`), regardless of the agent's role default or the project `model_profile`:
- security, auth, crypto, payments, or secrets
- irreversible operation: delete, migration, schema change, force push
- novel architecture constraining future choices
- high blast radius / shared-utility change (that term as defined in `content/sections/04-risk-classification.md` §Elevated routes), or, regardless of blast radius, a diff that authors or edits an LLM prompt, a confidence/quality/safety gate or its threshold, or sourcing/editorial policy logic
- release, deploy, or production-state change

This reuses the Elevated risk-signal vocabulary above. On these review spawns the conductor requests Tier 4: pass `model: fable` when the effective Claude Code settings `availableModels` key is absent or lists fable; otherwise pass `model: opus` (the Tier 3 fallback) - both satisfy the floor; `bin/ds-models --resolve-tier 4 --floor 3 --harness claude` makes this choice. `model_profile: budget` NEVER downgrades a mandated-Tier-3 Skeptic. An `availableModels` allowlist that excludes a requested model silently drops it and the agent inherits the session model, so the conductor surfaces to the operator only when resolution lands below Tier 3 (neither `fable` nor `opus` available), rather than proceed on an inherited model. On Claude Code this rule is mechanically backstopped by `hooks/enforce-tier.py` (escalate-only, fail-open): it denies an explicit sub-Tier-3 `model` param on a mandated-Tier-3 review spawn (security-auditor always; skeptic when the brief matches an escalation signal) - the accept set is `opus` or `fable` (DS-226), both satisfying Tier 3 or above. It backstops four of the five signal categories - the novel-architecture signal is not keyword-detectable, and the hook guards the spawn-call param only, not the `CLAUDE_CODE_SUBAGENT_MODEL` env override.

**Plan+ADR-tier authoring floor.** The architect, adr-generator, or product-discovery authoring a Plan+ADR-tier unit (`content/references/planning-artifacts.md` §Trigger table) stays at Tier 3 or above - `model_profile: budget` never downgrades it, and on Claude Code `hooks/enforce-tier.py` denies an explicit sub-Tier-3 `model` param on such a spawn whose brief names an ADR/architecture marker (best-effort).

Opus for agents whose output is acted on without independent re-verification; Sonnet for gather/execute roles whose output a downstream Opus agent re-checks; Haiku for bookkeeping.

**Role-default tier table (committed; each agent's frontmatter `model:` MUST agree with this table).**

| Agent | Default tier | Claude `model:` | Rationale |
|---|---|---|---|
| skeptic | 3 | opus | Adversarial review quality binds correctness |
| security-auditor | 3 | opus | Spec-mandated Tier 3; threat-model depth |
| architect | 3 | opus | Plans are built on without re-derivation |
| engineer | 3 | opus | Implementation ships once reviewed; fewer loops |
| debugger | 3 | opus | Root cause drives the fix directly |
| orchestration-planner | 3 | opus | Decomposition shapes every downstream unit |
| product-discovery | 3 | opus | Requirements synthesis others build on |
| adr-generator | 3 | opus | ADRs constrain future choices |
| qa-engineer | 3 | opus | Final runtime verdict; no re-check after it |
| perf-analyst | 3 | opus | Performance findings acted on directly |
| investigator | 2 | sonnet | Terrain mapping; Opus consumers re-read; escalate to Tier 3 for novel or large blast radius |
| dependency-auditor | 2 | sonnet | Dependency review; findings re-checked downstream |
| adr-drift-detector | 2 | sonnet | Compliance audit; findings re-checked downstream |
| release-orchestrator | 2 | sonnet | Release execution; escalate the reviewing Skeptic per the rule above |
| learnings-agent | 2 | sonnet | Mandatory-trigger capture |
| learning-extractor | 1 | haiku | Bookkeeping: pattern extraction |
| wrap-ticket | 1 | haiku | Bookkeeping: session wrap |
| goal-condition-evaluator | 1 | haiku | Cheap per-turn stop-condition check for open-goal loops; gates continuation only, never correctness/safety (see trigger-catalog.md yolo-guard) |

Tier 1 (haiku) default owners are the three bookkeeping roles above; for every other role Tier 1 is opt-in per spawn for shallow mechanical tasks.

**Small-unit Tier-2 Skeptic carve-out.** When a unit meets the simple/targeted-unit mechanical metric (`content/sections/04-risk-classification.md` §Simple/targeted unit (mechanical metric)) AND matches none of the 5 Mandatory Tier-3 signal categories above, the conductor MAY declare `Tier: 2 (small-unit nudge)` for the reviewing Skeptic instead of accepting the unconditional Opus role default. The declaration stays visible in the `Tier:` line at spawn time, same as any other tier declaration. This is a loop-cost lever only - it never widens what classifies as Low or Trivial, and the Skeptic still runs.

The 5 Mandatory Tier-3 signal categories are untouched by this carve-out and still force Tier 3 or above unconditionally, including for the Skeptic reviewing that unit: security/auth/crypto/payments/secrets, irreversible operations, novel architecture constraining future choices, high blast radius / shared-utility change (read with the clarification in the bullet list above, which is the definition), and release/deploy/production-state change. Do NOT route this carve-out to Tier 1/Haiku - Tier 1 is defined above as existence-checks/format-only and routing a Skeptic review there would gut review depth. The floor for this carve-out is Tier 2, never Tier 1.

**Frontmatter defaults and the model param.** Each agent's frontmatter `model:` encodes its role-default tier. Resolution precedence (Claude Code): `CLAUDE_CODE_SUBAGENT_MODEL` env var > spawn-call `model` param > frontmatter `model:` > inherited session model. Therefore:
- To accept an agent's role default, the conductor OMITS the `model` param; the frontmatter supplies the model (a skeptic spawn with no param runs Opus).
- To OVERRIDE for a specific spawn (upgrade a Tier-2 agent to Tier 3, or request Tier 4 (`fable`) for a mandated-Tier-3 review), the conductor passes an explicit `model` param, which wins.
- Every agent declares an explicit frontmatter `model:` so an omitted param is always correct and a Sonnet-intended agent never silently inherits Opus from an Opus session.
- Budget mode: see `model_profile` above (one tier below the tier the spawn would otherwise get, via the param only).

**Enforcement:** The tier declaration is not self-executing. Writing `Tier: 3` does not change the model. The conductor must also pass the corresponding `model` param in the Agent tool call. A declaration without the tool call param produces role-default behavior regardless of what is written in the text block. The declaration serves as self-documentation and review evidence; the param is the enforcement mechanism. On Pi/omp with `role-models.yml` present and a reviewer strategy that depends on author identity (`distinct-from-author`), the conductor records, in-context, the model string it used for each engineer/architect spawn, and passes that author-model into the subsequent skeptic/security-auditor spawn so the reviewer-diversity strategy can resolve. This is in-context state only - no new state file.

**When to declare Tier 1:** task is clearly shallow - existence checks, simple file reads, format validation, lightweight synthesis. Only go Tier 1 when confident the output quality floor is not a concern.

**When to escalate:** upgrade a Tier-2 role to Tier 3 (or Tier 4) when the task demands maximum reasoning depth - security adversarial review, complex architecture design with novel tradeoffs, full blast-radius analysis across a large unknown codebase. Include a justification parenthetical.

**Codex/Gemini:** If `~/.agentic/tier-map.yml` (or a project-local `.agentic/tier-map.yml`) exists, the conductor resolves tier to a model name from that file and passes `--model <name>` on the CLI invocation. If neither file exists, the conductor omits `--model` entirely and the CLI uses its session default - there is no hardcoded fallback model list anywhere in the repo or adapters. Tier routing for Codex/Gemini is fully opt-in; users author the tier-map file themselves. See `content/references/tier-map-example.yml` for the format. A tier the map lacks resolves by the fallback rule above.

**Pi / oh-my-pi (role-models layer):** On the Pi and oh-my-pi harnesses an additional opt-in layer maps each role -- and the adversarial reviewer -- to a concrete model. If `~/.agentic/role-models.yml` (or project-local `.agentic/role-models.yml`) exists, the conductor resolves the spawn's `model`, `effort`, and `reasoning` fields from it: `roles[<role>]` for forward roles (scalar string or `{model, effort, reasoning}` mapping; the conductor forwards only the keys that are set), and a reviewer-diversity strategy (`distinct-from-author` / `round-robin` / `by-task`) for `skeptic` / `security-auditor` spawns so the reviewer runs on a different model than the author. The explicit `roles[<role>]` model wins over the Tier-implied model on collision (operator intent), and the conductor notes the override. If neither file exists, the conductor omits the fields and Pi uses its session defaults -- there are no hardcoded model IDs. To seed the file, run `bin/ds-configure`: the wizard asks you per role and ranks the model names you supply using the hint dictionaries in `bin/ds-models`. See `content/references/role-models.md` for the schema and resolution algorithm, and `content/references/model-discovery.md` for the per-role ranking heuristics and selection paths.

**Cross-harness teams (opt-in, independent of role-models; any harness):** This layer is independent of the Pi/omp role-models layer above; it works on any conductor harness (Claude, Codex, Gemini, Kimi, Pi, omp, or any other). When `team.yml` is present and `enabled: true`, the conductor may dispatch Workers to entirely different CLI harnesses (codex, gemini, cursor-agent, kimi, pi, omp, opencode, copilot, claude-as-worker) rather than spawning native subagents. The role resolution, Tier declaration, and spawn-preset mechanism above all apply before dispatch; collected worker output re-enters the existing Skeptic/QA gates unchanged. See `content/references/cross-harness-teams.md` for the decision rule, `team.yml` schema, self-containment guard, and per-harness dispatch table.
