<p align="center">
  <img alt="DinoStack" src="docs/images/dinostack-logo-banner.svg" width="360">
</p>

# DinoStack

A portable package of the agentic engineering protocol for AI-assisted software development. It provides a structured delegation model, risk classification, adversarial review loops, code quality gates, git workflow conventions, and named agent definitions.

Repositories kept for documents work too, with or without a Git remote: notes and decks are written in place, with the usual review and no Git setup.

This system is designed to evolve. As AI tooling matures and teams discover better patterns, the rules, agents, and workflows change with them. Nothing here is final - treat it as a living system, not a finished product.

**Live docs:** https://docs.dinostack.ai/

## Updating

Run `ds-update` from anywhere, no arguments.

| Path                | Command                          | When                                                                                                             |
| ------------------- | -------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Shell (recommended) | `ds-update`                 | Default; from any directory, no TTY                                                                              |
| In-session          | `/ds-update`                     | Inside Claude Code, any project                                                                                  |
| TUI                 | `./update.sh`                    | Interactive adapter selection                                                                                    |
| CI / scripts        | `git pull && ./install-all.sh`   | Non-interactive                                                                                                  |
| Repair drift        | `ds-doctor --fix`           | Fix broken symlinks/hooks (e.g. after moving the repo)                                                           |
| Check cross-harness | `ds-doctor --cross-harness` | Validate team.yml / role-models.yml, referenced harnesses, and model handles (add `--json` for machine output) |
| Free disk space     | `ds-disk`                   | List aged agent temp dirs and large items; `--sweep` deletes only the aged, unheld temp dirs                  |
| Heavy runs          | `ds-heavy <command>`        | Run a full test suite or build one at a time per machine; a second one waits and names the holder             |
| Work in another repo | `ds-worker prepare`     | Reserve a worktree of another repository for one approved worker; `ds-worker release ID` ends it             |

