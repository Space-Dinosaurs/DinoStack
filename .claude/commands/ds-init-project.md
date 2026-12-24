---
description: "Scaffold a project: AGENTS.md hierarchy, CLI config, gitignore, .agentic/ seeds. Asks up front how you want work done."
---

> **Prerequisite:** If the /dinostack skill has not been loaded in this session, invoke it first before proceeding.

# /ds-init-project

> Run the Activation preflight from `METHODOLOGY.md` before proceeding. If inactive, no-op and exit.
>
> Additional activation behavior for this command: see Step 0 "Global activation mode" below.

Scaffold a new project with the standard AGENTS.md hierarchy, CLI tool config, and gitignore.

<!-- Risk-tier note: this command performs discovery, confirmation, and scaffolding only. It does not emit or classify risk-tier vocabulary (Trivial, Low, Elevated). No Trivial-tier addition is needed here. -->


## Steps

### 0. Run discovery

**0a. Global activation mode** — read this before any other discovery work.

Read `~/.claude/agentic-engineering.json`. Expected shape: `{ "mode": "opt-out" | "opt-in", "profile": "relaxed" | "default" | "strict", "set_at": "<ISO8601>" }`. If missing or unreadable, assume `mode=opt-out` and `profile=default`. When writing this file during init (if creating it for the first time), include `"profile": "default"` as a sensible default.

- **If `mode=opt-in`**: prompt the user before doing any scaffolding:

  > "dinostack is installed in opt-in mode. Activate it for this project? [Y/n]"

  Ask it per "Answering prompts in this command" below: through the structured-question tool, options "Yes, activate (Recommended)" / "No"; otherwise ask the user to reply `y` or `n`. Accept `y` / `yes` / `1` / the "Yes, activate" option / a literal empty reply as **yes**. Accept `n` / `no` / `2` / the "No" option as **no**.

  - On **yes**: the scaffolded `AGENTS.md` `## Activation` section (always emitted by Step 3) carries the active `agentic-engineering: opt-in` line at the top of the section - this is the "opt-in activation case" of the section's conditional assembly (see the Step 3 template). Do not add a second bare `agentic-engineering: opt-in` line elsewhere; the `## Activation` section is the single source of placement truth.

  - The profile line is handled by the same `## Activation` section per its profile sub-block: an active `agentic-engineering-profile: <relaxed|strict>` line is woven in only when INIT_PROFILE (captured in the 0a-profile dialogue) is `relaxed` or `strict`, the user explicitly requests a profile during Step 1, or a global non-default profile is set in `~/.claude/agentic-engineering.json`. If INIT_PROFILE is null/`default` and the user does not mention a profile, the section emits the commented profile helper instead of an active line (the global default applies).

  - On **no**: stop `/ds-init-project` here. Print: "Skipped - no scaffolding written. Rerun `/ds-init-project` to activate later, or set `--mode=opt-out` via a reinstall." Exit.

- **If `mode=opt-out`** (default): proceed as today. Do NOT prompt. Mention in the Step 12 summary: "This project will use dinostack by default. To disable it in this project, uncomment the pre-staged `agentic-engineering: opt-out` marker in the `## Activation` section of `AGENTS.md` (the scaffolding already wrote it there as a comment)."

- **If the config file is missing or malformed**: treat as `mode=opt-out` and proceed without prompting (back-compat with pre-feature installs).

This step runs before Step 0 discovery below because an opt-in decline should short-circuit the entire command.

**Answering prompts in this command.** Never tell the operator to press Enter: in Claude
Code (and any harness that does not deliver an empty submission) an empty Enter sends
nothing, so there is no way to accept. Instead:

- Where the harness provides a structured-question tool (Claude Code `AskUserQuestion`),
  present each choice through it. List first, with its label ending in "(Recommended)",
  the option an empty reply selected before: the capitalized letter in `[y/N]`, `[Y/n]`,
  `[y/N/edit]`, `[y/N/never]` or `[A/l]`, or the stated default. On a `[y/N]`-style prompt
  that option is the No/abort choice, never the destructive or accepting one. Group
  independent questions into one call where the
  tool allows (up to 4 questions per call). A free-text "Other" answer is parsed with the
  same rules as a typed reply.
- Otherwise, ask the user to reply with an explicit word (e.g. `accept`, `skip`, `n`),
  never "press Enter".
- The default option, its explicit word, and a literal empty reply (if the harness ever
  delivers one) all map to exactly the same default answer.

**Up-front configuration (additive; the default answer keeps today's defaults at every step).**

Before scaffolding, walk through a short set of questions that explain how this
project will be configured and let you change the few settings that most affect how
work gets done. Each question has a plain-English explanation, the options, and a
default option that keeps the current default. Choosing the default for all of them
lands you on exactly the standard defaults - nothing is written that you do not choose.

**0a-mode. How this project activates (explanation; reconciles with the 0a prompt above).**

The resolved global mode was determined in 0a from `~/.claude/agentic-engineering.json`.
Explain it in plain English; do NOT add a second prompt and do NOT write the global
config file from here.

- If global mode = opt-out (the default): print, as information only (no prompt):

  > This project will use dinostack automatically (global mode is "opt-out":
  > active everywhere unless a project opts out). To turn it OFF for THIS project only,
  > uncomment the `agentic-engineering: opt-out` marker in the `## Activation` section of
  > AGENTS.md (the scaffolding writes that section with the marker pre-staged as a comment).
  > To change the GLOBAL default for all projects, run `/ds-disable --global` (this
  > command will not change global settings for you).

  Write no marker line here - the `## Activation` section emitted by Step 3 already carries
  the commented opt-out marker (inert until uncommented). The Step 12 reminder carries the
  same pointer.

- If global mode = opt-in: print this explanation IMMEDIATELY BEFORE the existing 0a
  "[Y/n]" activation prompt (do not duplicate that prompt - it stays as the single mode
  decision):

  > Global mode is "opt-in": dinostack activates only in projects that
  > explicitly opt in. The next question asks whether to opt THIS project in (it writes
  > `agentic-engineering: opt-in` to AGENTS.md if you say yes). To change the global
  > default instead, run `/ds-disable --global` after setup.

  Then proceed to the existing 0a `[Y/n]` prompt unchanged.

**0a-profile. Risk profile (additive; the default answer keeps current defaults).**

Explain and offer the risk profile. This controls how much independent review each
change gets. Present:

  > How strict should the review workflow be in this project? This sets the risk profile.
  >
  >   relaxed - Single-file behavioral edits and small UI-only changes are Low: one
  >             engineer, no Skeptic. Lighter review, faster iteration. Good for solo/early projects.
  >   default - Single-file behavioral edits are Low (no Skeptic); multi-file, new-file, shared, or
  >             risky changes get a Worker + independent Skeptic. (This is the default.)
  >   strict  - The broadest review coverage: even UI-copy tweaks, renames, and wording fixes
  >             get Worker + Skeptic. Use when correctness matters most.
  >
  > Reply `keep` to keep the current default (no project override - the global setting
  > applies). Or reply relaxed / default / strict.

With the structured-question tool, ask it as one question with options "Keep current
default (Recommended)" / "relaxed" / "strict" (the explanation above goes in the question
text; choosing `default` is the same no-op as keeping the current default, so it is not a
separate option).

Capture the answer as INIT_PROFILE. "Keep current default" / `keep` / an empty reply =
"keep current default": INIT_PROFILE = null, write NOTHING. Typing 'default' is also a
no-op write (do not pin default explicitly). Only 'relaxed' or 'strict' set INIT_PROFILE
to that value.

**0a-config. Four project settings that change how work gets done (additive; the default answer keeps each default).**

Q1-Q3 map to keys in `.agentic/config.json` (written once in Step 6f). Each answer is
captured into a variable substituted into that single seed write - there is no separate
config write. The default answer keeps the documented default exactly. Q4 does not write
to `config.json`; it gates Step 6g only.

With the structured-question tool, ask Q1-Q4 together in one call, each with its default
option first: Q1 "No (Recommended)" / "Yes"; Q2 "default (Recommended)" / "budget"; Q3
"No (Recommended)" / "Yes"; Q4 "Skip (Recommended)" / "Yes, seed it". Put each
question's plain-English explanation below in that question's text (option descriptions
may carry what each choice does), so no explanation is dropped. Without the tool, ask them
in order with the explicit-reply lines below.

Q1 - Auto-merge on green CI?

  > After a pull request's CI checks all pass and no reviewer has requested changes,
  > should the workflow squash-merge it automatically? "No" keeps the usual flow where a
  > human merges (draft -> CI -> ready -> review -> you merge). "Yes" merges for you the
  > moment CI is green and the PR is ready.
  >
  > Reply `n` to keep the default (No). Or reply y to enable auto-merge.

  Capture as INIT_AUTOMERGE. "No" / n / no / empty -> false (default). "Yes" / y / yes -> true.

Q2 - Model profile for spawned agents: default or budget?

  > When the workflow spawns helper agents (architects, engineers, reviewers), "default"
  > picks the right-capability model per task. "budget" routes eligible spawns to a
  > cheaper, faster tier to cut cost - at some capability cost on harder tasks. Security
  > reviews always use the strongest model regardless of this setting.
  >
  > Reply `default` to keep the default ("default"). Or reply budget.

  Capture as INIT_MODELPROFILE. "default" / empty -> "default". budget -> "budget". Any
  other input: re-prompt once, then fall back to "default".