After `ds-update`, the first ordinary prompt in an active Claude Code or Codex chat records a baseline. Later prompts automatically request a reread of changed guidance sections. For earlier changes or a full reread, send **DinoStack refresh** as the entire message. See [Refreshing an open session](docs/updating.md#refreshing-an-open-session).

Bootstrap is guarded against creating a second clone - if an existing install is detected it aborts and prints the update-in-place command.

Full details: [docs/updating.md](docs/updating.md).

Every `ds-*` CLI (e.g. `ds-update`, `ds-doctor`, `ds-cost`) has a permanent
`agentic-*` compat alias (e.g. `agentic-update`) - both names invoke the same
binary and behave identically. `ds-*` is the current primary name; the
`agentic-*` form is kept indefinitely for existing cron jobs and shell
aliases.

## Getting started

### One-liner install (quickest)

```bash
curl -fsSL https://docs.dinostack.ai/install.sh | bash
```

This clones the repo into `DinoStack/` inside your current directory, runs the installer, and writes the install path to `~/.agentic/agentic-engineering-config.json` so `./update.sh` and the `/ds-update` command know where to find it.

> **Note:** if the one-liner clone fails (e.g. network or auth issue), the script automatically falls back to SSH.

**Custom install location:** set `AE_DEST_DIR` before running. The default is `<current directory>/DinoStack`.

> **Folder naming:** both the one-liner and a plain `git clone` land in `DinoStack/`. Use `AE_DEST_DIR` to install elsewhere.

```bash
# Install to ~/tools/DinoStack instead of the current directory
curl -fsSL https://docs.dinostack.ai/install.sh | AE_DEST_DIR=~/tools/DinoStack bash
```

**Pass flags through to the installer** (e.g. to set activation mode without prompts):

```bash
curl -fsSL https://docs.dinostack.ai/install.sh | bash -s -- --mode=opt-in
```

### Manual / SSH install

```bash
git clone git@github.com:Space-Dinosaurs/DinoStack.git && cd DinoStack && bash bootstrap.sh
```

Or clone, cd in, and start Claude Code to let the agent run the installer interactively:

```bash
git clone git@github.com:Space-Dinosaurs/DinoStack.git
cd DinoStack
claude
```

Then ask your agent:

```
Install DinoStack
```

The agent runs the installer, walks you through optional tool setup, and keeps existing customizations intact.

### How to know it's working

Once installed, start Claude in any project and give it a task. The system activates automatically for engineering work - there's nothing extra to configure or enable.

You'll see the agent narrate its routing decisions as it goes:

```
Routing this through orchestration-planner first...
Spawning architect to produce a plan...
Handing the architect's plan to engineer...
Handing off to skeptic for adversarial review...
Spawning debugger on the failing test...
QA engineer verifying acceptance criteria in the browser...
```

If you see none of this, the task needed no shippable edit (a read, an answer, a status check) and was handled without spawning subagents. That's the protocol working correctly on a cheap task - not a sign that it's off.

**Or install manually via install.sh directly:**

```bash
git clone git@github.com:Space-Dinosaurs/DinoStack.git
cd DinoStack
bash .claude/install.sh
```

For other tools (Cursor, Codex, Gemini, Kimi Code CLI, OpenCode, Pi coding agent, Pi oh-my-pi, Hermes, OpenClaw, VS Code Copilot), see the install instructions in each adapter's README.

## Multiple profiles

If you run several isolated tenant config dirs per tool (e.g. `~/.claude-projectA`, `~/.codex-projectB`), install into them without relocating shared state. Every harness `install.sh` accepts `--config-dir=<dir>` (or the `AGENTIC_CONFIG_DIR` env var); only the per-harness config directory moves, while shared user state (`~/.agentic`, `~/.local/bin`, `~/.claude.json`) always stays in the real `$HOME`.

The Claude installer additionally honors `CLAUDE_CONFIG_DIR`, the variable Claude Code itself reads,
so an install made on a host with that variable set is visible to the harness it was made for.
Precedence is `--config-dir` > `AGENTIC_CONFIG_DIR` > `CLAUDE_CONFIG_DIR` > `~/.claude`. It ranks
below the other two because it states where the harness *reads*, not a request to relocate
DinoStack's own state: unlike the flag and `AGENTIC_CONFIG_DIR`, it does not move
`agentic-engineering.json` out of `$HOME/.claude` and does not switch developer identity to profile
scope. When the target config dir bridges to another tree by symlink, the installer writes through
to the real file; a link resolving outside `$HOME` is refused.

Codex has one activation-path exception for tenant isolation. Its default activation config is
`$HOME/.claude/agentic-engineering.json`. For a redirected Codex config directory, activation
moves into that selected directory as `agentic-engineering.json`; runtime precedence is
`AGENTIC_CONFIG_DIR` > `CODEX_HOME` > default. A redirected Codex install does not validate,
create, or mutate `$HOME/.claude`.

```bash
# one profile, one harness
bash .claude/install.sh --config-dir=$HOME/.claude-<tenant>

# discover existing profiles from disk and reinstall all of them
./scripts/install-profiles.sh

# explicit tenant list (still supported)
./scripts/install-profiles.sh \
  --tenants="acme beta" \
  --harnesses="claude codex omp pi"

# create a new profile and install into it (opt-in, gated by a pre-flight check)
./scripts/install-profiles.sh --create-profile=<tenant>

# check whether a new profile can be created without creating anything
./scripts/install-profiles.sh --create-profile=<tenant> --check-only
```

By default `install-profiles.sh` discovers tenants from existing `~/.<harness>-*` directories on disk, so it works for any tenant names. It never creates new profile directories unless you explicitly pass `--create-profile=<tenant>`. That path is gated by a pre-flight check that reports `creatable: yes/no` before creating anything, and it refuses to create a directory that already exists. Pass `--no-cursor` to skip the global Cursor install; extra flags (`--mode=`, `--profile=`, `--dry-run`) are forwarded to each harness installer.

## Installation modes

DinoStack supports two global activation modes, chosen at install time and persisted in `~/.claude/agentic-engineering.json` by default
(redirected Codex installs use `<selected-config>/agentic-engineering.json`):

- **`opt-out` (default)** - the methodology is active in every project unless the project's root `AGENTS.md` contains the line `agentic-engineering: opt-out`. Best for most users: the protocol runs everywhere, and individual projects can opt out.
- **`opt-in`** - the methodology is installed but dormant; it only runs in projects whose root `AGENTS.md` contains the line `agentic-engineering: opt-in`. Best for trying the protocol in one project before rolling it out everywhere.

**Choosing a mode at install:** the installer prompts interactively. Accept the default (`opt-out`) with Enter, or pick `2` for `opt-in`. You can also pass the mode non-interactively:

```
bash .claude/install.sh --mode=opt-in
bash .claude/install.sh --mode=opt-out
```

The following flags work for all adapters (`.claude`, `.cursor`, `.codex`, `.gemini`, `.opencode`, `.pi`, `.omp`, `.kimi`, `.hermes`, `.openclaw`, and `.copilot`) - default installations share the config; redirected Codex installations keep their own:

```
bash .claude/install.sh --identity=<handle>   # set developer identity (GitHub handle) non-interactively
bash .claude/install.sh --no-identity          # skip the developer-identity prompt
bash .claude/install.sh --dry-run             # preview symlink, CLAUDE.md managed-block update, and repo_dir changes; hook, build, and permission phases still execute
```

**Changing mode later:** rerun any adapter's installer with `--mode=<value>` to overwrite the config, or edit the selected installation's `agentic-engineering.json` directly.

## Recommended permissions

Agents need uninterrupted access to Bash, Edit, and Write - constant permission prompts break agent flow and cause subagents to stall. The Claude Code installer offers to configure `bypassPermissions` mode in `~/.claude/settings.json`:

- `defaultMode: "bypassPermissions"` - agents use tools without prompting
- **Allow list** - `Bash(*)`, the bare `Write` and `Edit` tool rules, and path-scoped `Edit(~/.claude/**)` / `Edit(~/.claude/projects/**)` rules. Only `Edit(path)` rules are matched by Claude Code's file-permission checks - path-scoped `Write(path)` rules are ignored and are migrated out of existing settings that already have the bare `Write` rule (left in place otherwise)
- **Deny list** (safety net for destructive commands) - `git push --force`, `rm -rf`, `git reset --hard`, `git clean -f`, `sudo rm`, `dd if=`, `shutdown`, `reboot`
- **Additional directories** - `~/.claude/projects` for cross-session context

The deny list merges with any existing deny rules. See [.claude/README.md](.claude/README.md#permissions) for details and [.cursor/README.md](.cursor/README.md), [.codex/README.md](.codex/README.md), [.gemini/README.md](.gemini/README.md) for the equivalent setup in other adapters. For Codex specifically, see [docs/codex-permissions.md](docs/codex-permissions.md) for the recommended trusted-work config and its tradeoffs.

## Initialize a project

After installation, run `/ds-init-project` in any new or existing project to scaffold the `AGENTS.md` hierarchy, `.agentic/config.json`, and related structure.

**Per-project activation marker:** add a single line to the project's root `AGENTS.md` to control whether the methodology is active in that project:

```
agentic-engineering: opt-in
```

or:

```
agentic-engineering: opt-out
```

Matching is case-insensitive. A leading `- ` (markdown list) is allowed. If both markers appear, the one appearing first wins and a warning is printed.

The per-project marker only has effect in combination with the global activation mode set at install (the `--mode` flag). See [Installation modes](#installation-modes).

- **Global `opt-out` (default):** every project is active unless it contains `agentic-engineering: opt-out`. Adding `opt-in` to a project has no effect - the project is already active.
- **Global `opt-in`:** every project is dormant unless it contains `agentic-engineering: opt-in`. Adding `opt-out` to a project has no effect - the project is already dormant.

## Project config

`.agentic/config.json` is seeded by `/ds-init-project` and holds twenty-five methodology toggles (one, `qa_default_skip`, is reserved/inert). Optional entries include `cache_keepalive`, [project memory discovery](docs/memory-discovery.md) (`memory_discovery`) and [shared project corrections](docs/memory-discovery.md#shared-project-corrections) (`project_corrections`). These entries are unseeded. The file is committed alongside `qa.md` and `deploy.md` - it travels with the repo. If absent, every toggle uses its default and nothing breaks.

- `debugger_on_failure` - boolean, default `false`. Interposes a Debugger diagnosis step before each Phase 7 engineer fix pass on quality-gate failures (Elevated path only).
- `qa_default_skip` - reserved; no-op. Documented for schema completeness; does not alter QA-gate behavior.
- `model_profile` - enum (`default` | `budget`), default `"default"` (absent key resolves to `"default"`). `budget` passes a model one tier below the tier the spawn would otherwise get (the role default or a requested tier); never applies to security-auditor, mandated-Tier-3 reviewers, Plan+ADR-tier authoring, the Tier 4 rework escalation, or a tier a project requires.
- `auto_merge_on_ci_green` - boolean, default `false`. When `true`, Phase 12 squash-merges the PR after CI passes, the PR is ready, and no reviewer has requested changes. Each merge/new queue uses a published SHA-bound delivery record (`content/references/delivery-record.md`). Also governs an event-keyed follow-through rule covering ad-hoc work and CI-timeout auto-merge; full detail: `content/references/conventions-detail.md` §Auto-merge follow-through.
- `capability_preflight_mode` - enum (`advisory` | `blocking`), default `blocking`. Controls whether a missing required agent dependency warns-and-proceeds or halts the spawn.
- `perceptual_diff_enabled` - boolean, default `false`. Opt-in Playwright screenshot diff against committed baselines; raises auto-Major on drift.
- `theme_aware` - boolean, default `false`. Opt-in per-theme QA tuples; qa-engineer runs scenarios in both light and dark themes.
- `storybook_enabled` - boolean, default `false`. Opt-in targeting of the Storybook iframe for `visual_conformance` and `accessibility` scenarios.
- `motion_aware` - boolean, default `false`. Opt-in CDP reduced-motion checks per scenario; absent motion scenarios on UI-visible Elevated units become a Major finding.
- `storybook_version` - enum (`6` | `7`), default `7`. Selects the Storybook URL format for `story_id` scenarios; set automatically by `/ds-init-project`.
- `commit_telemetry` - boolean, default `true`. Commits the per-developer session log as a separate commit on the PR branch, enabling `ds-cost team` aggregation after pull.
- `knowledge_commit_on_pr` - boolean, default `true`. When `true`, `/ds-implement-ticket` Phase 11e commits any changed `MEMORY.md`, `decisions.md`, `.agentic/learnings.md`, `AGENTS.md`, and `.agentic/tracking.md` onto the ticket's PR branch (checkout-free, via a temporary index plus `commit-tree`), so a session's durable knowledge ships with the work that produced it. Set to `false` as a kill switch: the phase pushes operator-authored markdown onto a branch whose checks have already passed, which re-runs CI at a point where no phase revisits a red result.
- `knowledge_commit_exclude` - list of strings, default `[]` (empty, no built-in entries). Each entry must EXACTLY match one of the five knowledge-commit candidate-set strings - `MEMORY.md`, `decisions.md`, `.agentic/learnings.md`, `AGENTS.md`, `.agentic/tracking.md` - to exclude that file from Phase 11e and `/ds-wrap` Part G commits; an entry that does not match any of the five is a silent no-op. Set by editing `.agentic/config.json` directly - not exposed via `bin/agentic-config` (same as its sibling `knowledge_commit_on_pr`).
- `deferred_wrap_daemon` - boolean, default `false`. Opt-in out-of-session daemon that picks up deferred `/ds-wrap` jobs; tuned by the `deferred_wrap_*` related keys.
- `abdication_guard_enabled` - boolean; requires an explicit `true` to run (absent/malformed config = guard does not fire; the shipped template and `/ds-init-project` set it). Stop hook that detects conductor abdication - asking permission for a non-destructive next step, announcing a surface-and-proceed default and then not acting on it, a co-equal ballot in a prose `## Operator decisions` block, or an item there without a `[stop: <label> - <reason>]` tag - and injects a directive.
- `skill_candidate_detection` - boolean, default `true`. Master toggle for the skill-candidate detector; when `true`, the Stop hook surfaces recurring friction patterns as skill candidates at session start.
- `skill_candidate_nudge` - boolean, default `false`. Layer-2 opt-in in-session nudge; fires when a domain crosses the candidate threshold during the current session (requires `skill_candidate_detection: true`).
- `ticket_driven` - enum (`off` | `offer` | `require`). Controls whether the conductor creates a tracker ticket before spawning any subagent (exemptions apply) on net-new work. Absent-key resolution: effective `offer` when `TRACKER != none`, `off` when `TRACKER == none`.
- `rework_detection` - boolean, default `true`. Disables the Phase 9 ledger write, Phase 1 detection, the notice, the `/ds-ticket-triage` badge, and the escalation with a single flag.
- `pending_merge_sweep` - boolean, default `true`. Controls the session-start pending-merge sweep that pushes the dev-complete transition (`TRACKER_STATE_DEV_COMPLETE`, which defaults to the resolved `TRACKER_STATE_DONE` value) to the tracker once a ticket's PR merges; set `false` to disable.
- `tracker_state_diagnostic` - boolean, default `true`. Controls whether the tracker writeback subagent emits a live diagnostic naming currently-available states when a configured `TRACKER_STATE_*` name cannot be used; set `false` to disable.
- `turn_shape_guard_enabled` - boolean, default `true` (absent key resolves to on). Stop hook (`hooks/enforce-turn-shape.py`) checks the conductor's final turn against the fixed-shape/warranted-turn rule. As of DS-156 this is NOT uniformly advisory: `_execution_prose_flag` (a non-Answer turn's structural shape) is BLOCKING; `_decision_item_sprawl_flag` (operator-decisions per-item shape) remains advisory-only and only logs. ONE shared two-layer loop guard (`stop_hook_active` silent-exit plus a per-`cwd` counter cap of 2, sharing machinery with the abdication guard via `hooks/lib/loop_guard.py`) governs ALL of the hook's checks - it is applied once before dispatch, not per check - bounding how many times the hook can re-invoke the model on consecutive non-conforming turns; kill-switch: `AE_TURN_SHAPE_GUARD_DISABLE=1`. As of DS-ANSWERFIRST the zero-warrant status-only check (`_status_only_flag`) is RESTORED to this hook and BLOCKING, alongside a new blocking `SLOT_LINE_MAX_COUNT` (3) count and duplicate-label bound on status slot lines; the answer relevance check (opening-preamble/closing-recap phrasing) and the volume check stay retired. A further BLOCKING check (`_stopped_lane_wait_flag`) refuses a turn whose `Waiting:` line names a ds-lane lane recorded as `blocked` or `done`, telling the conductor to check the lane (`ds-lane tail <name> 1`) and act instead of waiting. Those two retired rules, plus two bans the hook never implemented - self-narrating candor, and editorial addenda (the ban on any conductor-selected item that carries none of the four turn warrants, in any position in the turn and whether or not it is bundled - a labelled package of such observations is the canonical form, not the boundary) - are carried by the always-loaded kernel paragraph in `content/sections/02-delegation.md`, which reaches every harness, and remain normatively documented in full in `content/references/conductor-turn-format.md`. They are ALSO in the `dinostack` Claude Code output style, but that is a secondary carrier only: `.claude/install.sh` installs the style and never selects it, so until an operator picks it via `/config` it is injected nowhere - `ds-doctor` WARNs on that state and will not write `outputStyle` for you.
- `cache_keepalive` - boolean, default `false` (opt-in); deliberately not seeded and not one of the twenty-five (absent key resolves to off; only a literal `true` enables it, and `~/.claude/agentic-engineering.json` is the machine-wide fallback); `AE_CACHE_KEEPALIVE_DISABLE=1` disables it per-session even when enabled. Governs the UserPromptSubmit prompt-cache keepalive (`hooks/cache-keepalive.py`, Claude Code only) for idle conductor sessions: a session-only 20-minute cron that keeps the 1h prompt cache warm, then, after 2h idle with no subagent in flight, wraps the session (in the `auto` or `bypassPermissions` permission mode; in `default` and `acceptEdits` the wrap's Bash calls were measured to stop at a permission prompt, so in every mode outside those two the cron only deletes itself) and leaves it open for the operator to exit. Details: `docs/configuration-reference.md` (Cache keepalive).
- `worktree_read_guard_exemptions` - list of strings, default `[]`. Each entry is a path prefix (relative to the primary checkout root) exempted from the worktree-isolation read guard; a worktree-isolated subagent's `Read` under an exempt prefix is allowed even though it reaches into the primary checkout. Read by `hooks/enforce-worktree-read.py`; kill-switch: `AE_WORKTREE_READ_GUARD_DISABLE=1`.
- `worktree_write_guard_exemptions` - list of strings, default `[]`. SEPARATE key from `worktree_read_guard_exemptions`. Each entry is a path prefix (relative to the primary checkout root) exempted from the worktree-isolation write guard; a worktree-isolated subagent's `Write`/`Edit`/`MultiEdit` under an exempt prefix is allowed even though it reaches into the primary checkout. Read by `hooks/enforce-worktree-write.py`; kill-switch: `AE_WORKTREE_WRITE_GUARD_DISABLE=1`.
- `memory_shard_mode` - boolean, default `false` (opt-in). Ships inert - the memory-shard compiler (`bin/ds-memory-shard`) exists but no writer reads this toggle yet.

Full field reference including related tuning keys (`storybook_url`, `deferred_wrap_*`): see `content/rules/conventions.md` §Project Config.

## Adapters

The same methodology is packaged for multiple tools. Each adapter lives in its own directory with tool-specific formats:

| Tool            | Adapter      | Setup                                          |
| --------------- | ------------ | ---------------------------------------------- |
| Claude Code     | `.claude/`   | See [.claude/README.md](.claude/README.md)     |
| Cursor          | `.cursor/`   | See [.cursor/README.md](.cursor/README.md)     |
| Codex CLI       | `.codex/`    | See [.codex/README.md](.codex/README.md)       |
| Gemini CLI      | `.gemini/`   | See [.gemini/README.md](.gemini/README.md)     |
| Kimi Code CLI   | `.kimi/`     | See [.kimi/README.md](.kimi/README.md)         |
| OpenCode        | `.opencode/` | See [.opencode/README.md](.opencode/README.md) |
| Pi coding agent | `.pi/`       | See [.pi/README.md](.pi/README.md)             |
| Pi (oh-my-pi)   | `.omp/`      | See [.omp/README.md](.omp/README.md)           |
| Hermes Agent    | `.hermes/`   | See [.hermes/README.md](.hermes/README.md)     |
| OpenClaw        | `.openclaw/` | See [.openclaw/README.md](.openclaw/README.md) |
| VS Code Copilot | `.copilot/`  | See [.copilot/README.md](.copilot/README.md)   |

Claude Code is the primary harness. A methodology change lands in `.claude/` first; the other adapters' generated files can lag `content/` on `main` until an on-demand catch-up PR regenerates them. In between, those adapters run a mix of current files (the ones they link straight into `content/`) and older generated ones, and a link to a since-renamed `content/` file can dangle. Their installers install the committed files and leave your checkout clean so `ds-update` keeps working; see CONTRIBUTING.md, "Non-Claude harnesses (catch-up chore)", for the catch-up and for recovering a checkout that `ds-update` reports as dirty.

Codex installs exactly four native Codex skills: `dinostack-codex`, `dinostack-codex-brief`, `dinostack-codex-wrap`, and `dinostack-codex-implement-ticket`. Invoke its workflow skills with `$dinostack-codex-brief`, `$dinostack-codex-wrap`, and `$dinostack-codex-implement-ticket`; bare `/ds-brief`, `/ds-wrap`, and `/ds-implement-ticket` are canonical source names, not Codex invocation syntax. The workflow sources remain `content/commands/ds-brief.md`, `content/commands/ds-wrap.md`, and `content/commands/ds-implement-ticket.md`. `.codex/build.sh` runs `scripts/codex-skills.py` to transform the reviewed sources, generate each skill's `SKILL.md` and `RESOURCE-MAP.json`, validate relative symlink/resource-map closure, and synchronize the exact output allowlist. The read-only Codex skill check rejects drift.

In Codex desktop builds with custom prompts, open `/prompts:ds-help` in the
composer for workflow discovery. In the CLI or desktop skill picker, select
`dinostack-codex` with `$` and send `$dinostack-codex workflow`. Open project
onboarding with `/prompts:ds-init-project` or
`$dinostack-codex workflow ds-init-project`. See the
[Codex adapter guide](.codex/README.md#open-workflows) for version and profile details.

Codex uses its own namespace because Gemini also reads `~/.agents/skills/`. Re-run the Codex installer after updating to migrate owned old-name links. Foreign links and real entries are preserved. These Codex-only skills remain visible to other harnesses; their entry guards warn against accidental use of incompatible dispatch instructions. See [.codex/README.md](.codex/README.md#shared-skill-namespace-and-upgrades) for migration details.

See [ADAPTERS.md](ADAPTERS.md) for how to create adapters for other tools.

## What's included

**Rules** (2 files) - the core methodology:

- Code standards - documentation evidence, tool selection, code comments, reuse, quality gates, resource use, and dependencies (per-language defaults, browser verification, and detailed procedures load on trigger from `code-standards-detail.md`)
- Conventions - writing style and length discipline, project structure, session context, git workflow

**Reference docs** (53 files) - detailed protocol specs loaded on trigger:

- Skeptic protocol - adversarial review loop, findings classification, sign-off format
- Subagent protocol - parallel spawning, worktree isolation, task decomposition
- Agent team - roles, composed flows, decision rules, spawn requirements
- Design goals - system design principles and intent
- Role-model routing - Pi/oh-my-pi per-role model selection and antagonist reviewer diversity
- Model discovery - Pi/oh-my-pi harness probe and per-role ranking heuristics
- Multi-developer coordination - parallel sessions, branch and worktree hygiene
- Regression test obligation - when a fix requires a regression test and what counts
- Doc-sync obligation - when a reality-asserting change must update intent-layer docs in the same PR
- Delivery record - SHA-bound human approval, protocol review, CI, QA and UAT declarations for team PRs
- Cross-harness agent teams - `ds-team` CLI, team.yml schema, cross-harness dispatch and collection
- Evidence-on-disk - spill/sketch/rehydrate protocol for large worker tool outputs
- Learnings capture instruction - what counts as a learning, the in-flight `ds-learning-shard append` path for the four roles it belongs to (`engineer`, `adr-generator`, `product-discovery`, `release-orchestrator`), and the `learnings_candidate[]` digest field for the three roles whose return contract declares it
- Command & skill authoring - trigger-keyword descriptions (always injected, so enumerate when to fire) and bad/good example-pair seeding to encode taste

**Agents** (19) - named specialist roles:
adr-drift-detector, adr-generator, architect, cross-repo-engineer, debugger, dependency-auditor, engineer, goal-condition-evaluator, investigator, learning-extractor, learnings-agent, orchestration-planner, perf-analyst, product-discovery, qa-engineer, release-orchestrator, security-auditor, skeptic, wrap-ticket

**Commands** (28) - workflow shortcuts:
ds-config (interactive settings viewer/editor for methodology mode/profile/toggles), ds-configure-team (cross-harness team setup and verification), ds-cost (token / wall-time rollups from `.agentic/events.jsonl`; opt-in pricing via `~/.agentic/pricing.yml`), ds-disable, ds-help (static, zero-token command reference listing every slash command), ds-identity, ds-status, ds-brief, ds-cleanup-worktrees, ds-feedback-triage (triage captured session friction from `~/.agentic/feedback.jsonl` into tracker tickets), ds-implement-ticket, ds-init-project, ds-memory-update, ds-migrate-project, ds-evaluate (evaluate methodology effectiveness against the North Star pillars over a time window, default 30d, ending with ranked refinement proposals), ds-failure-audit (conductor-invoked audit: mines session telemetry for failure modes per model/harness with quantified frequency), ds-harness-upgrade-prep (run before upgrading a harness: checks its pending release notes against DinoStack and patches what they affect), ds-representation-audit, ds-skeptic, ds-skill-candidates (read-only view of the skill-candidate backlog), ds-test-suite-comprehension (parked), ds-ticket-status-sync, ds-ticket-triage (plan-only cross-ticket triage: dependencies, conflicts, parallel lanes; optional cross-session conductor or `ds-lane` launch), ds-update (pull and reinstall dinostack from upstream, or fresh-install if not yet set up), ds-update-agentic-engineering, ds-wrap, ds-wrap-deferred (non-interactive single-pass session enrichment for the deferred-wrap daemon), ds-change-delta (before/after telemetry delta bracketing a methodology-change cut point)

**Hooks / Plugins** - lifecycle event handlers for risk reminders and session context saving. Claude Code uses native hooks; OpenCode uses a plugin that writes session context when the session becomes idle.

**Project config / overview layer** - the committed `.agentic/config.json` holds twenty-five methodology toggles (one reserved/inert; full list in the [Project config](#project-config) section above). The operator-owned intent-layer files (`docs/overview/vision.md`) capture durable product intent above the task level; Architect, Investigator, and Engineer read them when present and must not contradict them. The files are optional and graceful - if absent, defaults apply and nothing breaks.

## Identity and Telemetry

`ds-cost` reports token and wall-time rollups per developer. For those rollups to be meaningful, each developer needs a registered handle so session logs are attributed correctly.

### Registering a handle (global)

The quickest path derives your handle from your GitHub login:

```bash
ds-identity auto      # derives handle from `gh api user`, writes it provisional
ds-identity confirm   # strips the provisional flag and flushes buffered sessions
```

Or set a handle manually:

```bash
ds-identity init <handle>   # writes ~/.agentic/identity.yml directly as confirmed
```

Until you confirm, telemetry is buffered in `~/.agentic/session-log/.pending/` - no sessions are lost. Confirmation flushes only pending records matching the confirmed effective scope and retains nonmatching records. Matching records start writing attributed logs; nonmatching records remain buffered for their own scope.

The pending record's canonical `identity_scope` comes from the effective
provisional identity, not merely the active profile. Identity targets and
parent directories are opened without following symlinks; special,
multiply-linked, and wrong-owner identity files are rejected.

Run `ds-identity show --scope effective` at any time to see the identity
that wins for the current project and profile.

### Per-profile and per-project overrides

For separate harness tenants or config profiles, store the identity beside
that profile's configuration:

```bash
AGENTIC_CONFIG_DIR=~/.claude-client-a ds-identity auto --scope profile
AGENTIC_CONFIG_DIR=~/.claude-client-a ds-identity confirm --scope profile
```

Profile config-dir detection uses `AGENTIC_CONFIG_DIR`, then
`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, then `PI_CODING_AGENT_DIR`. You can instead pass
`--profile-dir <dir>`. Profile dirs must remain lexically under `$HOME` and
must not contain symlinked components.

If you use a different handle for specific repos, set a project-scoped identity from inside that repo:

```bash
ds-identity init <handle> --scope project   # writes <repo>/.agentic/identity.yml
ds-identity confirm --scope project          # confirm a provisional project identity
```

The project file is gitignored by default under the `.agentic/*` umbrella that `/ds-init-project` Step 9 applies via `ds-migrate apply` against `content/project-scaffolding.yml` - it carries no `!.agentic/identity.yml` negation, so it is per-developer and never committed. The global identity is unchanged.

### Precedence

When multiple identity files exist, confirmation wins before scope:

**project-confirmed > profile-confirmed > global-confirmed > project-provisional > profile-provisional > global-provisional > none**

A provisional project or profile file never suppresses a working confirmed
identity. To see which handle is active in the current repo and profile:

```bash
ds-identity show --scope effective
```

### ds-cost attribution

`ds-cost team` aggregates `.agentic/session-log/<dev>.jsonl` files for the current repo. A developer who uses two different handles across repos appears as two rows - this is expected. Session logs are local-only (per machine); there is no automatic cross-machine aggregation.

## Tracker config: `.agentic/tracker.yml`

A repo whose tracker cannot be declared in a tracked, universally-inherited `AGENTS.md` - doing so would bake one operator's workspace, project key, or account ID into a public file - can still resolve `TRACKER` at runtime via a project-local, gitignored overlay.

```bash
ds-tracker init --tracker jira --prefix DS --base-url https://acme.atlassian.net
ds-tracker resolve --json   # merge algorithm, deterministically testable
ds-tracker show --scope project
```

The overlay is merged field-by-field over the `AGENTS.md` `## Tracker` / `## Linear` resolution chain, with the overlay winning and every changed field disclosed. `ds-tracker` refuses to write the file at a path git would track - it refuses an unignored path (fix: add a `.gitignore` line), refuses an already-tracked path (fix: `git rm --cached`), and fails closed when it cannot tell. An absent, malformed, incomplete, or credential-bearing overlay never blocks - it degrades to the `AGENTS.md` result with an actionable reason. One carve-out: an overlay whose tracker-specific configuration is unusable (no `tracker:` key, an unknown one, or missing required fields) still contributes its `transitions:` kill switch, which is not tracker-specific and must take effect wherever it is set; only an overlay rejected outright - unreadable, or carrying a credential-shaped key - degrades wholesale. See [configuration-reference.md](docs/configuration-reference.md) for the full field reference.

## Repo structure

```
DinoStack/
  .claude/              Claude Code adapter (skill, agents, commands, install/uninstall)
  .codex/               Codex CLI adapter (AGENTS.md, four native skills, commands, install/uninstall)
  .cursor/              Cursor adapter (rules, commands, hooks, install/uninstall)
  .gemini/              Gemini CLI adapter (skill, GEMINI.md stub, agents, commands, install/uninstall)
  .kimi/                Kimi Code CLI adapter (AGENTS.md, skill, commands, install/uninstall)
  .opencode/            OpenCode adapter (skill, agents, commands, install/uninstall)
  .pi/                  Pi coding agent adapter (skill, prompts, install/uninstall)
  .omp/                 Pi (oh-my-pi) adapter (skill, install/uninstall)
  .hermes/               Hermes Agent adapter (skill, install/uninstall)
  .openclaw/            OpenClaw adapter (skill tree, METHODOLOGY.md, install/uninstall)
  .copilot/             VS Code Copilot adapter (build.sh, references, install/uninstall)
  hooks/                Shared hook scripts
  docs/                 Documentation and reference HTML
  ADAPTERS.md           Guide for creating new tool adapters
  CONTRIBUTING.md       How to contribute via pull requests
  README.md             This file
```

## Documentation

- `~/DinoStack/docs/index.html` - visual reference document describing the full system architecture
- `~/DinoStack/docs/slides/how-it-works-slides.html` - what DinoStack is and how it works
- `~/DinoStack/docs/slides/getting-started-slides.html` - install flow and the first focused session
- `~/DinoStack/docs/slides/context-management-slides.html` - why context hygiene is the real bottleneck
- `~/DinoStack/docs/slides/agent-team-slides.html` - the agent team and how they compose
- `~/DinoStack/docs/slides/quality-assurance-slides.html` - how the qa-engineer uses `.agentic/qa.md` (legacy `.claude/qa.md` fallback) as project QA memory
- `~/DinoStack/docs/slides/work-tracking-slides.html` - how the orchestration-planner tracks work in `.agentic/tasks.jsonl` / the per-ticket `.agentic/loop-state-<LOOP_KEY>.json` (legacy: `.agentic/loop-state.json`)
- `~/DinoStack/docs/slides/skeptic-protocol-slides.html` - adversarial review methodology and the Skeptic loop
- `~/DinoStack/docs/slides/agents-md-hierarchy-slides.html` - the three-tier AGENTS.md context hierarchy
- `~/DinoStack/docs/slides/contributing-slides.html` - how to contribute to the repo
- `~/DinoStack/docs/slides/autonomy-slides.html` - the conductor's default to act rather than ask
- `~/DinoStack/docs/slides/cross-session-resume-slides.html` - long-running loops that survive rate limits and session exits
- `~/DinoStack/docs/slides/learnings-pipeline-slides.html` - how session knowledge becomes durable committed learnings
- `~/DinoStack/docs/slides/orchestration-planner-slides.html` - the orchestration-planner agent that decomposes goals into units
- `~/DinoStack/docs/slides/parallel-fanout-slides.html` - parallel engineer fan-out and the Skeptic-gated join
- `~/DinoStack/docs/slides/planning-tier-slides.html` - the tiered Brief/Plan promotion gate
- `~/DinoStack/docs/slides/profiles-slides.html` - risk profiles that tune how aggressively work is reviewed
- `~/DinoStack/docs/slides/risk-classification-slides.html` - signal-based risk tiers that drive delegation choices
- `~/DinoStack/docs/slides/worktree-lifecycle-slides.html` - isolation-by-default worktrees, cleanup rules, and implicit Trivial-tier batching (small tweaks share one draft PR instead of one per change)

Full inventory of rules, agents, commands, and config toggles: see [docs/components.md](docs/components.md).

Per-developer attribution and telemetry setup: see [docs/identity-telemetry.md](docs/identity-telemetry.md).

## Safety

The framework is a safety rail, not a complete boundary. The deny list and Skeptic loop reduce risk; neither is a sandbox. See [SAFETY.md](SAFETY.md) for the full safety model and the recommended deny list.

## Community

- [GitHub Discussions](https://github.com/Space-Dinosaurs/DinoStack/discussions) - questions, ideas, design discussion
- [GitHub Issues](https://github.com/Space-Dinosaurs/DinoStack/issues) - bug reports, feature requests, protocol-change RFCs, adapter requests
- Discord: TBD (link will be added once the server is live)
- [SUPPORT.md](SUPPORT.md) - where to ask what
- [GOVERNANCE.md](GOVERNANCE.md) - how decisions get made
- [ROADMAP.md](ROADMAP.md) - what's in flight

## Naming

DinoStack is the product; `dinostack` is the package it ships. The `dinostack` name appears throughout the internals - the `~/.claude/agentic-engineering.json` config, the `agentic-engineering: opt-in` marker, the `.agentic/` directory, the `/ds-*` commands (each with a permanent `agentic-*` CLI compat alias) - and stays stable so existing installs keep working.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.