Q3 - Diagnose failures with a debugger pass?

  > When an automated quality gate fails (a test or check breaks during an Elevated-risk
  > change), should the workflow run a focused Debugger diagnosis before each fix attempt?
  > "Yes" tends to produce better-targeted fixes at the cost of an extra step per failure.
  > "No" goes straight to the fix attempt (today's behavior).
  >
  > Reply `n` to keep the default (No). Or reply y to enable debugger-on-failure.

  Capture as INIT_DEBUGGER. "No" / n / no / empty -> false (default). "Yes" / y / yes -> true.

Q4 - Per-role / antagonist-reviewer model routing? (Pi / oh-my-pi only)

  > On Pi, the workflow can run each role (architect, engineer, reviewer, ...) on a
  > model you choose, and run the adversarial reviewer on a DIFFERENT model than the one
  > that wrote the code - a true antagonist (e.g. an Opus author reviewed by GPT or GLM).
  > Enabling this seeds an editable `~/.agentic/role-models.yml` you fill in with the
  > models you have in Pi. Ignored on Claude/Codex/Gemini.
  >
  > Reply `skip` to skip (no routing file; Pi uses session defaults). Or reply y to seed it.

  Capture as INIT_ROLEMODELS. "Skip" / skip / n / no / empty -> skip. "Yes, seed it" / y / yes -> seed in Step 6g.

Note: the other config keys (capability preflight, the QA-method toggles, Storybook,
theme) are left at their safe defaults and detected automatically where relevant. They
live in `.agentic/config.json` and are explained by `/ds-status` (How to adjust) and
re-runnable via `/ds-init-project`. They are intentionally not asked here to keep setup short.

**0b. Project discovery** — once activation is resolved, silently scan the project to derive as many configuration values as possible.

**Project name** — check in order: `package.json` `.name` (strip leading `@scope/`); `pyproject.toml` `[project] name`; `Cargo.toml` `[package] name`; `go.mod` module path last segment; `build.gradle`/`settings.gradle` `rootProject.name`; git remote origin URL last path segment (strip `.git`); current directory basename. First match wins. Steps 1–5 = high confidence; steps 6–7 = low confidence (annotate as "(inferred)").

**Description** — check in order: `package.json` `.description`; `pyproject.toml` `[project] description`; first non-title, non-badge paragraph of `README.md`. First match wins.

**Tracks** — two passes: (1) check for `apps/`, `packages/`, `services/`, `libs/` at repo root; a subdirectory under these is a track if it contains its own `package.json`, `pyproject.toml`, `go.mod`, or `Cargo.toml`; (2) scan top-level subdirectories (excluding `.git`, `.claude`, `node_modules`, `dist`, `build`, `.next`, `coverage`, `__pycache__`, `.venv`, `venv`) for their own manifest file. Deduplicate. 0 candidates = no signal (omit). 1 candidate = low confidence (annotate). 2+ candidates = high confidence.

**Database CLI** — scan `package.json` deps, `requirements.txt`/`pyproject.toml` deps, `Cargo.toml`, `go.mod`. Match in order: `@prisma/client` or `schema.prisma` → recommend `prisma`; `pg`/`pg-promise`/`psycopg2`/`psycopg`/`asyncpg` → recommend `psql`; `mongoose`/`mongodb`/`pymongo`/`motor` → recommend `mongosh`; `mysql2`/`pymysql`/`aiomysql` → recommend `mysql`; `better-sqlite3`/`sqlite3`/`aiosqlite` → recommend `sqlite3`. No match = no signal (omit). Multiple database matches = list both and ask user to confirm in the confirmation step.

**Web UI** — scan `package.json` deps and scripts. Match in order: `next` dep + `dev` script → Next.js (default port 3000); `@remix-run/react` or `@remix-run/node` → Remix (port 3000); `react-scripts` → CRA (port 3000); `vite` dep + `dev` script (check `vite.config.ts`/`vite.config.js` for `server.port`; default 5173) → Vite; `@vue/cli-service` → Vue CLI (port 8080); `svelte` + `vite` → SvelteKit (port 5173); `astro` → Astro (port 4321). Package manager: prefer `pnpm` if `pnpm-lock.yaml` exists, `yarn` if `yarn.lock`, `bun` if `bun.lock`/`bun.lockb`, else `npm`. No match = no signal (omit). Compose dev command as `[package-manager] run dev` (or `[pm] dev` for bun).

**Tracker** - check in order: (1) if `## Tracker` or `## Linear` already exists in `AGENTS.md` → tracker is already configured, stop tracker detection, annotate as "(already configured)"; (2) check `~/.claude.json` `mcpServers` for keys `linear` or `mcp-atlassian`; (3) scan `git log --oneline -50` for ticket patterns `[A-Z][A-Z0-9]{1,9}-\d+` - if a prefix appears 3+ times, flag as a signal; (4) check for `.linear/` directory; (5) check the loaded and deferred tool lists for a tool name starting `mcp__claude_ai_Fibery__`. Signals: Linear MCP entry or `.linear/` dir = Linear signal; `mcp-atlassian` entry = Jira signal; a tool name starting `mcp__claude_ai_Fibery__` = Fibery signal, and nothing else is a Fibery signal; commit patterns alone = low confidence. No signals = no prompt (leave tracker unconfigured).

**GitHub CLI** — run `which gh`. If present, treat as a high-confidence signal and include the `gh` line in `## Tools` automatically. If absent, omit.

**Release signals** — scan for any of: `release` or `deploy` scripts in `package.json`; `CHANGELOG.md` at repo root; `vercel.json`; `Dockerfile`; `.github/workflows/` files matching `release*.yml` or `deploy*.yml`; `fly.toml`; `railway.toml`. If any are found, note as a release signal and record the detected type (e.g. "vercel.json", "GitHub Actions release workflow", "Dockerfile"). No match = no signal (omit from Step 1).

**Benchmark signals** — scan for: `bench` or `benchmark` or `profile` scripts in `package.json`; a `benches/` or `benchmarks/` directory at repo root; `k6` config files; `vitest bench` invocations in scripts; `pytest-benchmark` in `requirements.txt`/`pyproject.toml`. If any are found, note as a perf signal and record the detected type (e.g. "vitest bench scripts in package.json", "benchmarks/ directory"). No match = no signal (omit from Step 1).

**Dep-audit command** — derived from the package manager already detected in the Web UI pass. Map: `pnpm-lock.yaml` → `pnpm audit`; `yarn.lock` → `yarn audit`; `package-lock.json` or npm detected → `npm audit`; `requirements.txt`/`pyproject.toml` (poetry or pip) → `pip-audit`; `Cargo.lock` → `cargo audit`; `go.sum` → `govulncheck`. No lockfile detected = no signal (omit). This is a pure derivation from existing package manager detection — no extra scan needed.

**Auto-memory directory** - memory lives at `<cwd>/.agentic/memory/`. This is project-local (not under the sensitive `.claude/` path) and not platform-hashed. `/ds-init-project` writes this path as `autoMemoryDirectory` in Step 7. Note: `autoMemoryDirectory` is **ignored** if set in the checked-in `.claude/settings.json` for security - it must be written to `.claude/settings.local.json` (the gitignored user-local file). Only Claude Code honors this setting; Codex/Cursor/Gemini adapters do not consume it.

**Multi-repo workspace** - a signal only when all three hold: `<root>/.git` is absent; `git -C <root> rev-parse --git-dir` fails; at least one direct child has a `.git` directory. Record N, the number of such children. If `<root>/.git` is absent, `rev-parse` succeeds, and a direct child has a `.git` directory, the root sits inside a parent repo: report the Nested repo caveat (`content/references/subagent-protocol.md` §Nested repo caveat) and install nothing. Isolation spawns at such a root need the Step 5a hooks; see `content/references/subagent-protocol.md` §Multi-repo workspace.

### 1. Present discovery results

Present the results of Step 0 in a single message:

```
Discovery complete. Here's what I found:

  Project name:  [value]         ([source, e.g. "from package.json"])
  Description:   [value]         ([source])
  Tracks:        [list]          ([e.g. "detected as monorepo — apps/"])
  Database CLI:  [value]         ([e.g. "detected @prisma/client"])
  Web UI:        [command, port] ([e.g. "detected Next.js"])
  GitHub CLI:    gh               (detected on PATH)
  Tracker:       [value]         ([e.g. "from AGENTS.md ## Linear" or "detected in ~/.claude.json"])
  Release:       [detected type]  ([e.g. "vercel.json", "GitHub Actions release workflow"])
  Benchmarks:    [detected type]  ([e.g. "vitest bench scripts in package.json"])
  Dep audit:     [command]        ([e.g. "npm audit", derived from package manager])
  Auto-memory:   [selected path]  ([e.g. "selected from 3 existing dirs - most recent" or "greenfield - new dir will be created"])
  Workspace:     multi-repo (N repos)  ([e.g. "root is not a git repo; a, b have .git"])

Fields not shown were not detected and are optional — you can add them now or later.

Reply `accept` to accept all, or tell me what to change (e.g. "project name is widgetco", "no web UI", "no gh", "use Jira").
```

Show only fields where a value was found. Omit fields with no detection. Annotate low-confidence values with "(inferred — verify)".

With the structured-question tool, print the block without its final `Reply accept ...` line, then ask one question with options "Accept all (Recommended)" / "Change something". "Change something" asks in free text what to change (offer the examples above); a free-text "Other" answer is itself the correction. Both route into the override grammar below.

**Override grammar** — the user may correct any field in free-form. Recognized patterns:
- "project name is X" → override project name
- "description is X" → override description
- "tracks are X, Y" / "add track Z" / "remove track Z" → update track list
- "database is X" / "use X for database" → override database CLI
- "no web UI" / "skip web UI" → clear web UI
- "no gh" / "skip gh" → remove gh from Tools
- "use Linear" / "set up Linear" / "use Jira" / "set up Jira" / "no tracker" → set tracker
- "port is N" → override detected port
- "no release" / "skip release" → clear release signal (suppresses `.agentic/deploy.md` creation)
- "no benchmarks" / "skip benchmarks" → clear benchmark signal
- "no dep audit" / "skip dep audit" → clear dep-audit derivation
- "no auto-memory" / "skip auto-memory pin" → clear autoMemoryDirectory signal (suppresses the Step 7 write and the Step 2a idempotent update)
- "no worktree hooks" → clear the multi-repo workspace signal (suppresses Step 5a and Step 2a item 13)

### Principle: Negative answers are sticky

**Negative answers are sticky.** Whenever the user declines a feature in Step 1 - any "no X" / "skip X" override above, or any `n` / `no` / `neither` / `none` / `skip` answer (or the default option, or an empty reply) to a y/N prompt below - record this as an explicit decline for that feature in the in-memory state. A declined feature must suppress ALL downstream prompts and actions about that feature in Steps 2a, 6, 6a, 7, 10, 11, and the final summary reminders in Step 12. Never re-prompt for something the user already declined. The only permissible follow-up after a decline is a single contradiction-resolution prompt when existing on-disk state conflicts with the decline (see Step 2a, Legacy `## Linear` migration).

Declinable features enumerated (each must be honored in every downstream step): project name (not declinable - required), description, tracks, database CLI, web UI, `gh`, tracker (Linear / Jira / Fibery / neither), release, benchmarks, dep audit, **auto-memory pin** (new - declined via "no auto-memory" / "skip auto-memory pin"; suppresses Step 2a item 9, Step 7's `autoMemoryDirectory` write, and Step 12 reminder 12), **worktree hooks** (declined via "no worktree hooks"; suppresses Step 5a, Step 2a item 13, and the Step 3 workspace Conventions bullet).

When adding a new declinable feature to Step 1, extend the override grammar above AND wire the decline signal through every downstream step that prompts about or acts on that feature.

Corrections patch in-memory state; they do not re-run discovery. After corrections, echo only the changed lines: "Updated: [field] -> [value]. Anything else? Reply `done` (or `accept`) to continue, or tell me another change." With the structured-question tool, print the "Updated:" line and re-ask with options "Done (Recommended)" / "Change something else".

**Exit conditions:** "done", "accept", the "Accept all" / "Done" option, or a literal empty reply -> proceed with current state. A `y` / `yes` / `n` / `no` / digit reply is never an accept-all; it answers the pending tracker prompt, if any.

**If tracker signals were found** but tracker is not already configured, prompt before the confirmation block ends. Accept numeric shortcuts in addition to named answers so the user can answer any tracker prompt with a digit.

With the structured-question tool, ask each prompt below with its default first: single-tracker prompts "No (Recommended)" / "Yes"; the both-detected prompt "Neither (Recommended)" / "Linear" / "Jira". Without it, ask the user to reply with one of the listed answers.

When no Fibery signal was found, use the three prompts below. When a Fibery signal was found, use the Fibery prompts after them instead.

- **Linear only** → "Set up Linear tracker? Reply y or n."
  - Accept as **yes**: `y`, `yes`, `1`, the "Yes" option
  - Accept as **no**: `n`, `no`, `2`, the "No" option, an empty reply
- **Jira only** → "Set up Jira tracker? Reply y or n."
  - Accept as **yes**: `y`, `yes`, `1`, the "Yes" option
  - Accept as **no**: `n`, `no`, `2`, the "No" option, an empty reply
- **Both detected** → present a numbered list:

  ```
  I detected signals for both Linear and Jira. Which tracker does this project use?
    1. Linear
    2. Jira
    3. Neither (skip tracker setup)

  Answer with a number, name, or "neither" / "none" / "skip".
  ```

  Accept:
  - **Linear**: `1`, `linear`
  - **Jira**: `2`, `jira`
  - **Neither / skip**: `3`, `neither`, `none`, `skip`, `n`, `no`, the "Neither" option, an empty reply

Fibery prompts:

- **Fibery only** → "Set up Fibery tracker? Reply y or n." It is a single-tracker prompt, so the structured-question form is "No (Recommended)" / "Yes".
  - Accept as **yes**: `y`, `yes`, `1`, the "Yes" option
  - Accept as **no**: `n`, `no`, `2`, the "No" option, an empty reply
- **Two or more trackers detected, including Fibery** → present a numbered list of the detected trackers only, in the order Linear, Jira, Fibery, then a final None entry:

  ```
  I detected signals for [detected trackers]. Which tracker does this project use?
    1. [first detected tracker]
    2. [second detected tracker]
    ...
    N. None (skip tracker setup)

  Answer with a number, name, or "none" / "skip".
  ```

  With the structured-question tool, ask it with "None (Recommended)" first, then each detected tracker in the same order.

  Accept:
  - **Each detected tracker**: its number as shown in this list, or its name (`linear`, `jira`, `fibery`)
  - **None**: the None entry's number, `none`, `neither`, `skip`, `n`, `no`, the "None" option, an empty reply

  Read a digit against this list's own numbering only. The digit declines of the prompts above (`2` on a single-tracker prompt, `3` on the both-detected prompt) do not apply here, so choosing Fibery by its number confirms tracker = Fibery and reaches Step 11.

Wait for tracker confirmation before proceeding. A "no" / "neither" / "none" / "skip" / empty answer to any of the above prompts records tracker = **declined** in the in-memory state (per the "Negative answers are sticky" principle). Declined tracker suppresses Step 2a Linear migration prompts, Step 11 tracker setup, and the Step 12 Linear QA assignee reminder.

**Required fields** — project name is required. If it was not discovered and the user does not provide it in the override step, ask once more: "A project name is required. What should I call this project?" If still not provided, stop and ask the user to re-run `/ds-init-project` with a name ready.

### 2. File scan and mode detection

**Idempotent mode trigger** — if `AGENTS.md` already exists and contains any of the standard sections (`## Tools`, `## Docs`, `## Conventions`, `## Linear`, or `## Tracker`), this is an **update run**, not a greenfield run. Switch to the update mode algorithm (Step 2a) instead of the normal create flow.

**Custom-file mode** — if `AGENTS.md` already exists but contains none of the standard AE sections, this is a **custom-file run**. The file was not created by /ds-init-project and its content must be preserved unchanged. Proceed to Step 3 with custom-file mode active (see "If `AGENTS.md` exists" branch in Step 3).

**Greenfield mode** — if `AGENTS.md` does not exist, proceed with the normal create flow (Steps 3 onward).

Before writing any files, check which files already exist. The full set of files this command would create:

- `AGENTS.md` (root) - the canonical project-instructions file, read by Claude Code, Codex, Cursor, and other tools. Claude Code reads it natively (not yet on Bedrock/Vertex/Foundry; toggle under Project instructions in `/config`) when no project-level `CLAUDE.md` is present; this scaffold creates a `CLAUDE.md` with an `@AGENTS.md` import plus the memory marker and pointer lines; `MEMORY.md` reaches the main session via a SessionStart hook, not an import.
- `[track]/AGENTS.md` for each track the user named (omit if no tracks were named)
- `.claude/settings.json`
- `.claude/settings.local.json`
- `.claude/hooks/worktree-create.sh`, `.claude/hooks/worktree-remove.sh`, and the `WorktreeCreate`/`WorktreeRemove`/`worktree.bgIsolation` keys in `.claude/settings.json` (only for a multi-repo workspace, Step 5a)
- `.agentic/qa.md` (only if web UI confirmed in Step 1)
- `tests/visual-baselines/.gitkeep` (only if web UI confirmed in Step 1)
- `.agentic/deploy.md` (only if release signals detected in Step 0)
- `.agentic/tracking.md` (only if a tracker was confirmed in Step 1)
- `.agentic/learnings.md` — durable fix-pattern learnings from resolved Skeptic findings; always created (committed, not gitignored)
- `.agentic/qa-regressions.md` — curated cross-ticket index of QA-found behavioral regressions; always created with header and `## Entries` heading only; only-if-absent / never-overwrite (committed, not gitignored)
- `.agentic/preferences.json` - tool-agnostic, gitignored session-agent preferences file; always created empty (`{}`) so the session-start scaffolding check has a place to persist "never prompt again"
- `.agentic/config.json` - committed (NOT gitignored) project-level methodology toggles; always created with documented defaults so the conductor has a stable file to read
- `glossary.md` (root) - the project's Ubiquitous Language; seeded with a header and TODO bullet so the team and agents have a place to record domain terms
- `MEMORY.md` (root) - canonical durable-facts store, delivered to the main session only, by a SessionStart hook (never `@`-imported); `/ds-init-project` seeds it with a stub if absent
- `.gitignore`
- `docs/overview/vision.md`, `docs/overview/requirements.md`, `docs/technical/.gitkeep`, `docs/planning/.gitkeep`, `docs/research/.gitkeep`

**Report findings in two groups:**

```
Missing (will be created):
  - AGENTS.md
  - backend/AGENTS.md
  - ...

Already exists (will be left untouched or additive-only):
  - .claude/settings.json
  - .gitignore
  - ...
```

**Handle each file as follows - no user prompts, proceed automatically:**

**`.claude/settings.local.json` - always skip silently if it exists.** Do not ask. Do not overwrite. **Exception:** if the file exists but lacks the `autoMemoryDirectory` key, Step 2a item 9 will perform a narrow idempotent merge to add that single field without touching any other keys. See Step 2a item 9. Remind the user: "`.claude/settings.local.json` already exists and was left untouched - it may contain real secrets. Add any new env keys manually."

**`AGENTS.md` (root) - if it exists, leave all existing content untouched.** Apply only the additive managed-block update from Step 3. Never reorganize, compress, or rewrite to the template structure. See Step 3 for the managed-block procedure.

**All other existing files - leave untouched.** Note them in the scan output. Do not ask. Do not overwrite.

**`.gitignore` safety check** - regardless of whether `.gitignore` is new or existing: check whether it already contains `.claude/settings.local.json`. If not, append the following two lines:

```
# Claude Code - local settings contain secrets
.claude/settings.local.json
```

This check is unconditional - run it whether `.gitignore` was just created or was already present.

### 2a. Update mode algorithm

This step runs only when Step 2 detects an existing configured `AGENTS.md` (update run).

**Compute the diff** — compare current `AGENTS.md` and adjacent files against what Step 1 discovery + confirmation implies:

0. **Pre-AGENTS.md migration (CLAUDE.md only)** — runs BEFORE item 1 below. Detect pre-AGENTS.md layout via both:
   - Root `AGENTS.md` is absent, AND
   - Root `CLAUDE.md` exists and contains more than the `@AGENTS.md`/`@MEMORY.md` import lines and the memory marker and pointer lines (i.e. has real content - prose, sections, or instructions beyond those imports).

   If detected, run a Worker+Skeptic split before Step 2a's other items. If NOT detected (both `AGENTS.md` and a non-pointer `CLAUDE.md` exist, or `CLAUDE.md` is already just the import pointer line(s) (`@AGENTS.md`, `@MEMORY.md`, memory marker, memory pointer), or neither exists), skip item 0 entirely and proceed to item 1.

   **Main agent pre-work (inline, before spawning Worker):** read the existing root `CLAUDE.md` and classify its content into three buckets:
   - **agentic** - content that belongs in the scaffolded `AGENTS.md`: project description, `## Decisions`, repo structure map, `## Tools`, `## Docs`, `## Conventions`, `## Session start`, tracker metadata, setup command sequences. This is dinostack's canonical project-instructions surface.
   - **project-specific-keep** — content the user may want to keep in a Claude-Code-specific file: user-authored prose addressed specifically to Claude Code ("Claude, when you see X, do Y"), Claude Code MCP conventions, or any explicit Claude-only guidance. Residual `CLAUDE.md` content after the split.
   - **stable-facts** - content that reads as "what we learned" or "here is how it works" (detailed rationale paragraphs, implementation details, decision alternatives considered, dated observations). Destined for `MEMORY.md` per the `- **YYYY-MM-DD:** [what and why]` format described in Step 3.

   **Spawn Worker** (labeled "CLAUDE.md split Worker") with the following, each conductor-composed section a slot per `content/references/subagent-protocol.md` §11 Output Expectations, "**Brief section form**":
   - The raw existing root `CLAUDE.md` content.
   - The three-bucket classification above, with the main agent's pre-classification notes.
   - The target `AGENTS.md` structure (from Step 3 template).
   - Instruction to produce three artifacts:
     1. **Proposed `AGENTS.md`** — the dinostack canonical file, conforming to the Step 3 structure, populated from the agentic bucket.
     2. **Residual `CLAUDE.md`** - contains only the project-specific-keep bucket. If this bucket is empty after the split, the Worker must return `CLAUDE.md: empty` so the conductor can replace the file with the `@AGENTS.md` import plus the memory marker and pointer lines of item 12 (root `MEMORY.md` is already ensured by this run's Step 8 seeding).
     3. **`MEMORY.md` additions** — stable-facts bucket formatted as `- **YYYY-MM-DD:** [what and why, one-two sentences]` entries using today's date.

   **Spawn Skeptic** (fresh, background) with this adversarial brief verbatim, followed by the Global-context input set (`## Global-context inputs` block per `content/references/skeptic-protocol.md` Section 4.5 - fields 1-3 are `n/a - internal scaffolding artifact review (no code diff, no architect plan/Brief/qa_criteria applies)`; field 4 (per-consumer impact table) is `n/a - internal scaffolding artifact (not a shared-utility surface, no per-consumer impact table applies)`; field 5 is the original root `CLAUDE.md` path; field 6 leads with `init-project-<run id>-e<N> | ` (run id: 4 hex characters minted once, the first time this step runs; N: the `edit` iteration, 0 first; skeptic-protocol.md §4.5) and then the three proposed artifacts' file paths or inline content; field 7 (conductor spawn brief) is `n/a - internal scaffolding artifact (no conductor claim-bearing brief text distinct from the artifact itself)`), then the Worker's three artifacts to review:

   > "Does the split preserve every fact and instruction from the original CLAUDE.md? For each bucket: is any agentic content still sitting in the residual CLAUDE.md that should have moved to AGENTS.md? Is any project-specific Claude-only instruction incorrectly promoted to the tool-agnostic AGENTS.md where Codex/Cursor/Gemini will also read it? Are the MEMORY.md additions stable facts (rationale, dated observations) rather than temporary task state? Is the proposed AGENTS.md under 45 lines and does it have all required sections (H1, overview paragraph, Decisions, Tools, Docs, Conventions, Session start)? Did any implementation detail or rationale paragraph remain in AGENTS.md that belongs in MEMORY.md instead? Is the residual CLAUDE.md genuinely Claude-Code-specific, or is it agentic content that was dropped into the wrong bucket?"

   Require the standard sign-off format: `No unresolved Critical or Major findings. Sign-off granted. ... Findings: ... Reviewed: ... Active search: ... Test-CI-wiring check: ... Neutrality check:` (verdict first - see `content/agents/skeptic.md` §Sign-off format)

   **PRESENT the three-way split to the user BEFORE applying** (diff-style preview):

   ```
   Pre-AGENTS.md migration detected. Proposed split of root CLAUDE.md:

   ─── Proposed AGENTS.md (NEW) ───────────────────────────────
   [Worker's proposed AGENTS.md content]

   ─── Residual CLAUDE.md (AFTER) ─────────────────────────────
   [Worker's residual CLAUDE.md content, OR "(empty - will be replaced with the @AGENTS.md import plus the memory marker and pointer lines)"]

   ─── MEMORY.md additions (APPEND) ───────────────────────────
   [Worker's MEMORY.md entries]

   Accept this split? [y/N/edit]
   ```

   Accept:
   - `y` / `yes` / `1`: apply the split. Write the proposed `AGENTS.md`. Write the residual `CLAUDE.md`; if the residual is empty, replace `CLAUDE.md` with the `@AGENTS.md` import plus the memory marker and pointer lines of item 12 instead (root `MEMORY.md` is already ensured by Step 8 seeding within this same run). Append the MEMORY.md entries per Step 3's semantic-dedup merge rule. **An empty reply does NOT apply** - this is a destructive three-way write; require an explicit `y`.
   - `n` / `no` / `2` / an empty reply: abort the pre-AGENTS.md migration for this run. Do NOT proceed to items 1+ of Step 2a (which assume AGENTS.md exists) - instead, print: "Pre-AGENTS.md migration declined. Existing CLAUDE.md left untouched. /ds-init-project cannot continue in update mode without a canonical AGENTS.md. Re-run /ds-init-project later, or run the greenfield creation flow manually." and exit the command.
   - `edit` / `e`: prompt for a free-form correction nudge ("What should change? One or two sentences."), then re-spawn the Worker with the original CLAUDE.md plus the user's nudge, re-spawn a fresh Skeptic (same run id, N incremented in its field 6 key), and present the revised three-way split. **Iteration cap: 3.** After 3 `edit` iterations, fall back to: "Three edit iterations reached. The split still needs manual review. Aborting /ds-init-project; edit CLAUDE.md and AGENTS.md manually, then re-run /ds-init-project." and exit.

   After a `y`-accepted split completes, proceed to item 1 below. The downstream items now operate against the newly-written `AGENTS.md`.

1. **Legacy `## Linear` migration** — if `## Linear` exists but is missing `Workspace:` or `QA assignee ID:` fields:
   - **First, check Step 1 tracker state.** If the user declined tracker in Step 1 (`no tracker` / "neither" / "skip" / the default option or an empty reply on the tracker prompt), do NOT prompt for Linear workspace slug, QA assignee UUID, or any other Linear field. Instead, ask ONCE - framed as contradiction resolution, not as a follow-up about whether to set up Linear:

     > "I see a `## Linear` section in AGENTS.md but you declined tracker setup in Step 1. Remove the `## Linear` section? [y/N]"

     Accept `y` / `yes` / `1` as yes (plan removal of `## Linear`). Accept `n` / `no` / `2` / empty as no (leave `## Linear` as-is; do not migrate, do not prompt for any field). Either way, do not ask anything else about Linear in this run.
   - **Otherwise** (user accepted or confirmed Linear, or tracker is unspecified and there was no Step 1 decline):
     - Attempt to derive `Workspace`: scan git remote origin URL and last 50 commit messages for `linear.app/<slug>/` URL patterns. Use the slug if found.
     - Attempt to derive `QA assignee ID`: check for any UUID-shaped value already in the section.
     - Prompt only for values that could not be derived: "What is your Linear workspace slug?" and/or "What is the Linear QA assignee UUID? (optional - reply `skip` to leave it unset)". `skip` or an empty reply leaves it unset.
     - Rewrite `## Linear` in place using the new canonical shape (see Step 11a for shape). Preserve `Projects:` if present. Preserve the old `Default assignee:` name as a comment line if it existed and differs from any new UUID.

2. **Tracker mutual exclusion** - Linear, Jira, and Fibery are mutually exclusive:
   - If user confirmed Jira during Step 1 and `## Linear` exists: plan to remove `## Linear` and write `## Tracker` (Jira shape).
   - If user confirmed Linear and `## Tracker` (Jira or Fibery) exists: plan to remove `## Tracker` and write `## Linear` (Linear shape).
   - If user confirmed Fibery and `## Linear` exists: plan to remove `## Linear` and write `## Tracker` (Fibery shape, Step 11c). Jira and Fibery share `## Tracker`: confirming one while the section holds the other plans a rewrite of `## Tracker` in the confirmed tracker's shape.
   - If the user **declined** tracker in Step 1 and either `## Linear` or `## Tracker` exists: handle the same way as the legacy migration in case 1 above — ask ONCE as a contradiction-resolution prompt ("I see `## [Linear|Tracker]` in AGENTS.md but you declined tracker setup in Step 1. Remove the section? [y/N]"). If yes, plan removal. If no, leave the section untouched. Do not prompt for any tracker field.
   - If no tracker change: leave existing section untouched.

3. **`## Tools` backfill** — for each new CLI tool discovered in Step 0 that is not already present in `## Tools`: plan to append it. Never touch existing entries. Match on CLI name (e.g. `psql`, `mongosh`, `gh`). If a dep-audit command was derived in Step 0 and no dep-audit entry exists in `## Tools`: plan to append it (e.g. `- Dependency audit: use \`npm audit --json\` for vulnerability scans`). **Honor Step 1 declines in backfill:** if the user declined `gh` (`no gh` / `skip gh`), do not append a `gh` entry even if `gh` was detected on PATH. If the user declined dep audit (`no dep audit` / `skip dep audit`), do not append a dep-audit entry even if a command was derived.

4. **Missing sections** — if `## Docs` or `## Conventions` is absent: plan to add them (same content as greenfield template).

5. **`docs/` directories** — plan to create any missing subdirectories.

6. **`.agentic/qa.md`** — if web UI was confirmed **and the user did not decline web UI in Step 1** (`no web UI` / `skip web UI`) and file does not exist (checked via resolver: `.agentic/qa.md` OR legacy `.claude/qa.md`): plan to create it at `.agentic/qa.md`. Also plan to create `tests/visual-baselines/.gitkeep` if it does not exist. If the user declined web UI, do not create either file and do not prompt for port or command.

7. **`.agentic/deploy.md`** — if release signals were detected **and the user did not decline release in Step 1** (`no release` / `skip release`) and file does not exist (checked via resolver: `.agentic/deploy.md` OR legacy `.claude/deploy.md`): plan to create it at `.agentic/deploy.md` using the same template as Step 6a. If the user declined release, do not create the file and do not prompt for deploy command or rollback procedure.

8. **`.agentic/learnings.md`** - if the file does not exist: plan to create it at `.agentic/learnings.md` with content identical to the canonical template at `content/templates/.agentic/learnings.md` (from the `dinostack` install, not the target project - header, `## Entry types`, `## Format`, empty `## Index`, and empty `## Entries` sections - no entries).

   Always created (unconditional). This file is committed, not gitignored.

8a. **`.agentic/qa-regressions.md`** — if the file does not exist (resolver check: neither `.agentic/qa-regressions.md` nor legacy `.claude/qa-regressions.md`): plan to create it at `.agentic/qa-regressions.md` with the following stub (header and `## Entries` heading, no entries):

   ```markdown
   # QA Regressions

   Curated index of QA-found behavioral regressions. Architects read this when authoring qa_criteria.scenarios[] on any ticket touching a listed surface.

   ## Entries
   ```

   Always created (unconditional). Only-if-absent / never-overwrite discipline. This file is committed, not gitignored. See `content/references/qa-regression-obligation.md` for the canonical entry schema and dedupe rules.

9. **Auto-memory directory** — if the user declined auto-memory in Step 1 (`no auto-memory` / `skip auto-memory pin`): skip entirely. If `.claude/settings.local.json` already has `autoMemoryDirectory` set (to any value): leave it alone (idempotent — user's existing preference wins, even if it differs from the Step 0 selection). If the file exists but lacks the `autoMemoryDirectory` key: plan to merge it in using the selected path from Step 0 (do not overwrite other keys in the file). If the file does not exist: Step 7 handles creation with the key present. If auto-memory was declined but the key is already set on disk: leave it (do not remove — user's existing preference wins).

10. **`.agentic/preferences.json`** — if the file does not exist: plan to create it with `{}` as content.

10a. **`.agentic/config.json`** — if the file does not exist: plan to create it with the documented defaults (see Step 6f). Never overwrite an existing `.agentic/config.json` — it is operator-tunable and the user's existing values win.

11. **Legacy path migration (`.claude/<name>.md` → `.agentic/<name>.md`)** — for each of `qa.md`, `deploy.md`, `findings.md`, `tracking.md`, `learnings.md`, `qa-regressions.md`:
    - **Both paths exist** (e.g. `.claude/findings.md` AND `.agentic/findings.md` both on disk): refuse to migrate. Emit a **Major warning** in the diff preview block listing each conflicting pair: `WARNING (Major): both .claude/<name>.md and .agentic/<name>.md exist for <name>. Cannot decide which is canonical. Resolve manually (remove or merge one) before re-running /ds-init-project.` Do NOT proceed to apply any changes — block the "Proceed? [y/N]" confirmation until the conflict is resolved.
    - **Only legacy `.claude/<name>.md` exists**: plan to migrate via `git mv .claude/<name>.md .agentic/<name>.md`. Before planning the `git mv`, run `git status --porcelain` to verify the working tree is clean of staged or unstaged changes. If dirty, block with: `Cannot migrate legacy .claude/ config while the working tree is dirty. Commit or stash first, then re-run /ds-init-project.` Do NOT stash or commit on behalf of the user.
    - **Only `.agentic/<name>.md` exists** (the normal post-migration state): no action needed.
    - **Neither exists**: no action for this step (creation of the file, if applicable, is handled by items 6-8 above).
    **Per-track coverage:** apply the same four rules to every per-track path (`<track>/.claude/qa.md` and `<track>/.claude/deploy.md`) for every track detected in Step 0. A project may have a mix of migrated and legacy per-track paths; each is evaluated independently.
    List each planned `git mv` in the diff preview under a `Legacy migration:` heading so the user sees the moves before confirming.

12. **Root `CLAUDE.md` memory main-only migration** - root `MEMORY.md` reaches only the main session (Claude Code: DinoStack's `session-start-memory` SessionStart hook), never subagents. Write these two lines byte-exact:
    ```
    <!-- dinostack:memory-main-only -->
    MEMORY.md (durable facts, operator rulings) is not auto-loaded. Main session: a DinoStack SessionStart hook delivers it whole, or its head plus a directive for the rest - follow that directive; if neither is in context, grep on demand and Read only bounded windows around hits, never the whole file at once. Subagents: grep on demand (`grep -n -i '<topic>' MEMORY.md`); if your worktree lacks it, grep the primary checkout's copy, never Read it (Read is denied there).
    ```
    - **IMPORT** = a line equal, after trimming whitespace, to `@MEMORY.md` or `@./MEMORY.md`, in root `CLAUDE.md`, `.claude/CLAUDE.md`, or `CLAUDE.local.md`. **MARKER present** = root `CLAUDE.md` has a line equal, after trimming, to the first line above.
    - **Host guard (first):** if `CLAUDECODE=1` and `session-start-memory.py` does not appear in `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json`, plan no change and report "Memory main-only migration skipped: run the DinoStack installer or ds-update, then re-run /ds-init-project." If `CLAUDECODE` is unset, add the report line "Claude Code teammates without the DinoStack installer fall back to the pointer line."
    - **(a) IMPORT present, MARKER absent:** replace the first root `CLAUDE.md` IMPORT line with the two lines (if root `CLAUDE.md` has no IMPORT, append a blank line plus the two lines, creating the file with `@AGENTS.md` first if absent); delete every other IMPORT line in all three files; then run the audience triage below.
    - **(b) MARKER present, no IMPORT:** if the line after the MARKER starts with `MEMORY.md (durable facts, operator rulings) is not auto-loaded.` but differs from the second line above (a stale pointer from an earlier template), replace that one line with the second line above; otherwise no action.
    - **(c) MARKER and IMPORT present:** delete every IMPORT line in all three files and refresh a stale pointer as in (b); no triage.
    - **(d) Neither, root `CLAUDE.md` exists:** append a blank line plus the two lines; no triage.
    - **(e) Neither, no root `CLAUDE.md`:** create it with `@AGENTS.md`, then the two lines; no triage.
    - Preserve every other byte of every file. **Dangling guard:** if root `MEMORY.md` is absent, seed the Step 8 stub; never overwrite an existing `MEMORY.md`.
    - **Audience triage (state (a) only; one Worker drafts, one Skeptic reviews; proposals join this diff preview):** classify each MEMORY.md entry (two-tier projects, where `ds-memory-capture detect` reports `two-tier` or `two-tier-unresolved`: each index line names `.agentic/memory-shards/<id>.md` - classify from the shard body and promote the body's fact, never the index line). QA sandbox traps and QA seeding facts go to a `## Knowledge` entry in `.agentic/qa.md`; local-stack recipes and test-env gotchas go to root `AGENTS.md` or a track's `<dir>/AGENTS.md` (ensure `<dir>/CLAUDE.md` contains an `@AGENTS.md` line, creating it if absent); standing operator rulings and conductor-behavioral rules stay in MEMORY.md only. Skip any fact the target already states. Root `AGENTS.md` grows by at most 8,192 bytes. Never edit MEMORY.md or any shard.
    List each planned change under a `Memory main-only:` heading.

13. **Multi-repo workspace worktree hooks** - if Step 0 detected a multi-repo workspace and the user did not decline it (`no worktree hooks`): in the preview, run the Step 5a block with `MODE=plan` and list its lines under a `Worktree hooks:` heading; after "y", run it with `MODE=apply`. It copies a script only when absent, reports an edited script as "differs from template, left untouched", adds both hook events only when neither exists, and adds `worktree.bgIsolation` only when that key is absent.

**Present the diff:**

```
Here's what I'd update:

  AGENTS.md:
    - Migrate ## Linear to new shape (Workspace: [value], QA assignee ID: [value or "not set"])
    - Append to ## Tools: [new entry]

  .agentic/qa.md:
    - Create (not found, web UI detected as [framework] on port [N])

  .agentic/deploy.md:
    - Create (not found, release signal detected: [type])

  docs/research/:
    - Create .gitkeep (directory missing)

No changes needed for: .gitignore, .claude/settings.json, [track] AGENTS.md files.

Proceed? [y/N]
```

On "y": apply all planned changes. On "n" or an empty reply: abort with "Update cancelled. No files were modified."

**Never destroy existing content.** All changes are additive or migrate-in-place. The `## Decisions` and `## Conventions` content in `AGENTS.md` is never overwritten — sections are only added if absent.

After applying changes, skip to Step 12 (Summary) — do not re-run Steps 3 through 11.

### 3. Create or update root `AGENTS.md`

**If `AGENTS.md` does not exist:** create from scratch using the template below. There is no existing content to preserve - proceed directly. Also create a `CLAUDE.md` at the project root containing `@AGENTS.md` followed by the memory marker and pointer lines of Step 2a item 12, so Claude Code loads the project instructions while `MEMORY.md` reaches only the main session via DinoStack's SessionStart hook. (Step 8 seeds the root `MEMORY.md` stub.)

**Risk-profile marker (from the 0a-profile dialogue).** Placement is governed entirely by the `## Activation` section's conditional-assembly rules (see the template below, profile sub-block). When INIT_PROFILE is `relaxed` or `strict`, the active `agentic-engineering-profile: <value>` line is emitted *inside* the `## Activation` section in place of the commented `<!-- agentic-engineering-profile: default -->` helper (never both - that would contradict). When INIT_PROFILE is null (operator kept the current default) or `default`, the section emits the commented profile helper instead and no active profile line is pinned - identical to today's resolution behavior (the global profile applies). Do not write a bare profile line elsewhere in `AGENTS.md`; the `## Activation` section is the single source of placement truth.

**If `AGENTS.md` exists:** use the additive managed-block approach. No Worker is spawned; no existing content is removed, reordered, or compressed. The only change to the file is the addition or refresh of a delimited managed block. All user-authored content outside that block is left untouched. This command does NOT write any entries to `MEMORY.md` on the custom-file path.

**Step 3 existing-file procedure (sub-steps in order):**

**3a. Decide whether a change is needed; back up only if so.** Run 3b, 3d-pre, and (when 3d-pre does not fire) 3c first to compute the would-be managed block. If a managed block already exists and the would-be block is byte-for-byte identical to it (idempotent re-run), make NO change - no backup, no write - and report "AGENTS.md: managed block already current - no changes made." Otherwise: obtain a UTC timestamp via `date -u +%Y%m%dT%H%M%SZ`, copy `AGENTS.md` to `AGENTS.md.bak-<timestamp>`, and append the line `AGENTS.md.bak-*` to `.gitignore` if that exact glob is not already present (additive; do not duplicate). Report "Backup created: AGENTS.md.bak-<timestamp>".

**3b. Locate or prepare the managed block.** Use the exact markers (verbatim, copied from `.claude/install.sh`): begin `<!-- BEGIN managed-by-agentic-engineering -->`, end `<!-- END managed-by-agentic-engineering -->`. If absent: the block will be appended at end of file, preceded by one blank line. If present: it will be replaced from begin-marker through end-marker inclusive, via a non-greedy DOTALL match anchored on those exact strings (mirror the `re.sub` in `.claude/install.sh`).

**3d-pre. Guard - preserve a user-authored `## Activation` section.** Scan the file OUTSIDE the begin/end block range for a line beginning `## Activation`. If FOUND: do NOT emit a `## Activation` heading inside the managed block; leave the user's `## Activation` section and every marker line inside it completely untouched; the managed block will contain ONLY the profile helper (resolved per 3d); SKIP step 3c entirely; surface "Note: an existing ## Activation section was found and left as authored. The managed block adds only the resolver profile helper." If NOT FOUND: proceed to 3c.

**3c. Resolve the activation marker (only when 3d-pre did not fire).** Choose the activation state by this PRIORITY, highest first:
  1. A bare active `agentic-engineering: opt-in` or `agentic-engineering: opt-out` line OUTSIDE the managed block -> MOVE it: remove that line from the file and use its value.
  2. Else, an active (uncommented) `agentic-engineering:` marker already INSIDE the existing managed block -> preserve its value (re-emit the same active line on refresh).
  3. Else, the Step 0a activation decision: if the operator explicitly chose opt-in for this project, use an active `agentic-engineering: opt-in` line (mirror the greenfield template's Step 0a handling).
  4. Else, use the commented `<!-- agentic-engineering: opt-out -->` helper (inert default).

**3d. Assemble the managed block.** Resolve the PROFILE line by the same priority: an active (uncommented) `agentic-engineering-profile:` line already inside the existing block is preserved; else INIT_PROFILE (relaxed/strict emit an active line; default/null emit the commented helper). Because both the activation (3c) and profile lines are reproduced from any existing active value, regeneration of an unchanged block is a FIXED POINT - a second run reproduces it byte-for-byte and 3a NO-OPs.

When 3d-pre did NOT fire, the block contains a `## Activation` heading plus the resolved activation + profile lines, e.g. (base case: no active marker resolved, profile default):
```markdown
<!-- BEGIN managed-by-agentic-engineering -->
## Activation
<!--
  dinostack governs how work is done in this project.
  Run /ds-status to see the resolved mode, profile, and whether it is active here.

  This project is ACTIVE by default. To turn it off for this project only,
  uncomment the marker line just below this block.
-->
<!-- agentic-engineering: opt-out -->

<!--
  Optional review strictness: relaxed | default | strict.
  Uncomment the line below to override the global setting for this project.
-->
<!-- agentic-engineering-profile: default -->
<!-- END managed-by-agentic-engineering -->
```
If 3c resolved an ACTIVE marker (e.g. a preserved or moved `agentic-engineering: opt-out`/`opt-in`), emit that as an uncommented line in place of the commented helper (never both). Same for an active profile line.

When 3d-pre DID fire, the block omits the `## Activation` heading and the activation line, containing only the profile helper (or active profile line), e.g.:
```markdown
<!-- BEGIN managed-by-agentic-engineering -->
<!--
  Optional review strictness: relaxed | default | strict.
  Uncomment the line below to override the global setting for this project.
-->
<!-- agentic-engineering-profile: default -->
<!-- END managed-by-agentic-engineering -->
```

**3e. Report.** On change: "AGENTS.md updated: added/refreshed the managed block. All prior content preserved. Backup at AGENTS.md.bak-<timestamp>." On no-op: "AGENTS.md: managed block already current - no changes made."

**`AGENTS.md` template (use for new files):**
- H1: project name
- One-paragraph description. If no description was provided, use `<!-- TODO: Add one-paragraph description -->` as the placeholder.
- `## Activation` section - **always emitted** (every mode, every profile). It is the first section after the description so a reader sees, immediately, that dinostack governs the project and how to inspect or change that. This section is the **single source of placement truth** for the activation and profile markers: Step 0a-mode and Step 3's risk-profile rule both write their active marker lines *into* this section (see "Conditional assembly" below) rather than as bare lines elsewhere. Use HTML comments (`<!-- -->`) for all explanatory text - chosen deliberately over the `#`-prefixed style used by `## PR Workflow` because a leading `#` renders as an H1 heading.

  **Base block (emitted verbatim in the common case - global mode `opt-out`, no project profile override):**
  ```markdown
  ## Activation
  <!--
    dinostack governs how work is done in this project.
    Run /ds-status to see the resolved mode, profile, and whether it is active here.

    This project is ACTIVE by default. To turn it off for this project only,
    uncomment the marker line just below this block.
  -->
  <!-- agentic-engineering: opt-out -->

  <!--
    Optional review strictness: relaxed | default | strict.
    Uncomment the line below to override the global setting for this project.
  -->
  <!-- agentic-engineering-profile: default -->
  ```

  **Conditional assembly** - the section is always emitted, but two facts can change which lines are active vs. commented. Resolve both before writing:

  1. **Opt-in activation case** (global mode `opt-in` AND the user said yes in Step 0a). The section leads with an *active* (uncommented) `agentic-engineering: opt-in` line at the top, above the explanatory comments. Reword the first comment block so it reads correctly for an opted-in project (it is no longer "ACTIVE by default"). KEEP the commented opt-out helper - it documents the reverse toggle. Emit:
     ```markdown
     ## Activation
     agentic-engineering: opt-in
     <!--
       dinostack governs how work is done in this project.
       Run /ds-status to see the resolved mode, profile, and whether it is active here.

       This project is opted in (global mode is opt-in). To turn it off for this
       project only, remove the opt-in line above, or uncomment the marker line below.
     -->
     <!-- agentic-engineering: opt-out -->
     ```
     Follow it with the same profile sub-block described in rule 2.

  2. **Profile sub-block** (governs the profile lines in BOTH the base and opt-in cases):
     - If `INIT_PROFILE` is null (operator kept the current default, or chose `default`): emit the commented profile helper from the base block verbatim (the `<!-- agentic-engineering-profile: default -->` line and its explanatory comment). The global profile applies; nothing is pinned.
     - If `INIT_PROFILE` is `relaxed` or `strict`: emit an *active* (uncommented) `agentic-engineering-profile: <value>` line in place of the commented helper, and DO NOT also emit the commented `<!-- agentic-engineering-profile: default -->` helper (that would contradict the active line). Keep the short explanatory comment that introduces the profile line, but reword it so it does not reference a `default` value that is no longer chosen, e.g.:
       ```markdown
       <!--
         Review strictness for this project (relaxed | default | strict).
         Change the value below or remove the line to fall back to the global setting.
       -->
       agentic-engineering-profile: strict
       ```

  **Resolver safety (do not break this).** The activation marker scan (`content/sections/01-activation-preflight.md`, marker-scan step) is a case-insensitive whole-line match that tolerates only leading/trailing whitespace and an optional `- ` list prefix. A line wrapped in `<!-- ... -->` does NOT match (the `<!-- ` prefix and ` -->` suffix are not whitespace), so commented marker lines are inert until the operator uncomments them. Only the *active* (uncommented) lines emitted by the conditional assembly above are resolver-visible.

  **HTML-comment gotcha (do not introduce).** An HTML comment body cannot contain the literal two-hyphen sequence or the comment terminator - either ends the comment early. None of the comment prose above uses it; preserve that property if you reword any comment.
- `## Decisions` - resolved architecture decisions as brief bullets - fill in as the project takes shape. Use a single TODO bullet placeholder if no decisions are known yet. Label it clearly: "Resolved architecture decisions as brief bullets - fill in as the project takes shape."
- Repo structure map listing each track directory with a one-line description (omit if no tracks were named)
- Note: "Each track directory has its own `AGENTS.md` with deeper context." (omit if no tracks were named)
- `## Tools` section - document the CLI tools confirmed in Step 1:
  ```markdown
  ## Tools
  - GitHub operations: use `gh` CLI - do not use GitHub MCP
  - [Database CLI if applicable, e.g.: Database operations: use `psql` with `$DB_URL`]
  - [Dep audit if applicable - use the command derived in Step 0 from the detected package manager: `npm audit --json` for npm, `pnpm audit --json` for pnpm, `yarn audit --json` for yarn, `pip-audit` for pip/poetry, `cargo audit` for cargo, `govulncheck ./...` for go. Do NOT hardcode `npm audit` for non-npm projects.]
  ```
  Include the `gh` line only if `gh` was detected or confirmed **and not declined** in Step 1 (`no gh` / `skip gh`); include the database line only if a DB CLI was specified; include the dep-audit line only if a dep-audit command was derived in Step 0 **and not declined** in Step 1 (`no dep audit` / `skip dep audit`), and use the exact command derived there.
- `## Docs` section:
  ```markdown
  ## Docs
  - `docs/planning/` - pre-implementation design artifacts
  - `docs/research/` - research notes and reference material
  - `docs/technical/` - implementation specs and architecture
  - `docs/overview/` - high-level summaries and onboarding docs
  ```
  Always include this section.
- `## Conventions` - include the glossary line as a fixed bullet, plus a single TODO bullet placeholder; filled in as the project evolves.
  ```markdown
  ## Conventions
  - **Glossary** - see `glossary.md` for the project's domain terms (Ubiquitous Language).
  - <!-- TODO: Add project conventions as they emerge -->
  ```
- `## PR Workflow` section - optional reviewer assignment fallback (commented out by default; CODEOWNERS takes precedence when present):
  ```markdown
  ## PR Workflow
  # Uncomment and fill in Reviewers: only if you have NO CODEOWNERS file and want
  # automatic reviewer assignment when /ds-implement-ticket marks a PR ready for review.
  # CODEOWNERS (at .github/CODEOWNERS, docs/CODEOWNERS, or repo root) takes precedence.
  # Reviewers: github-user-1, github-user-2
  ```
  Always include this section (commented out). It is a no-op until the operator explicitly uncomments it.
- `## Session start` section - tool-agnostic instruction for the session agent to verify scaffolding on the first interaction of each new session:
  ```markdown
  ## Session start
  - On the first interaction of a new session, silently check that `/ds-init-project` scaffolding exists. Check each item only if its precondition holds:
    - Root `AGENTS.md` has required sections (`## Tools`, `## Docs`, `## Conventions`, `## Session start`) - always check.
    - `.claude/settings.json` - always check.
    - `docs/{planning,research,technical,overview}/` - always check.
    - `docs/overview/vision.md` and `docs/overview/requirements.md` - always check.
    - Seeded `MEMORY.md` at `<cwd>/MEMORY.md` - always check.
    - `.agentic/qa.md` (or legacy `.claude/qa.md`) - only if this project has a web UI.
    - `.agentic/deploy.md` (or legacy `.claude/deploy.md`) - only if release signals apply to this project.
    - `.agentic/tracking.md` (or legacy `.claude/tracking.md`) - only if a tracker was confirmed during `/ds-init-project`.
    - `.agentic/learnings.md` - always check.
    - `docs/overview/_proposed/outcome-rubric.md` - only if product-discovery was run and a rubric was staged (check for the file's existence and the staged-proposal banner; if present, remind the operator to copy the rubric into the Brief before engineering starts).
  - Filesystem existence only - no LLM reasoning pass. Per-track scaffolds (`[track]/AGENTS.md`, `[track]/.agentic/qa.md`, `[track]/.agentic/deploy.md`) are out of scope for this session-start check - do not flag them.
  - Do NOT include `.agentic/preferences.json` or `.claude/settings.local.json` in the "missing" list. Both are gitignored per-developer files; their absence on a fresh checkout is expected and handled elsewhere (Step 6c creates `.agentic/preferences.json`; Step 7 creates `.claude/settings.local.json`).
  - If `.agentic/preferences.json` exists and contains `"skipScaffoldingCheck": true`, skip the check entirely.
  - If anything is missing, prompt the user ONCE per session on one line: `Scaffolding check: missing [list]. Re-run the init-project scaffolding command (/ds-init-project in Claude Code, equivalent command in your tool) to fix? [y/N/never]`. `y` runs it; `N` or an empty reply defers to the next session; `never` performs a read-modify-write on `.agentic/preferences.json`: read the existing JSON (or `{}` if absent), set `skipScaffoldingCheck: true`, write the merged object back. Do not overwrite other keys.
  ```

Keep it under 45 lines.

If Step 0 detected a multi-repo workspace and the user did not decline worktree hooks, add this bullet under `## Conventions`: "**Multi-repo workspace** - isolation spawns go through `.claude/hooks/worktree-create.sh`: write the target repo name to `.agentic/worktree-target`, then spawn; spawns into different repos go in separate turns. See DinoStack `content/references/subagent-protocol.md` §Multi-repo workspace."

If the project shows parallel fan-out signals (3 or more distinct modules or tracks, complex orchestration history in git log, or prior multi-unit plans visible in docs/planning/), add a note in the scaffolded root AGENTS.md under `## Conventions`: "`.agentic/tasks.jsonl` is the task coordination surface for multi-unit orchestration plans."

### 4. Create subdirectory `AGENTS.md` files

If the user provided no tracks (skipped, said "none", or "not yet"), skip this step entirely.

For each track the user named, **only create `[track]/AGENTS.md` if it does not already exist** - never overwrite an existing track `AGENTS.md`. For missing ones, create with:
- H1: `[Project Name] - [Track Name]`
- `## Stack` section with a TODO bullet
- `## Key Conventions` section with a TODO bullet
- A brief note: "Fill this in as the track is built out."

These are intentionally sparse stubs - they grow with the code.

### 5. Create `.claude/settings.json`

Only create if it does not already exist. Content:

```json
{}
```

MCP servers are not added by default - prefer CLI tools (`gh`, `psql`, etc.). Only add MCP blocks if there is a specific reason.

### 5a. Install multi-repo workspace worktree hooks

Run only when Step 0 detected a multi-repo workspace and the user did not decline it (`no worktree hooks`). Otherwise skip silently. Background: `content/references/subagent-protocol.md` §Multi-repo workspace.

Run from the project root with `MODE=apply` (Step 2a item 13's preview uses `MODE=plan`, which prints the same lines prefixed `would` and writes nothing). The `AE_BOOT` line only locates the resolver library, as in `/ds-evaluate`. Both templates must exist and `settings.json` must parse before anything is copied or written; otherwise the block copies nothing, writes nothing, and exits 1 naming the reason.

```bash
MODE=apply
AE_BOOT="$(python3 -c 'import json, os; print(json.load(open(os.path.expanduser("~/.agentic/agentic-engineering-config.json"))).get("repo_dir", ""))' 2>/dev/null)"
REPO_DIR=""
. "${AE_BOOT:-$HOME/DinoStack}/scripts/lib/repo-dir.sh" && resolve_repo_dir --quiet && REPO_DIR="$AE_REPO_DIR"
if [ -z "$REPO_DIR" ]; then
  echo "cannot resolve the DinoStack checkout - worktree hooks not installed" >&2
  false
else
  python3 - "$REPO_DIR/content/templates/multi-repo-workspace" .claude "$MODE" <<'PY'
import filecmp, json, os, shutil, sys
src_dir, claude_dir, mode = sys.argv[1:4]
scripts = ("worktree-create.sh", "worktree-remove.sh")
missing = [s for s in scripts if not os.path.isfile(os.path.join(src_dir, s))]
if missing:
    print("templates missing in %s (%s): hooks not installed" % (src_dir, ", ".join(missing)))
    sys.exit(1)
path = os.path.join(claude_dir, "settings.json")
try:
    with open(path) as fh:
        text = fh.read()
except FileNotFoundError:
    text = "{}"
try:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
except ValueError:
    print("settings.json unparseable: hooks not installed")
    sys.exit(1)
pre = "would " if mode == "plan" else ""
copies = []
for s in scripts:
    src, dst = os.path.join(src_dir, s), os.path.join(claude_dir, "hooks", s)
    if not os.path.exists(dst):
        copies.append((src, dst))
        print("%screate .claude/hooks/%s" % (pre, s))
    elif filecmp.cmp(src, dst, shallow=False):
        print(".claude/hooks/%s already current" % s)
    else:
        print(".claude/hooks/%s differs from template, left untouched" % s)
changed = False
hooks = data.get("hooks", {})
if not isinstance(hooks, dict):
    print("settings.json hooks is not an object: hook events left untouched")
elif "WorktreeCreate" in hooks or "WorktreeRemove" in hooks:
    print("WorktreeCreate/WorktreeRemove already configured: left untouched")
else:
    for event, script, timeout in (("WorktreeCreate", "worktree-create.sh", 180),
                                   ("WorktreeRemove", "worktree-remove.sh", 300)):
        hooks[event] = [{"hooks": [{"type": "command",
                                    "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/%s"' % script,
                                    "timeout": timeout}]}]
    data["hooks"] = hooks
    changed = True
    print("%sadd WorktreeCreate and WorktreeRemove hooks" % pre)
worktree = data.get("worktree", {})
if not isinstance(worktree, dict):
    print("settings.json worktree is not an object: bgIsolation left untouched")
elif "bgIsolation" in worktree:
    print("worktree.bgIsolation already set: left untouched")
else:
    worktree["bgIsolation"] = "none"
    data["worktree"] = worktree
    changed = True
    print("%sadd worktree.bgIsolation: none" % pre)
if mode != "apply":
    sys.exit(0)
for src, dst in copies:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o755)
if changed:
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
PY
fi
```

Report every printed line, then:
- The settings file watcher picks up the change; run `/hooks` and restart Claude Code only if `WorktreeCreate` and `WorktreeRemove` are not listed.
- The workspace must be trusted, or the hooks do not run and isolation spawns fail.
- Before each isolation spawn, write the target repo name to `.agentic/worktree-target`.
- An agent worktree may remain after the agent finishes; retire each remaining one with `ds-retire-carrier <path>` when its work is complete (skip a path that is already gone).
- Background sessions at this root edit in place (`bgIsolation: "none"`). `--worktree` and remote-control worktree sessions get a worktree in whichever repo the target file names, but it is not removed on exit; retire it with `ds-retire-carrier <path>`.

### 6. Create `.agentic/qa.md`

Only create if the user confirmed a web UI in Step 1 AND the user did not decline web UI in Step 1 (`no web UI` / `skip web UI`). Only create if the file does not already exist at either `.agentic/qa.md` (preferred) or the legacy `.claude/qa.md` (back-compat). Writers always write to `.agentic/qa.md`. If web UI was declined, skip this step entirely — do not prompt for port, command, or staging URL.

Fill in `command` and `port` from the Step 1 confirmation results. If discovery populated these values and the user confirmed them, use those values directly. Use `TODO` placeholders only for values that were neither discovered nor provided.

Content template:

```markdown
# QA Config

## Dev server
command: [command from Step 1, or TODO]
port: [port from Step 1, or TODO]

## URLs
local: http://localhost:[port from Step 1, or TODO]
staging: <!-- optional: add staging/preview URL here -->

## Preferences
prefer: local

## Viewport canonical sizes
# mobile:  375x667
# tablet:  768x1024
# desktop: 1440x900
# Override per-scenario by setting `viewport: [mobile, tablet, desktop]` in a scenario block.
# Scenarios default to `[desktop]` when no viewport is declared.

## Visual baselines
# Perceptual diff baselines are stored at:
#   tests/visual-baselines/<scenario-id>/<viewport>.png
# First run with perceptual_diff_enabled: true saves baselines and returns INCONCLUSIVE.
# Subsequent runs compare against saved baselines using Playwright toHaveScreenshot.
# Commit baselines to source control after reviewing them.

## Accessibility
# qa-engineer runs axe-core at WCAG AA level by default for `accessibility` method scenarios.
# Default axe tags: [wcag2a, wcag2aa]
# To enforce AAA: set wcag_level: AAA in the scenario (adds wcag2aaa to axe tags).
# To override axe tags directly: set axe_tags: [wcag2a, wcag2aa] in the scenario.
# For capability requirements (axe-core/playwright install): see content/references/capability-preflight.md
```

The `qa-engineer` agent reads this file to know how to start the dev server and which URL to test against. Fill in `staging` if the project has a staging environment. Change `prefer` to `staging` to make qa-engineer default to the staging URL when both are available. The conductor appends to a `## Knowledge` section over time, from entries qa-engineer returns via its qa-knowledge-json payload - do not remove it.

**Multi-track projects.** If two or more tracks have detected web UIs (distinct ports / dev scripts), create a per-track qa.md at `<track>/.agentic/qa.md` for EACH track with its own command/port/URL, AND create a root `.agentic/qa.md` that is an index listing the tracks with pointers. Example root:

```markdown
# QA Config (Multi-track Index)

This project has multiple web UIs. Per-track qa.md files:
- admin/.agentic/qa.md - admin panel (port 4322)
- dashboard/.agentic/qa.md - ops dashboard (port 4321)
- verify/.agentic/qa.md - public verify page (port 4324)

qa-engineer: pick the track based on which one the diff touches.
```

When `qa-engineer` runs, it reads the root first (resolver: `.agentic/qa.md` preferred, legacy `.claude/qa.md` fallback). If the root is an index, it picks the track matching the diff's file paths and reads that track's qa.md for command/port/URLs. **Per-track resolver also applies during the back-compat window**: `<track>/.agentic/qa.md` preferred, `<track>/.claude/qa.md` fallback. Step 2a item 11 plans `git mv` for per-track legacy paths on each update run.

**Visual baseline directory.** When web UI is confirmed, also create `tests/visual-baselines/.gitkeep` so the baseline directory exists before the first `perceptual_diff` run. Only create if the file does not already exist. This gives Playwright a committed home to write baseline PNGs into on first run; operators review and commit baselines afterward.

### 6a. Create `.agentic/deploy.md`

Only create if release signals were detected in Step 0 AND the user has not suppressed the signal ("no release") AND the file does not already exist at either `.agentic/deploy.md` (preferred) or the legacy `.claude/deploy.md` (back-compat). Writers always write to `.agentic/deploy.md`.

Fill in the `command` from the detected release type where possible. Use `TODO` for values that were not detected or confirmed.

Content template:

```markdown
# Deploy Config

## Environments
production: [detected deploy command, e.g. "vercel --prod --yes", or TODO]
staging: <!-- optional: add staging deploy command -->

## Version scheme
[semver | calver | date-based | TODO]

## Changelog
path: CHANGELOG.md  <!-- or detected path -->

## Rollback
command: [TODO - fill in once known]
notes: <!-- e.g. "Vercel: redeploy previous deployment from dashboard" -->

## Preferences
prefer: production
```

The `release-orchestrator` agent reads this file the same way `qa-engineer` reads `qa.md` — it uses these values as defaults for target environment, deploy command, and rollback procedure. Fill in `staging` if the project has a staging environment. Update `command` once the exact deploy command is confirmed.

**Multi-track projects.** If two or more tracks have distinct deploy targets (e.g. Vercel for one, Railway for another, EAS for mobile), create a per-track deploy.md at `<track>/.agentic/deploy.md` for EACH track that deploys, AND create a root `.agentic/deploy.md` that is an index listing the tracks with pointers. Same index/pointer pattern as qa.md above. `release-orchestrator` follows the same resolution: root first via resolver (`.agentic/` preferred, `.claude/` fallback); if index, pick the track matching the diff. **Per-track resolver also applies during the back-compat window**: `<track>/.agentic/deploy.md` preferred, `<track>/.claude/deploy.md` fallback. Step 2a item 11 plans `git mv` for per-track legacy paths on each update run.

### 6b. Create `.agentic/tracking.md`

Always create when a tracker was confirmed in Step 1 (Linear, Jira, or Fibery). Only create if the file does not already exist at either `.agentic/tracking.md` (preferred) or the legacy `.claude/tracking.md` (back-compat). Writers always write to `.agentic/tracking.md`.

This is the operational ticket-tracking surface used by the `orchestration-planner` agent and any command that routes work against tickets. It is separate from the tracker metadata in `AGENTS.md` (which declares team/workspace/project). `tracking.md` is where active work, sprint notes, ticket-status conventions, and any project-specific ticket-flow instructions live.

Content template (Linear):

```markdown
# Tracking

<!-- Read by orchestration-planner and any command that coordinates work against tickets. -->
<!-- Declared team/workspace/project lives in AGENTS.md ## Linear; this file is for active work flow. -->

## Conventions
- Branch prefix: `[TEAM]-<id>-<description>` (e.g. `FRM-12-fix-login`)
- Ticket lifecycle: Backlog -> Ready -> In Progress -> In Review -> QA -> Done
- QA assignee: see `AGENTS.md ## Linear QA assignee ID`

## Active work
<!-- Rolling list of in-flight tickets (optional). Keep short; sprint-scoped. -->

## Commands
<!-- Project-specific lc (linearctl) invocations or policy overrides. -->
```

Content template (Jira):

```markdown
# Tracking

<!-- Read by orchestration-planner and any command that coordinates work against tickets. -->
<!-- Declared project key / base URL lives in AGENTS.md ## Tracker; this file is for active work flow. -->

## Conventions
- Branch prefix: `[PROJECT]-<id>-<description>` (e.g. `PROJ-42-add-auth`)
- Ticket lifecycle: <state names from your Jira workflow>
- QA transition: see `AGENTS.md ## Tracker JIRA_QA_TRANSITION`

## Active work
<!-- Rolling list of in-flight tickets (optional). -->

## Commands
<!-- Project-specific atlassian-mcp calls or policy overrides. -->
```

Content template (Fibery):

```markdown
# Tracking

<!-- Read by orchestration-planner and any command that coordinates work against tickets. -->
<!-- Declared workspace / databases live in AGENTS.md ## Tracker; this file is for active work flow. -->

## Conventions
- Branch prefix: `[Prefix]-<id>-<description>` (e.g. `Task-4958-fix-login`), where `[Prefix]` is a `FIBERY_DATABASES` prefix
- Ticket lifecycle: <state names from your Fibery databases' workflow>
- State overrides: see `AGENTS.md ## Tracker FIBERY_STATE_*`

## Active work
<!-- Rolling list of in-flight tickets (optional). -->

## Commands
<!-- Project-specific Fibery connector (mcp__claude_ai_Fibery__*) calls or policy overrides. -->
```

Read by the `orchestration-planner` agent at plan time (step 7 of its brief). A missing `tracking.md` is non-fatal - the planner falls back to AGENTS.md's tracker section for basic metadata.

**Track-level tracking.md is rare** - only create if the project genuinely has teams split across tracks with different Linear teams or Jira projects per track. Default is root-only.

### 6c. Create `.agentic/preferences.json`

Always create. No signal required - the session-start scaffolding check declared in the root `AGENTS.md` template needs a tool-agnostic place to persist its "never prompt again" preference. Only create if the file does not already exist.

Seed with an empty object:

```json
{}
```

This is a tool-agnostic, gitignored preferences file read by session agents (the `.agentic/` directory is already gitignored by the block appended in Step 9, so no separate gitignore entry is needed). Currently it holds `skipScaffoldingCheck` (set to `true` when the user answers `never` to the session-start scaffolding prompt). Future session-level preferences may be added to this file.

Because `.agentic/` is gitignored, `.agentic/preferences.json` is per-developer - each developer's "never prompt again" preference is local to their checkout and does not leak to collaborators.

**Write semantics for the `never` answer.** When the session agent writes `skipScaffoldingCheck`, it must read-modify-write: read the existing JSON (or `{}` if absent), set `skipScaffoldingCheck: true`, and write the merged object back. Do not clobber other keys.

### 6d. Seed `~/.agentic/presets.yml` (spawn preset library)

If `~/.agentic/presets.yml` does not already exist, copy `content/references/spawn-presets-example.yml` from the `dinostack` install to `~/.agentic/presets.yml`. **Never overwrite** an existing file - if `~/.agentic/presets.yml` is already present, leave it untouched (the user may have edited it).

Resolution order at spawn time (per `content/references/spawn-presets.md`): the conductor reads `.agentic/presets.yml` (project-local) first, merged shallowly over `~/.agentic/presets.yml` (user-global). Project keys win on collision.

This step is global (writes outside the project tree). It is idempotent - the file is created on the first `/ds-init-project` invocation on a machine, and subsequent invocations are no-ops. The example library defines `engineer:default`, `engineer:tight-bug`, `skeptic:standard`, `skeptic:plan-review`, `skeptic:security`, and `architect:default`.

Do NOT seed a project-local `.agentic/presets.yml` during init - leave that to the user to author when they want to override a preset for this specific project.

### 6e. Create `glossary.md` (Ubiquitous Language)

Always create at the project root. Only create if the file does not already exist.

This file holds the project's **Ubiquitous Language** - the domain terms the team and agents use to describe the system. Keeping a glossary lets humans and LLM agents work from a shared, intent-revealing vocabulary; it reduces synonym drift (where the same concept gains three names across code, docs, and prompts) and is part of the project's intent layer (see `content/rules/conventions.md`).

Seed with this content:

```markdown
# Glossary

The Ubiquitous Language for this project - the domain terms the team and any LLM agents working in this repo use to describe the system. Keep this list current as the domain evolves; agents prefer existing terms over inventing synonyms.

<!-- Format: each entry is a term followed by a one-to-two sentence definition. -->
<!-- Group related terms under H2 headings as the glossary grows. -->

- **TODO** - replace with the project's first domain term and definition.
```

The root `AGENTS.md` template (Step 3) already includes the glossary bullet under `## Conventions` so agents discover it on session start - no additional edit is needed here.

If the glossary is declined or not relevant for the project, the user can delete the file later; this scaffolding step does not prompt - presence of an empty glossary is harmless and signals "this project may grow one."

### 6f. Create `.agentic/config.json`

Always create. No signal required - the conductor reads this file to resolve project-level methodology toggles, and `content/rules/conventions.md` and `content/sections/04-risk-classification.md` both document it as "seeded with defaults by `/ds-init-project`". Only create if the file does not already exist - **never overwrite** an existing `.agentic/config.json` (it is operator-tunable; the user's existing values win, same "only if absent / never overwrite" discipline as `.agentic/qa.md`, `.agentic/deploy.md`, `.agentic/preferences.json`, and the Step 10a `docs/overview/*` templates).

Seed with these documented defaults exactly:

```json
{
  "scaffolding_version": 1,
  "debugger_on_failure": false,
  "qa_default_skip": null,
  "memory_shard_mode": false,
  "model_profile": "default",
  "auto_merge_on_ci_green": false,
  "capability_preflight_mode": "blocking",
  "perceptual_diff_enabled": false,
  "theme_aware": false,
  "storybook_enabled": false,
  "motion_aware": false,
  "storybook_version": 7,
  "commit_telemetry": true,
  "knowledge_commit_on_pr": true,
  "knowledge_commit_exclude": [],
  "deferred_wrap_daemon": false,
  "deferred_wrap_idle_minutes": 15,
  "deferred_wrap_heartbeat_seconds": 120,
  "deferred_wrap_timeout_minutes": 10,
  "deferred_wrap_inprogress_reclaim_minutes": 30,
  "deferred_wrap_pending_ttl_days": 7,
  "abdication_guard_enabled": true,
  "skill_candidate_detection": true,
  "skill_candidate_nudge": false,
  "ticket_driven": "offer",
  "rework_detection": true,
  "pending_merge_sweep": true,
  "tracker_state_diagnostic": true,
  "turn_shape_guard_enabled": true,
  "worktree_read_guard_exemptions": [],
  "worktree_write_guard_exemptions": []
}
```

**Substitute values into this seed before writing** (same single write - no second `config.json` write, no post-hoc edit; mirrors the Storybook `storybook_version`/`storybook_url` substitution below): `auto_merge_on_ci_green` <- INIT_AUTOMERGE (from dialogue), `model_profile` <- INIT_MODELPROFILE (from dialogue), `debugger_on_failure` <- INIT_DEBUGGER (from dialogue), `ticket_driven` <- derived from Step 1 tracker detection: `"offer"` when a tracker was confirmed in Step 1; `"off"` otherwise (not a dialogue answer - the user is not asked directly; it follows from whether a tracker was confirmed). When a dialogue variable is unset (operator kept the default), use the documented default already in the block above. The never-overwrite guard is unchanged: if `.agentic/config.json` already exists, the dialogue answers are discarded along with the rest of the seed (the operator's existing file wins).

- `debugger_on_failure` - boolean, default `false` (opt-in). When `true`, the Elevated-path quality gate in `/ds-implement-ticket` Phase 7 interposes a Debugger diagnosis step before each engineer fix pass. The default preserves existing behavior.
- `qa_default_skip` - reserved key, default `null` (unset). Documented for schema completeness; does not currently alter QA-gate behavior. Canonical definition lives in `content/references/planning-artifacts.md`.
- `model_profile` - enum (`default` | `budget`), default `"default"`. `budget` passes a model one tier below the tier the spawn would otherwise get (the role default or a requested tier); unrecognized values fall back to `default`.
- `auto_merge_on_ci_green` - boolean, default `false`. When `true`, `/ds-implement-ticket` Phase 12 squash-merges the PR once CI is green, the PR is marked ready, and no reviewer has requested changes. See `content/references/conventions-detail.md` §Auto-merge follow-through for the full event-keyed rule (not scoped to `/ds-implement-ticket` alone).
- `capability_preflight_mode` - enum (`advisory` | `blocking`), default `"blocking"`. See `content/rules/conventions.md` §Project Config for semantics.
- `perceptual_diff_enabled` - boolean, default `false`. See `content/rules/conventions.md` §Project Config for semantics.
- `theme_aware` - boolean, default `false`. Opt-in for per-theme QA tuples on `visual_conformance` and `accessibility` scenarios. See `content/rules/conventions.md` §Project Config for semantics.
- `storybook_enabled` - boolean, default `false`. Opt-in for `story_id` on `visual_conformance` and `accessibility` scenarios; requires Storybook 7+. Init-project detects the installed version and configures `storybook_url` when SB7+ is present. See `content/rules/conventions.md` §Project Config for semantics.
- `motion_aware` - boolean, default `false`. See `content/rules/conventions.md` §Project Config for semantics.
- `storybook_version` - enum (`6 | 7`), default `7`. Selects Storybook URL format for `story_id` scenarios. Set automatically by Storybook version detection below.
- `commit_telemetry` - boolean, default `true`. When `true`, `/ds-implement-ticket` Phase 8 commits `.agentic/session-log/<developer_id>.jsonl` as a SEPARATE commit on the PR branch, gated on confirmed (non-provisional) identity. Set to `false` to opt out.
- `knowledge_commit_on_pr` - boolean, default `true`. When `true`, `/ds-implement-ticket` Phase 11e commits changed `MEMORY.md`/`decisions.md`/`.agentic/learnings.md`/`AGENTS.md`/`.agentic/tracking.md` onto the ticket's PR branch. See `content/rules/conventions.md` §Project Config for semantics.
- `knowledge_commit_exclude` - list of strings, default `[]` (empty, no built-in entries). Each entry must EXACTLY match one of the five knowledge-commit candidate-set strings - `MEMORY.md`, `decisions.md`, `.agentic/learnings.md`, `AGENTS.md`, `.agentic/tracking.md` - to exclude that file from Phase 11e and `/ds-wrap` Part G commits; an entry that does not match any of the five is a silent no-op. Absent/malformed config is treated as an empty list (nothing excluded). Set by editing `.agentic/config.json` directly - not exposed via the settings CLI (same as its sibling `knowledge_commit_on_pr`).
- `deferred_wrap_daemon` - boolean, default `false` (opt-in). When `true`, an out-of-session daemon picks up deferred `/ds-wrap` jobs, tuned by the `deferred_wrap_*` related keys below. The default preserves the in-session synchronous `/ds-wrap` behavior. See `content/rules/conventions.md` §Project Config for semantics.
- `deferred_wrap_idle_minutes` / `deferred_wrap_heartbeat_seconds` / `deferred_wrap_timeout_minutes` / `deferred_wrap_inprogress_reclaim_minutes` / `deferred_wrap_pending_ttl_days` - integer tuning params (not toggles), defaults `15` / `120` / `10` / `30` / `7`. Consulted only when `deferred_wrap_daemon` is `true`. See `content/rules/conventions.md` §Project Config for semantics.
- `abdication_guard_enabled` - boolean; requires an explicit `true` to run (absent/malformed config = guard does not fire; this template sets it). When active, a Stop hook (`hooks/enforce-no-abdication.py`) detects four shapes - a permission-seeking interrogative, a surface-and-proceed default announced and then not acted on, a prose co-equal ballot in an `## Operator decisions` block, or an item there without a `[stop: <label> - <reason>]` tag - in the final assistant message and blocks the stop, injecting a directive. Set to `false` to opt out once enabled. Disable per-session via `AE_ABDICATION_GUARD_DISABLE=1`. See `content/rules/conventions.md` §Project Config for semantics.
- `skill_candidate_detection` - boolean, default `true`. Master toggle for the skill-candidate detector. When `true`, the Stop hook detects recurring friction patterns and surfaces skill candidates at session start (Layer 1). When `false`, no detection happens. See `content/rules/conventions.md` §Project Config for semantics.
- `skill_candidate_nudge` - boolean, default `false` (opt-in). Layer-2 in-session nudge via `PostToolUse(Task)`. Fires only when both this toggle and `skill_candidate_detection` are `true`. See `content/rules/conventions.md` §Project Config for semantics.
- `ticket_driven` - enum (`off` | `offer` | `require`), seeded as `"offer"` when a tracker is confirmed in Step 1; `"off"` otherwise. Controls whether the conductor creates a tracker ticket before spawning any subagent (exemptions apply) on net-new work. Absent-key resolution: effective `offer` when `TRACKER != none`, effective `off` when `TRACKER == none`; explicit value always wins. See `content/sections/02-delegation.md` §Ticket-offer gate for the full gate semantics.
- `rework_detection` - boolean, default `true`. Absent key resolves to `true`. See `content/rules/conventions.md` §Project Config for semantics.
- `pending_merge_sweep` - boolean, default `true`; set `false` to disable. Controls the session-start pending-merge sweep that pushes the dev-complete transition to the tracker once a ticket's PR merges (the target defaults to the resolved Done value when no dev-complete state is declared). Full semantics: `content/references/risk-config-and-tiers.md` §Project config.
- `tracker_state_diagnostic` - boolean, default `true`. Controls whether the tracker writeback subagent emits a live diagnostic naming currently-available states when a configured `TRACKER_STATE_*` name cannot be used; set `false` to disable. See `content/references/tracker-writeback.md` `## Tracker Writeback Helper` for full semantics.
- `turn_shape_guard_enabled` - boolean, default `true` (absent key resolves to on); set `false` to opt out, or disable per-session via `AE_TURN_SHAPE_GUARD_DISABLE=1`. Governs the Stop hook (`hooks/enforce-turn-shape.py`) checking the conductor's final turn shape - `_execution_prose_flag` and `_status_only_flag` are both BLOCKING (the latter restored by DS-ANSWERFIRST), `_decision_item_sprawl_flag` is advisory-only, and `_stopped_lane_wait_flag` (a `Waiting:` line naming a ds-lane lane recorded as `blocked` or `done`) is BLOCKING. One toggle and one kill switch govern all four; there is no per-check toggle. Full semantics: `content/references/risk-config-and-tiers.md` §Project config.
- `cache_keepalive` - boolean, default `false` (opt-in); deliberately not seeded and not one of the twenty-five (absent key resolves to off; only a literal `true` enables it, and `~/.claude/agentic-engineering.json` is the machine-wide fallback); `AE_CACHE_KEEPALIVE_DISABLE=1` disables it per-session even when enabled. Governs the UserPromptSubmit prompt-cache keepalive (`hooks/cache-keepalive.py`, Claude Code only) for idle conductor sessions: a session-only 20-minute cron that keeps the 1h prompt cache warm, then, after 2h idle with no subagent in flight, wraps the session (in the `auto` or `bypassPermissions` permission mode; in `default` and `acceptEdits` the wrap's Bash calls were measured to stop at a permission prompt, so in every mode outside those two the cron only deletes itself) and leaves it open for the operator to exit. Details: `docs/configuration-reference.md` (Cache keepalive).
- `worktree_read_guard_exemptions` - list of strings, default `[]`; each entry is a path prefix relative to the primary checkout root, exempted from the worktree-isolated Read guard (`hooks/enforce-worktree-read.py`). Full semantics: `content/references/risk-config-and-tiers.md` §Project config.
- `worktree_write_guard_exemptions` - list of strings, default `[]`; SEPARATE from `worktree_read_guard_exemptions` - each entry is a path prefix relative to the primary checkout root, exempted from the worktree-isolated Write/Edit/MultiEdit guard (`hooks/enforce-worktree-write.py`). Full semantics: `content/references/risk-config-and-tiers.md` §Project config.
- `memory_shard_mode` - boolean, default `false` (opt-in). Ships inert as of DS-221 Unit 1: the memory-shard compiler (`bin/ds-memory-shard`) exists, but nothing reads this toggle. Capture writers route through shards only in a two-tier project, detected from shard state (`bin/ds-memory-capture`). Full semantics: `content/references/memory-shard-convention.md`.


### 6g. Seed `~/.agentic/role-models.yml` (Pi/omp role-model routing)

Only when INIT_ROLEMODELS = seed AND `~/.agentic/role-models.yml` does not already exist: copy `content/references/role-models-example.yml` from the `dinostack` install to `~/.agentic/role-models.yml`. **Never overwrite** an existing file. This is a global write (outside the project tree, outside any git repo, so no gitignore applies to it), idempotent. Do NOT seed a project-local `.agentic/role-models.yml` - leave that to the user. If the user later creates that project-local file, it is ignored by default under the `.agentic/*` umbrella Step 9 (below) writes via `ds-migrate apply` against `content/project-scaffolding.yml`, which carries no `!.agentic/role-models.yml` negation; do NOT add one - it may hold private model handles. Emit info: "Seeded ~/.agentic/role-models.yml - edit it to map roles to the models you have in Pi. See content/references/role-models.md." When INIT_ROLEMODELS = skip, do nothing and emit nothing for this step.

**Storybook version detection** (run as part of Step 0b project discovery, after Web UI detection):

Read `package.json` (if present) and scan all dependency fields (`dependencies`, `devDependencies`, `peerDependencies`) for Storybook framework adapter packages in this exact precedence order: `@storybook/react`, `@storybook/vue`, `@storybook/vue3`, `@storybook/angular`, `@storybook/svelte`, `@storybook/web-components`, `@storybook/html`, `@storybook/core`. Take the FIRST one found; its semver value determines the Storybook version.

- **Framework adapter found, version `>= 7.0.0`**: write `"storybook_version": 7` and `"storybook_url": "http://localhost:6006"` into `.agentic/config.json` alongside the other keys, and emit info: "Storybook 7+ detected; set `storybook_enabled: true` in `.agentic/config.json` to enable story scenarios." Leave `storybook_enabled: false` in the seed (operator opts in explicitly).
- **Framework adapter found, version `< 7.0.0`**: write `"storybook_version": 6` and `"storybook_url": "http://localhost:6006"` into `.agentic/config.json`. Emit info: "Storybook 6 detected; storybook_url set. Enable storybook scenarios via storybook_enabled: true in .agentic/config.json." Leave `storybook_enabled: false` in the seed (operator opts in explicitly).
- **No framework adapter found, but other `@storybook/*` packages present** (e.g. only `@storybook/addon-*`): do NOT write `storybook_url`. Emit warning: "Storybook framework adapter not detected; storybook scenarios disabled." Leave `storybook_enabled: false`.
- **No `@storybook/*` packages at all**: silent - no warning, no `storybook_url` key added.

Mixed-version installs (framework adapter on SB7+ with legacy addon packages on SB6) are supported - the framework adapter version is authoritative.

This file is committed (NOT gitignored) - the `.agentic/` umbrella ignore carves it out via `!.agentic/config.json` in `.gitignore` (added in Step 9) so the project's methodology toggles are portable and travel with the repo, the same way `qa.md` and `deploy.md` do. It is optional and graceful: if absent, every toggle takes its default and nothing breaks - seeding it here just gives the conductor a stable file to read and the operator a discoverable place to tune.

### 7. Create `.claude/settings.local.json`

Only create this file if it does not already exist (enforced in Step 2 - skip if it exists).

```json
{
  "autoMemoryDirectory": "<cwd>/.agentic/memory",
  "env": {}
}
```

The path is the project-local `.agentic/memory/` directory (absolute path preferred for portability). Claude Code honors this setting to pin the session's auto-memory directory to a known path regardless of which subdirectory you launch from. **Schema caveat:** `autoMemoryDirectory` is ignored if set in the checked-in `.claude/settings.json` for security - it MUST live in `.claude/settings.local.json` (user-local, gitignored). Only Claude Code consumes this field; Codex/Cursor/Gemini adapters ignore it.

**If the user declined auto-memory in Step 1** (`no auto-memory` / `skip auto-memory pin`): omit the `autoMemoryDirectory` field entirely — write just `{"env": {}}`.

**Merge rule for update mode** (Step 2a): if `.claude/settings.local.json` already exists, merge `autoMemoryDirectory` into it only if the key is not already set. Never overwrite an existing `autoMemoryDirectory` value — the user's existing preference wins. Preserve all other keys in the file (`env`, `LINEAR_API_KEY`, etc.).

Add any project-specific env vars here (e.g. database connection strings, API keys).

### 8. Seed `MEMORY.md`

The canonical MEMORY.md lives at `<cwd>/MEMORY.md` (repo root) and is delivered to the main session only, by a SessionStart hook (never `@`-imported). This is the conductor-managed, human-reviewed durable-facts store. It is distinct from `.agentic/memory.md`, which is `/ds-wrap`-internal rolling scratch (gitignored, not auto-injected).

If `<cwd>/MEMORY.md` does not already exist, create it:

```
# Memory

<!-- Stable facts about this project: architecture, key paths, decisions and their rationale. -->
<!-- Use /ds-memory-update to add entries. Update in place - do not accumulate stale entries. -->
<!-- Entry format: - **YYYY-MM-DD:** [what and why, one sentence] -->
```

If the file already exists (e.g. because a prior run or Step 2a's CLAUDE.md migration already wrote it), skip this step and proceed to Step 9.

### 9. Create `.gitignore`

If `.gitignore` does not exist, create it. Include at minimum:
```
# Claude Code - local settings contain secrets
.claude/settings.local.json

# Dependencies
node_modules/

# Environment files
.env
.env.local
.env*.local

# OS
.DS_Store
```

Add any framework-specific entries if the stack is already known (e.g. `.next/` for Next.js, `dist/` for Vite, `out/` for general builds).

If `.gitignore` already exists, apply the safety check from Step 2 (append `.claude/settings.local.json` if missing) and leave the rest untouched.

**`.agentic/` gitignore rules: single-sourced from the canonical scaffolding manifest, not hand-copied.** Resolve `ds-migrate` the same way `ds-status` is resolved elsewhere in this file (from PATH first, then the adapter `bin/` install dir) and run:

```
ds-migrate apply --project-root <project-root>
```

This is the SAME command the migrate-adoption path (`bin/ds-migrate`, driven by `content/project-scaffolding.yml`) runs against an existing project, and the same command Activation preflight Step 6 runs automatically at session start. `/ds-init-project` deliberately reuses it here instead of maintaining a second, hand-copied `.gitignore` block, so the two adoption routes read from one manifest and cannot diverge by construction. See `content/project-scaffolding.yml` for the manifest's version history and per-pattern rationale, and `bin/tests/test_agentic_migrate.py` for the outcome-parity regression gate.

**Verify the post-condition, not just the exit code.** `ds-migrate apply` exits 0 both when it successfully applies the manifest AND when it silently no-ops on an unresolvable manifest (deliberate silent-fail discipline - see the module docstring in `bin/ds-migrate` and `bin/tests/test_agentic_migrate.py`'s `TestManifestNotFound` - so a caller cannot distinguish those two cases from the exit code alone). "At least one negation present" is NOT a sufficient postcondition: a repo already carrying a partial negation set from an earlier adoption (e.g. only `!.agentic/config.json` from a v5-era adoption) satisfies "at least one" even when `apply` no-ops, silently leaving every negation the manifest added since then (`!.agentic/phase0-classifiers.yml`, `!.agentic/deferred-work.jsonl`, `!.agentic/presets.yml`, etc.) missing and the fallback never fires. After running the command above, run `ds-migrate check --project-root <project-root>` and inspect its `"status"` field.

**If `"status"` is `"self_repo_exempt"`, STOP here - this is a terminal, self-contained outcome.** It means `<project-root>` IS the dinostack methodology source repo itself, not a real consumer project (see `content/references/activation-detail.md` Step 6d; `/ds-init-project` should not ordinarily be run against that repo at all). The `self_repo_exempt` JSON carries only `{"status": ..., "reason": ...}` - it has no `gitignore_verification` field, and none is expected. Do not evaluate the `gitignore_verification` clause below against it, and do not fall through to the fallback path: `apply` against a self-repo `project_root` is itself a no-op by design (see Step 9's `ds-migrate apply` description above), so there is nothing to verify and nothing to repair.

For every other case, confirm it reports `"status": "ok"` AND its `gitignore_verification` field (present in the `ok` JSON as of round 11) reads `"behavioral"` - as of round 10 a `"behavioral"` verification asks `git check-ignore` directly whether every manifest-negated path is actually reachable, not just whether the `.gitignore` text is shaped like a recognized pattern, so a `"behavioral"` `ok` is authoritative regardless of which .gitignore spelling produced the current state - for every EXACT-path negation (`!.agentic/config.json`, `!.agentic/qa.md`, etc. - 11 of the manifest's current 15 negation patterns). It has one measured, accepted limit: for the four DIRECTORY-form negations (`!.agentic/session-log/` + its `!.agentic/session-log/**` twin, and `!.agentic/memory-shards/` + its `!.agentic/memory-shards/**` twin), the probe set must synthesize candidate paths when no real file exists yet under that directory, and a defeater keyed to a filename none of the synthesized candidates happens to match can still read `"ok"` (e.g. `.agentic/session-log/nested/` or `.agentic/session-log/dev.*` with no matching file present). Once a real file exists at any name under the directory, that file is itself probed and the check is authoritative for it. `session-log/` is narrow and self-healing - it is populated automatically by `/ds-implement-ticket` Phase 8 on confirmed identity, so the next `check` run, once the file exists, catches it. `memory-shards/` does NOT share that automatic-population story: capture writes shards only in a project that already has indexed shards (two-tier mode), so in a fresh project its residual window can stay open indefinitely until a human runs `ds-memory-shard split` or the project's own compiler by hand - stated plainly rather than silently inherited into "self-healing." Either way, a `"behavioral"` `ok` reported before any file has been written under a directory-form negation does not yet prove that negation's eventual spelling is safe (see `_compute_negations_defeated` in `bin/ds-migrate`). An `ok` with `gitignore_verification: "unavailable"` (no git on PATH, or `project_root` is not a git working tree) is NOT behaviorally verified - it fell back to the pre-round-10 syntactic ordering/bare-form signals and must not be read as authoritative; treat it the same as `check` being unavailable below. If `check` is unavailable for some reason, fall back to reading the resulting `.gitignore` and `content/project-scaffolding.yml`'s current `gitignore:` list (from this same `dinostack` install) by eye, and confirm the file contains the umbrella line `.agentic/*` (or an equivalent umbrella pattern) AND a `!.agentic/<file>` negation line for EVERY `!.agentic/<file>` pattern in the manifest's current `gitignore:` list - not just one. If `check` reports drift, or the umbrella is missing, or even a single manifest negation is missing - regardless of `apply`'s own exit code - treat this exactly like "`ds-migrate` cannot be resolved" below and take the fallback path.

`ds-migrate apply` is:
- **Default-deny.** It writes a single `.agentic/*` umbrella ignore, then an explicit `!.agentic/<file>` negation for each tracked knowledge file - currently `config.json`, `qa.md`, `deploy.md`, `tracking.md`, `qa-regressions.md`, `learnings.md`, `team.yml`, `skill-candidates.md`, `session-log/` (with a second, redundant `session-log/**` negation kept for explicitness - measured: a plain directory negation already recurses into nested files on its own, so the `**` line does not change behavior, but it documents nested-file coverage explicitly rather than relying on an implicit git recursion rule a future reader might not know to assume), `phase0-classifiers.yml`, `deferred-work.jsonl`, and `presets.yml`. Anything under `.agentic/` NOT in that list - including any future runtime artifact nobody has enumerated yet - is ignored by default. This is the safe direction: a newly-added machine-local runtime file needs no `.gitignore` change at all to stay unignored-by-mistake, and the only way to leak one into source control is an explicit negation someone had to add on purpose.
- **Idempotent and additive.** Safe to run even if `.gitignore` already has some of these lines; it never removes or reorders an existing pattern, except to repair an out-of-order umbrella (an umbrella pattern that landed below an existing negation, which would silently defeat that negation - see `_repair_gitignore_order` in `bin/ds-migrate`) or a pre-existing bare `.agentic/` directory-ignore line (e.g. a repo adopting dinostack into an existing codebase that already hand-wrote `.agentic/` or `.agentic` before adoption - such a line defeats every negation regardless of ordering, because git will not descend into an excluded directory at all; `apply` rewrites it to the `*`-suffixed equivalent - see `_repair_bare_agentic_lines` in `bin/ds-migrate`). This umbrella repair also relocates a single user-authored comment line immediately preceding a misordered umbrella pattern, moving it together with the pattern as one unit so the comment stays directly above what it describes - the only case in which `apply` moves a line that is not itself a gitignore pattern.
- Also seeds `.agentic/config.json`, `.agentic/learnings.md`, and `.agentic/skill-candidates.md` if they do not already exist (from the manifest's `files:` list) - harmless if earlier steps in this command already created them, since `ds-migrate apply` never overwrites an existing file.

If `ds-migrate` cannot be resolved (e.g. dinostack is not yet installed on this machine) or the post-condition check above fails, fall back to writing the manifest's `gitignore:` pattern list from `content/project-scaffolding.yml` - resolved from this same `dinostack` install (the skill or adapter directory this command file itself was read from; if this command is running at all, that install exists, even when the separate `ds-migrate` executable is unresolvable) - directly into `.gitignore`, in the same order the manifest lists them, with the `.agentic/*` umbrella line first and every `!.agentic/<file>` negation after it.

**Deliberately excluded from the negation set** (i.e. ignored by default under the umbrella, and this is a reviewed decision, not an oversight): `.agentic/tier-map.yml` and `.agentic/role-models.yml` (both map roles to concrete model names/handles that may be private to the operator - see `content/references/role-models.md`); `.agentic/findings.md` (curated Skeptic-finding patterns, documented machine-local in `content/references/conventions-detail.md`); `.agentic/learnings-agent.session` (per-session background-capture tracking state, see `content/references/conductor-operating-rules.md`); `.agentic/codex-skill-root-ownership.json` (a DinoStack-repo-internal build-tool safety registry - not project scaffolding at all, see `scripts/codex-skills.py`); and any `.tmp`/`.bak`/`.lock` sibling of an otherwise-ignored runtime file (e.g. `.agentic/loop-state-<key>.json.tmp`, `.agentic/tasks.jsonl.<ts>.bak`, `.agentic/deferred-work.jsonl.lock`) - a backup or lock file of ephemeral state is itself ephemeral, and the umbrella covers it with no enumeration needed. `.agentic/presets.yml`, by contrast, IS tracked (has a negation): unlike `tier-map.yml`/`role-models.yml`, its schema (`agent`, `tier`, `brief_prefix` - see `content/references/spawn-presets.md`) carries no model handles or other private data, and a project-local `presets.yml` is exactly the kind of shared, team-visible project override this manifest already tracks `config.json` for. This does not change Step 6d above, which still seeds only `~/.agentic/presets.yml` (user-global) and never a project-local one.

`.agentic/.activated` (per-project first-notice sentinel, TTY-gated create-only write, delete to re-arm - documented in `content/commands/ds-status.md` and `content/references/activation-detail.md`) is ignored by default under the umbrella above (no negation for it in the manifest). It is per-clone runtime state, not durable project knowledge: if it were committed, a fresh clone would already have the sentinel present and every teammate's first session would silently skip the first-activation notice the sentinel exists to show them. That is the opposite of the sentinel's purpose, so it is ignored, matching how the ds-migrate adoption path already treats it.

### 10. Create `docs/` structure

Create the following empty directories with a `.gitkeep` (only for directories that do not already exist):
```
docs/
  technical/
  planning/
  research/
```

The `docs/overview/` directory is seeded in Step 10a below with template files rather than a bare `.gitkeep`.

### Step 10a - Seed docs/overview/ onboarding templates

Create `docs/overview/vision.md` and `docs/overview/requirements.md` only if they do not already exist (never overwrite - these are operator-owned).

`docs/overview/vision.md` template:
```markdown
# Vision

<!-- What is this product and why does it exist? Who does it serve? What outcome does it deliver? -->
<!-- Keep this to one screen. Write in narrative form. -->

## Purpose

TODO: describe the product's core purpose in 1-3 sentences.

## Target Users

TODO: who uses this and what problem does it solve for them?

## Success Looks Like

TODO: what does a successful outcome look like for users?
```

`docs/overview/requirements.md` template:
```markdown
# Requirements

<!-- Scoped functional and non-functional requirements. -->
<!-- Use bullet statements. Mark optional items with "(nice to have)". -->

## Functional Requirements

- TODO: list what the system must do

## Non-Functional Requirements

- TODO: performance, reliability, security, compliance constraints

## Out of Scope

- TODO: explicit exclusions to prevent scope creep
```

These files are operator-owned and committed. Architect and Investigator read them when present, and Engineer reads them before implementing (silent no-op when absent).

To draft this intent layer instead of writing it by hand, spawn the `product-discovery` agent. It facilitates discovery - frames the problem, names the users (including the counterparty), runs an attributed market scan, and synthesizes a proposed `vision.md` and `requirements.md`. It stages those drafts to `docs/overview/_proposed/` and never writes the canonical `docs/overview/` files; you review, edit, and promote them when they match your intent.

### 11. Set up tracker

Only run if the user confirmed a specific tracker (Linear, Jira, or Fibery) in Step 1. If tracker was "none", "neither", declined (`no tracker` / the default option, an empty reply, `n`/`no`/`2` on a single-tracker prompt, `n`/`no`/`3` on the both-detected Linear and Jira prompt, or the None entry of the Fibery numbered list), or not confirmed, skip this step entirely - do not prompt for API keys, workspace slug, team key, project key, base URL, or any other tracker field.

Prompt: *Write tracker config to `AGENTS.md` (shared, committed) or `.agentic/tracker.yml` (local, gitignored)? `[A/l]`* - default `A` = exactly today's behavior (write the `## Linear` / `## Tracker` section to `AGENTS.md` as below). On `l`, invoke `ds-tracker init --tracker {jira,linear} --prefix ... [--base-url ... | --workspace ...] [--qa-assignee ...]` with the same values gathered below, and skip the `## Linear` / `## Tracker` `AGENTS.md` write entirely - the two are mutually exclusive per invocation. For Fibery, the `l` path invokes `ds-tracker init --tracker fibery --workspace W --databases D [--view V] [--create-fields F]` with the values gathered in Step 11c (the full `--tracker fibery` spelling is required; help: `ds-tracker init --tracker fibery -h`).

**Automated tracker writeback kill switch.** The `.agentic/tracker.yml` overlay's `transitions:` key (`auto` | `manual`, default `auto`) is a separate, always-available control that does NOT require answering `l` above - it can be set on any project regardless of which of the two AGENTS.md/overlay tracker-config paths was chosen. Do not prompt for it during this step. Mention it once in the closing summary: *"To stop /ds-implement-ticket and related commands from automatically transitioning this tracker's tickets, run `ds-tracker set transitions manual` at any time. Run `ds-tracker set transitions auto` to re-enable."* See `content/references/tracker-writeback.md` `## Tracker Writeback Helper` for the full kill-switch semantics.

**11a. Linear setup** (run if tracker = Linear)

Check if `linearctl` is installed: `which lc`. If not installed:

```bash
npm install -g linearctl
```

If the user provided a Linear API key in Step 1, authenticate:

```bash
lc init --api-key [LINEAR_API_KEY]
```

Store the key in `.claude/settings.local.json` under `"env"`:

```json
{
  "env": {
    "LINEAR_API_KEY": "[key from Step 1]"
  }
}
```

If `.claude/settings.local.json` already exists, merge `LINEAR_API_KEY` into the existing `"env"` object — do not overwrite other keys.

If `lc` was already installed, run `lc doctor` to verify the connection. If it fails and the user provided a key, re-init with `lc init --api-key`.

**Add `## Linear` section to `AGENTS.md`** (canonical shape):

```markdown
## Linear
- Team: [team key, e.g. FRM]
- Workspace: [workspace slug, e.g. acme]
- QA assignee ID: [Linear user UUID — optional, omit line if not provided]
- Branch prefix: Include issue ID (e.g., `feature/[TEAM]-12-description`)
- Projects: [comma-separated project names, or omit this line if none provided]
# Optional workflow-state name overrides (defaults shown; uncomment to override):
# State In Progress: In Progress
# State In Review: In Review
# State QA: Testing
# State Dev Complete: Done
# State Blocked: Blocked
# State Done: Done
# Optional pipeline-order override (default shown; uncomment to override):
# Pipeline order: IN_PROGRESS, IN_REVIEW, QA
```

Place after `## Tools`. Prompt for: team key (required), workspace slug (required), QA assignee UUID (optional - "reply `skip` to leave it unset"; `skip` or an empty reply leaves it unset). If the user did not provide project names, omit the `Projects:` line.

Run `lc doctor` to confirm the connection. If it fails, add a reminder to the summary with the manual steps.

**11b. Jira setup** (run if tracker = Jira)

Jira credentials go in `~/.claude.json` under `mcpServers.mcp-atlassian.env` — NOT in `.claude/settings.local.json`. Print the following instructions for the user to complete manually:

```
Jira credentials must be added to ~/.claude.json manually.

Find or create the mcp-atlassian entry under mcpServers and add to its env block:

  For Jira Cloud:
    "JIRA_URL": "https://yourcompany.atlassian.net"
    "JIRA_USERNAME": "your@email.com"
    "JIRA_API_TOKEN": "your-api-token"

  For Jira Server/Data Center:
    "JIRA_URL": "https://jira.yourcompany.com"
    "JIRA_PERSONAL_TOKEN": "your-personal-access-token"

Get a Cloud API token at: https://id.atlassian.com/manage-profile/security/api-tokens
Find your Atlassian account ID at: https://[your-instance].atlassian.net/rest/api/3/myself
```

**Add `## Tracker` section to `AGENTS.md`** (canonical shape):

```markdown
## Tracker
TRACKER: jira
TICKET_PREFIX: [project key, e.g. PROJ]
JIRA_BASE_URL: [e.g. https://acme.atlassian.net]
JIRA_QA_ASSIGNEE_ACCOUNT_ID: [Atlassian account ID — optional, omit line if not provided]
JIRA_QA_TRANSITION: [transition name — optional, omit line if not provided]
# Optional workflow-state name overrides (defaults shown; uncomment to override):
# JIRA_STATE_IN_PROGRESS: In Progress
# JIRA_STATE_IN_REVIEW: In Review
# JIRA_STATE_QA: QA
# JIRA_STATE_DEV_COMPLETE: Done
# JIRA_STATE_BLOCKED: Blocked
# JIRA_STATE_DONE: Done
# Optional pipeline-order override (default shown; uncomment to override):
# JIRA_PIPELINE_ORDER: IN_PROGRESS, IN_REVIEW, QA
```

Place after `## Tools`. Prompt for: TICKET_PREFIX (required), JIRA_BASE_URL (required), JIRA_QA_ASSIGNEE_ACCOUNT_ID (optional), JIRA_QA_TRANSITION (optional). **Do not use a default value for `JIRA_QA_TRANSITION`** — if the user does not provide one, omit the line entirely. `/ds-implement-ticket` Phase 11 will skip the transition step when absent rather than guessing a transition name.

**11c. Fibery setup** (run if tracker = Fibery)

Fibery is reached only through the claude.ai Fibery connector (tools named `mcp__claude_ai_Fibery__*`). There is no CLI to install and no credential to store: write no Fibery key to `.claude/settings.local.json` or `~/.claude.json`.

**Add `## Tracker` section to `AGENTS.md`** (canonical shape; it replaces any `## Linear` section, per Step 2a item 2):

```markdown
## Tracker
TRACKER: fibery
FIBERY_WORKSPACE: [workspace subdomain slug, e.g. acme for https://acme.fibery.io]
FIBERY_DATABASES: [comma-separated [Prefix=]Space/Database, e.g. Engineering/Task, Engineering/Bug]
FIBERY_VIEW: [view name - optional, omit line if not provided]
FIBERY_CREATE_FIELDS: [comma-separated Field=<entity-uuid> - optional, omit line if not provided]
# Optional workflow-state name overrides (uncomment to override):
# FIBERY_STATE_IN_PROGRESS: In Progress
# FIBERY_STATE_IN_REVIEW: Code Review
# FIBERY_STATE_QA: Ready for QA
# FIBERY_STATE_DEV_COMPLETE: Done
# FIBERY_STATE_BLOCKED: Blocked
# FIBERY_STATE_DONE: Done
# Optional pipeline-order override (default shown; uncomment to override):
# FIBERY_PIPELINE_ORDER: IN_PROGRESS, IN_REVIEW, QA
```

Place after `## Tools`. Prompt for: FIBERY_WORKSPACE (required), FIBERY_DATABASES (required), FIBERY_VIEW (optional), FIBERY_CREATE_FIELDS (optional). Write only values the operator confirmed: you may look up candidate databases, views, or entity ids through the Fibery connector to offer them, but never write a workspace, database, view, or entity id the operator did not confirm, and omit each optional line the operator did not provide. Do not write `TICKET_PREFIX`; Fibery does not read it. The state names in the commented overrides are examples, not the defaults; see `content/references/tracker-fibery.md` §Config for the keys and their defaults, and §Create for the fields a database requires on create.

**11d. None**

No tracker setup needed. Skip this step.

### 12. Summary

After all files are processed, print a short summary with three sections:

**Created:** list every file that was newly written.
**Updated:** note whether `AGENTS.md` was created fresh (new file, greenfield path) or had the managed `## Activation` block appended/refreshed (existing file - all prior content left untouched).
**Skipped (already existed):** list every file that was left untouched and why (auto-skipped `.claude/settings.local.json`, or existing track `AGENTS.md`, or other existing files left untouched).

**Config readout.** Print the resolved configuration in two blocks, then the pointers.

Block 1 - activation state (reuse the binary; do NOT re-derive resolution):
  Resolve `ds-status` from PATH first, then the adapter `bin/` install dir; if
  neither resolves, skip Block 1 SILENTLY (do not error). When resolvable, run it and
  echo its full output verbatim.

Block 2 - project config toggles (read directly from the just-written file; separate
data ds-status does not own). Read `.agentic/config.json` and print:

```
Project config (.agentic/config.json)
  auto_merge_on_ci_green: <value>   (auto-merge PRs once CI is green)
  model_profile: <value>            (default = right model per task; budget = cheaper tier)
  debugger_on_failure: <value>      (run a Debugger diagnosis before each fix on a gate failure)
  commit_telemetry: <value>         (commit session-log to PR branch at Phase 8; default true)
  deferred_wrap_daemon: <value>     (out-of-session daemon picks up deferred /ds-wrap jobs; default false)
  (other keys at defaults - see the file or /ds-status to adjust)
```

  If `.agentic/config.json` is absent, print "Project config: using built-in defaults (no .agentic/config.json)."

Pointers:
```
----
Your project is set up. To understand or change any of this later:
  /ds-status   - see the resolved activation config, what it means, and how to adjust it
  /ds-help     - the full list of commands
Project toggles live in .agentic/config.json; re-run /ds-init-project or edit that file to change them.
----
```

Then remind the user to (**omit any reminder for a feature the user declined in Step 1**, per "Negative answers are sticky"):
1. Update the `## Tools` section in root `AGENTS.md` as new CLI tools are added to the project over time
2. Fill in the `## Conventions` section in root `AGENTS.md` as the project takes shape
3. Grow each `[track]/AGENTS.md` alongside the code - add commands, schema, flows, and gotchas as they emerge (omit this reminder if no tracks were created)
4. Stable project facts (architecture decisions, key paths, rationale) go in `MEMORY.md` via `/ds-memory-update` — not in `AGENTS.md`. On re-run, `/ds-init-project` will auto-detect new tools, migrate legacy `## Linear` sections, backfill missing config, and (for custom non-AE files) refresh the managed `## Activation` block - all without destroying or rewriting any existing content.
5. Add any project-specific env vars to `.claude/settings.local.json` under `"env"` (e.g. database connection strings, API keys) - omit this reminder if `.claude/settings.local.json` was skipped
6. Confirm `gh` is installed and update the `## Tools` section in root `AGENTS.md` to add `- GitHub operations: use \`gh\` CLI - do not use GitHub MCP` - show only if `gh` was not detected and not confirmed in Step 1 AND `gh` was not declined in Step 1 (`no gh` / `skip gh`)
7. Update `.agentic/qa.md` with your staging URL once a staging environment is available - show only if `.agentic/qa.md` was created (and therefore web UI was not declined)
8. *(If `.agentic/deploy.md` was created — i.e. release signals detected and release was not declined)* Fill in the deploy command and rollback procedure in `.agentic/deploy.md`. The `release-orchestrator` agent uses this file the way `qa-engineer` uses `qa.md`. Update the `command` field once the exact deploy command is confirmed.
9. `/ds-init-project` no longer auto-creates `.agentic/findings.md`. Pattern-promotion logic was removed; only the regression-test obligation for fixed Skeptic findings remains, and that is enforced inline by the Worker and Skeptic - no project-local file is needed. Existing `findings.md` files (legacy or migrated) are left untouched; they remain in source control if checked in, but no agent reads or writes them anymore.
10. *(If Jira was configured — i.e. user confirmed Jira in Step 1, not declined)* Add your Jira credentials to `~/.claude.json` under `mcpServers.mcp-atlassian.env` — see the instructions printed in Step 11b.
11. *(If Linear was configured without a QA assignee UUID — i.e. user confirmed Linear in Step 1, not declined)* You skipped the QA assignee UUID — `/ds-implement-ticket` will skip the QA assignee update and only transition state + post comment. Add it later by re-running `/ds-init-project`.
12. *(If auto-memory was not declined in Step 1)* Auto-memory is now pinned to `[selected-path]` via `.claude/settings.local.json`. All future Claude Code sessions in this project — regardless of which subdirectory you launch from — will write context and memory to that single directory. No action needed; just aware.
13. Fill in `docs/overview/vision.md` and `docs/overview/requirements.md` - Architect treats these as authoritative product intent when present; Investigator reads them for framing context; Engineer reads them before implementing.
14. *(If global mode from Step 0a was `opt-out`)* This project will use dinostack by default. To disable the methodology here without affecting other projects, uncomment the `agentic-engineering: opt-out` marker in the `## Activation` section of `AGENTS.md` (the scaffolding already wrote it there as a comment). *(If global mode was `opt-in` and the user activated)* This project has an active `agentic-engineering: opt-in` line in the `## Activation` section of `AGENTS.md`; remove that line to deactivate here later. To change the risk profile for this project, uncomment and set the `agentic-engineering-profile:` line in the same `## Activation` section (`relaxed`, `default`, or `strict`), then run `/ds-status` to confirm. Project workflow toggles (auto-merge, model profile, debugger-on-failure, and the rest) live in `.agentic/config.json` - edit that file or re-run `/ds-init-project` to change them. Run `/ds-help` for the full command list.
15. *(If a JS project was detected in Step 0's Web UI pass AND the resolved package manager is not `pnpm`)* Advisory only, no action required: if you adopt a worktree-per-feature workflow, `npm`/`yarn` duplicate the full `node_modules` tree per worktree, while `pnpm` shares one content-addressable store via hard links across worktrees. See `content/references/worktree-lifecycle.md` § Advisory: sharing node_modules across worktrees (pnpm).
16. *(If Fibery was configured - i.e. user confirmed Fibery in Step 1, not declined)* Fibery is reached only through the claude.ai Fibery connector. If its `mcp__claude_ai_Fibery__*` tools are not available in a session, run `/mcp` and sign in to the Fibery connector.
