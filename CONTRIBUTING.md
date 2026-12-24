# Contributing

## Getting started

1. Fork and clone the repo to `~/DinoStack/`:
   ```bash
   git clone git@github.com:Space-Dinosaurs/DinoStack.git ~/DinoStack
   ```
2. Install the full local toolchain (see [Local toolchain](#local-toolchain) below). PyYAML alone is not enough. Several adapter build scripts (`.codex/build.sh`, `.copilot/build.sh`, `.openclaw/build.sh`, `.opencode/build.sh`, `.cursor/build.sh`) parse frontmatter with it; without it, `hooks/pre-commit` fails loudly (an `import yaml` `ModuleNotFoundError`) the moment you stage a `content/` change - that failure is intentional and correct, not a bug to work around.
3. Install the adapter for your tool:
   - Claude Code: `.claude/install.sh` (runs the initial build and wires up the pre-commit hook)
   - Cursor: `.cursor/install.sh` (runs the initial build for the Cursor adapter)
4. Test changes locally by re-running the relevant `install.sh` and verifying behavior in a session

## Local toolchain

One command runs the locally-runnable part of CI's gate set, in CI's order:

```bash
bash scripts/check-local.sh   # exit 0 = every covered gate passed, 1 = a gate failed, 2 = toolchain preflight failed
bash scripts/check-local.sh --fast   # same gates and exit codes, but only the tests your change touches
```

**At the end of a unit of work, run `--fast`; CI runs the full set.** `--fast` still runs every gate (builds, drift diffs, floors, budget and standalone gates), but narrows the test suites to the files that reference your change. Changed paths are the commits since the merge base with `origin/main` (or `main`), uncommitted edits, and untracked files. A test file is selected when it is itself changed, or its text contains a changed path's repo-relative path, its file name, or, for `.py` and `.js`, its stem. A changed Markdown file is the exception: it selects a test only through a repo-relative path that has a directory component, so a root-level `.md` file or a bare `.md` file name selects nothing. A changed `conftest.py` selects the whole pytest suite. The run ends by listing the selected tests and the suites it skipped. With no resolvable base ref it runs every suite and says so. It leaves prose-pin tests on Markdown files to CI, and misses tests that find their target by directory glob, build its path at runtime, or import it under another name; CI catches those. Run the full command when you want the whole local set.

**It does not run everything, and it tells you so.** Three gates are excluded on cost, not because they are optional, and every run ends with a `NOT RUN LOCALLY (run in CI)` block naming them with their exact commands: the full Codex skill suite (`codex-skill-sync`, part of the catch-up chore below), the slide build and its overflow checks (`slides-sync`, described under [Editing content](#editing-content) below), and the gitleaks full-history scan. A green run means the covered set passed. It does not mean CI will be green. Run the excluded ones by hand when your change touches what they cover.

Everything else CI runs on a methodology PR is covered, including the gates that are easy to forget: the `.claude` adapter and agent-fragment drift diffs and the pathspec-existence step that keeps them honest, the `no-planning-docs` guard, the collected-count floors, the three Claude-side budget gates (all seven under `DS_ALL_HARNESSES=1`), the `wrap-lock-tests` pair that lives outside the main hooks-JS loop, and `check-npm-audit.sh`.

`check-npm-audit.sh` is the one covered gate that needs the network: it asks the npm advisory endpoint whether either lockfile carries an advisory with a non-breaking fix available. Offline, it prints a `SKIPPED` block and does not fail the run, so you are never blocked by a gate that structurally cannot run - **which also means a green local run is not proof the audit happened; read that gate's own output to see which of the two you got.** The preflight can require `npm`, and does, but it cannot require a reachable registry. The same condition is a hard failure under `CI`, so the gate can never pass in CI without actually auditing. It deliberately does NOT fail on advisories whose only fix is a breaking change: an advisory with no patched version published can still report such a fix, so failing on it would keep the gate permanently red, and a gate that is permanently red is a gate everybody learns to ignore. Run `npm audit --prefix scripts` yourself if you want the full picture including those.

Each run exports a fresh `TMPDIR` under `/tmp` and deletes it on exit, so temp files the gates leave behind do not accumulate in yours.

### Non-Claude harnesses (catch-up chore)

Claude Code is the primary harness. A methodology PR regenerates and checks only `.claude/` (`bash .claude/build.sh`); the other 10 adapters (`.codex`, `.cursor`, `.gemini`, `.kimi`, `.opencode`, `.omp`, `.pi`, `.hermes`, `.openclaw`, `.copilot`, plus the `.github/*` Copilot surfaces) are left stale and catch up later in one on-demand chore PR. Everything that builds or checks them is off by default and comes back with one switch, `DS_ALL_HARNESSES=1`: the pre-commit hook's builds, staging and Codex skill-sync gate, `scripts/check-local.sh`'s build, drift and Codex gates, `.claude/install.sh`'s `.cursor` build, and the tests that read or rebuild non-Claude output. In CI the switch is on for any PR whose branch starts with `chore/adapter-catch-up`.

To run the catch-up:

```bash
git fetch origin && git switch -c chore/adapter-catch-up-$(date +%Y%m%d) origin/main
python3 scripts/codex-skills.py inventory --repo . > /tmp/skill-compatibility.yml \
  && mv /tmp/skill-compatibility.yml .codex/skill-compatibility.yml
bash scripts/build-all.sh
git add -A -- .codex .cursor .gemini .kimi .opencode .omp .pi .hermes .openclaw .copilot \
  .github/copilot-instructions.md .github/agents .github/prompts .github/instructions .github/hooks .github/skills
git commit -s -m "chore(adapters): catch up non-Claude harnesses"
DS_ALL_HARNESSES=1 bash scripts/check-local.sh
python3 scripts/test/test_codex_skills.py
```

Then open the PR from that branch. Its body needs a filled `## North Star alignment` section (the `check-vision-alignment` check reads it, since the diff touches adapter install and build paths).

**Between catch-ups (the trade-off).** `main` carries non-Claude generated files that lag `content/`. Outside `DS_ALL_HARNESSES=1` the non-Claude installers do not run their build: they install the committed files, so the checkout stays clean and `ds-update` keeps working (the Kimi installer still builds its gitignored per-command skills, which are never committed). What those users get is a mix: files the adapters symlink straight into `content/` are current, generated files are as old as the last catch-up, and a link to a `content/` file that was renamed or deleted since then dangles until the next catch-up. `.codex/install.sh` warns that its source is stale, or that its staged build failed, and installs the committed files. To build and install a non-Claude adapter from current `content/`, run its installer with `DS_ALL_HARNESSES=1` (this dirties the checkout until the catch-up merges).

**Recovery.** If `ds-update` stops with `working tree has uncommitted changes` and lists only paths under the non-Claude adapter directories (for example after an older installer, a manual `bash .gemini/build.sh`, or an install with `DS_ALL_HARNESSES=1`), those are rebuilt artifacts. Check that none of them are your own edits, then discard them and re-run:

```bash
git -C <checkout> checkout -- .codex .cursor .gemini .kimi .opencode .omp .pi .hermes .openclaw .copilot \
  .github/copilot-instructions.md .github/agents .github/prompts .github/instructions .github/hooks .github/skills
git -C <checkout> clean -n -- .codex .cursor .gemini .kimi .opencode .omp .pi .hermes .openclaw .copilot \
  .github/copilot-instructions.md .github/agents .github/prompts .github/instructions .github/hooks .github/skills   # review, then -f
ds-update
```

Exit 2 is deliberately distinct from exit 1: it means no gate ran, so it says nothing about your change. The preflight prints the exact install command for whatever is missing. What it requires:

| Tool | Why | Install |
|---|---|---|
| bash >= 5 | macOS ships 3.2, under which `scripts/check-methodology-drift.sh` and `bin/tests/test_update_shared_constants.sh` fail for reasons unrelated to your change (below) | `brew install bash` |
| node + npm >= 11.19 | `npm` is what `scripts/check-npm-audit.sh` audits with; Node 22's bundled npm 10 reports a false actionable advisory, so match CI's npm | `brew install node`, then `npm install -g npm@11.19.0` if older |
| `espree`, `jiti`, `eslint` | `hooks/tests/test-stdin-guard.js` loads `espree`, a transitive `eslint` dependency; `hooks/tests/test-pi-compact-reload.js` loads `jiti`, a root devDependency. A `node_modules` from before jiti was added fails that test with "Cannot find module 'jiti/static'". With `eslint` installed, `hooks/pre-commit` lints staged `hooks/*.js` against `eslint.config.cjs` (skipped without it) | `npm ci` |
| pytest, pytest-timeout, pytest-xdist, pyyaml | `bin/tests/` (run in parallel here, serially in CI), and the adapter build scripts | `pip install pytest pytest-timeout pytest-xdist pyyaml` |
| zsh | the bash/zsh parity assertions in `test_check_resident_budget.sh` and `test_phase8_telemetry_shell.py` | `brew install zsh` |
| gitleaks | `test_gitleaks_allowlist_scope.sh` hard-fails without it | `brew install gitleaks` |
| gh >= 2.52 | PR tooling | `brew upgrade gh` |

**Correcting the record on local test failures.** Two beliefs about this repo circulate and are both wrong:

- "`pytest bin/tests/` has 4 pre-existing failures." It does not. The suite is green run serially and as `check-local.sh` runs it (in parallel, each file kept on one worker by `--dist loadfile`; splitting a file across workers is not safe). If you see failures, check whether a second suite is running against the same checkout: two concurrent full runs were measured producing 3 and 6 failures respectively, with a different set each time, all in `test_agentic_migrate.py` and `test_agentic_identity.py`. That is a shared-checkout race, not a pre-existing failure, and CI never runs the suite that way. (`test_agentic_cost_retro.py`'s legacy `run_tests()` block is not collected by pytest; only its `test_*` functions run there.)
- "`test_check_methodology_drift.sh` and `test_update_shared_constants.sh` fail here." Half wrong, and the half that is right names the wrong artifact. `bin/tests/test_check_methodology_drift.sh` passes under bash 3.2 (13 passed). What fails under bash 3.2 is the GATE SCRIPT it exercises, `scripts/check-methodology-drift.sh`, at `manifest_names[@]: unbound variable` - an empty-array expansion under `set -u`, fixed in bash 4.4. `bin/tests/test_update_shared_constants.sh` is the one test file that genuinely fails under bash 3.2, with a parser error. Both are toolchain failures, not code failures; they are why the preflight requires bash 5, and `scripts/check-local.sh` runs every shell gate under the resolved bash 5 rather than `/bin/bash`.

Never skip a failing gate as "known environmental". Install the dependency so the test actually runs.

## What to contribute

- Bug fixes in rules, references, or adapter scripts
- New agents or commands
- Rule improvements (make them clearer or more precise)
- New adapters for other tools (see [ADAPTERS.md](ADAPTERS.md))
- Documentation improvements

### Who benefits, and how will you know?

When scoping a change, name the outcome you expect and where you can observe it.

- **Improving DinoStack itself.** A regression test that catches lost task counts after a retry helps maintainers prevent a recurrence. Show it failing on the old hook and passing on the fix.
- **Improving development with DinoStack.** A reviewer who replays a project's bug fix can catch a test that passes even with the bug present. On a real project, record what the replay uncovered, how long it took and whether anyone had to intervene.

A change can do both. For the retry fix, the hook test establishes count restoration. To claim that users resume work without repeating instructions, also observe a client completing the original assignment after the interruption. Keep those results separate and label any untested benefit as a hypothesis.

### What's not welcome

- Customer-specific or branded workflows
- Private credentials, internal paths, or client names
- Bypasses of the project's safety conventions presented as features
- Automation that weakens the deny-list
- Wholesale rewrites of methodology rules without a protocol-change issue first

## Protocol-change process

Changes to the methodology itself - conductor rules, the Skeptic protocol, risk classification, memory persistence, worktree lifecycle, slash commands, or agent definitions - go through the protocol-change RFC flow before a PR is opened. Open an issue using the [Protocol change template](.github/ISSUE_TEMPLATE/protocol_change.yml) describing the motivation, the proposed change, backward-compatibility impact, and affected adapters. The lead maintainer approves the direction, requests revisions, or declines. Once approved, open a PR referencing the issue. See [GOVERNANCE.md](GOVERNANCE.md) for the full flow.

## PR guidelines

- One concern per PR — don't bundle unrelated changes
- Describe the *why* in the PR body, not just the *what*
- Publish and refresh the five SHA-bound delivery declarations per `content/references/delivery-record.md`; unfinished checks need owners, and human approval/UAT require actual human evidence.
- Test locally before opening: re-run `install.sh`, open a Claude Code session, verify the change works as expected
- Align changes with the North Star ([docs/overview/vision.md](docs/overview/vision.md)): a change is aligned if it advances one pillar (guard operator attention, produce verifiable outcomes autonomously, low friction, works for everyone, guard agent context, shorten wall-clock time to a finished, verified result, prevent defects at the producing step, keep methodology machinery no more complicated than the benefit it provides) without regressing another, with operator attention as the tie-breaker. Fill in the PR template's '## North Star alignment' section - required for changes touching a methodology-shaping path (see content/agents/skeptic.md step 3.6); a trivial in-scope change may answer with a one-line N/A. Write "N/A" outright for out-of-scope PRs.

### Adapter compatibility declaration

Every PR must declare which adapters it affects. The PR template includes a checklist - tick all that apply (Claude Code, Cursor, Codex CLI, Gemini CLI, Kimi Code, OpenCode, Pi coding agent, Pi oh-my-pi, Hermes, OpenClaw, VS Code Copilot, or "None" for methodology / docs-only changes). For changes that touch `content/` (the single source of truth), assume all adapters are affected unless the change is scoped to adapter-specific files. For agent-behavior changes, include a short before/after transcript in the PR body so reviewers can see the effect without re-running the scenario locally.

## Before editing

**Pull before you change anything.** Run `git fetch origin && git pull --rebase origin main` at the start of every editing session — especially one that will spawn agents or touch multiple files. This repo is actively maintained. A refactor landing remotely while you work (file renames, symlink restructures, directory reshapes) turns clean edits into hand-merges. Cheap to prevent, expensive to untangle.

## Editing content

**Edit in `content/`, never in adapter files directly.** The `content/` directory is the single source of truth:
- `content/rules/` - the 2 rule files (code-standards, conventions)
- `content/references/` - the 55 reference docs (activation-detail, agent-team, architect-conditional, base-branch-sync, batch-mode, capability-preflight, capture-classification, code-standards-detail, command-authoring, conductor-operating-rules, conductor-turn-format, conventions-detail, cross-harness-teams, cross-session-loop-resume, delegation-detail, delivery-record, design-goals, digest-return-pattern, doc-sync-obligation, engineer-unverified-input-exception, events-log, evidence-on-disk, frontend-discipline, handoff-evaluation, knowledge-commit, learnings-capture-instruction, memory-shard-convention, model-discovery, multi-developer-coordination, obsolescence-signal, open-goal-loop, orchestration-units, planning-artifacts, qa-evidence-publish, qa-gate, qa-regression-obligation, regression-test-obligation, risk-config-and-tiers, role-models, runbook-conductor, skeptic-conditional-checks, skeptic-fix-round-verification, skeptic-protocol, spawn-presets, subagent-protocol, subagent-return-contract, task-state-file, ticket-rework, tracker-create, tracker-fibery, tracker-hand-resolution, tracker-writeback, trigger-catalog, worktree-lifecycle, wrap-context-format)
- `content/commands/` - the 28 command files (ds-change-delta, ds-config, ds-cost, ds-disable, ds-help, ds-identity, ds-status, ds-brief, ds-cleanup-worktrees, ds-configure-team, ds-failure-audit, ds-feedback-triage, ds-implement-ticket, ds-init-project, ds-memory-update, ds-migrate-project, ds-evaluate, ds-harness-upgrade-prep, ds-representation-audit, ds-skeptic, ds-skill-candidates, ds-test-suite-comprehension, ds-ticket-status-sync, ds-ticket-triage, ds-update, ds-update-agentic-engineering, ds-wrap, ds-wrap-deferred)
- `content/agents/` - the 19 agent definitions (adr-drift-detector, adr-generator, architect, cross-repo-engineer, debugger, dependency-auditor, engineer, goal-condition-evaluator, investigator, learning-extractor, learnings-agent, orchestration-planner, perf-analyst, product-discovery, qa-engineer, release-orchestrator, security-auditor, skeptic, wrap-ticket)
- `content/fragments/` - shared wording kernels transcluded into multiple `content/agents/*.md` files (currently one file, `pre-submit-check-kernels.md`: five pre-submit/Skeptic check kernels shared between `engineer.md` and `skeptic.md`, `learnings-retrieval`, the whole prior-learnings retrieval instruction shared by `architect.md`, `debugger.md`, `engineer.md`, and `investigator.md`, `untrusted-content-is-data`, a short pointer to `content/references/subagent-protocol.md` §11 "Untrusted content in ingested state" shared by `debugger.md`, `investigator.md`, and `qa-engineer.md`, `shell-portability`, zsh-safe quoting guidance shared by `architect.md`, `engineer.md`, `investigator.md`, `qa-engineer.md`, and `skeptic.md`, `worker-shell`, turn-economy waiting and parseable-command guidance shared by `engineer.md` and `qa-engineer.md`, and `resource-teardown`, the close-what-you-opened rule shared by `architect.md`, `debugger.md`, `engineer.md`, `investigator.md`, `qa-engineer.md`, and `skeptic.md`). See "Shared agent-check fragments" below - **never hand-edit the interior of a `<!-- shared:<id> -->...<!-- /shared -->` span** in an agent file directly; edit the fragment source instead.

Build scripts regenerate adapter files from `content/`:
- `.claude/build.sh` - rebuilds `.claude/commands/*.md` by prepending the `/dinostack` prerequisite blockquote to each `content/commands/*.md` source. Rules, references, and agents need no copy step - `.claude/skills/dinostack/rules`, `.claude/skills/dinostack/references`, and `.claude/agents/` are all symlinks pointing directly into `content/`.
- `.cursor/build.sh` - combines frontmatter sidecars with rules to produce .mdc files, copies references and commands

The pre-commit hook runs `scripts/stamp-agent-fragments.sh` (see below) then `.claude/build.sh` automatically when `content/` files are staged (every adapter build under `DS_ALL_HARNESSES=1`, see [Non-Claude harnesses](#non-claude-harnesses-catch-up-chore)). If you bypass the hook, run `bash scripts/stamp-agent-fragments.sh` and `bash .claude/build.sh` manually before committing.

**Shared agent-check fragments.** Some wording is stated in more than one `content/agents/*.md` file (e.g. a mechanical check `engineer.md`'s pre-submit self-check and `skeptic.md`'s numbered steps both describe). Instead of two hand-synced copies, that wording is hand-edited exactly once in `content/fragments/pre-submit-check-kernels.md`, inside a `<!-- FRAGMENT:<id> -->...<!-- /FRAGMENT -->` block, and transcluded into every `<!-- shared:<id> -->...<!-- /shared -->` span across `content/agents/*.md` by `bash scripts/stamp-agent-fragments.sh` (also run by `scripts/build-all.sh` and the pre-commit hook). **The interior of a `shared:` span is a generated artifact - never hand-edit it.** The next stamp run silently overwrites a hand-edit, and if you skip the stamp step entirely, the `agent-fragment-sync` CI gate re-stamps in CI and fails the build on any drift - but that gate is advisory-only (not on the `main` ruleset's required-check list); the actual blocking coverage for a stale or corrupted span comes from `bin/tests/test_stamp_agent_fragments.py`, which runs under the required `python-bin-tests` check.

A third build script, `scripts/build-slides.sh`, regenerates `docs/slides/*.html` from `docs/slides/*-slides.md` using a pinned Marp toolchain (`scripts/package.json` + `scripts/package-lock.json`). It is a separate mechanism from the two adapter builds above: it is NOT run by the `content/` pre-commit hook. Instead it is enforced by the `slides-sync` CI gate, which rebuilds the decks and fails the build on any drift - analogous to how `adapter-sync` and `methodology-drift` enforce the adapter and methodology builds. After changing any slide `.md`, run `bash scripts/build-slides.sh` and commit the regenerated `.html`; never hand-edit the `.html`. Upgrading marp is an intentional same-PR action: bump `scripts/package.json`, regenerate `scripts/package-lock.json`, and rebuild all decks.

**Slide overflow gate (advisory, DS-203).** `scripts/check-slide-overflow.sh` (the `check-slide-overflow` job in `slides-sync.yml`) measures every rendered `docs/slides/*-slides.html` section's height in a headless Chrome and fails when content exceeds the 720px slide boundary without a matching entry in `scripts/slide-overflow-baseline.json`, the ratchet file. It is a real red job in CI, not a silently-skipped one, but is deliberately NOT on the `main` ruleset's required-checks list yet - promoting it to a blocking check is a separate operator decision, mirroring the command-file-budget gate above. If it fails on a genuinely new overflow, fix the slide; if the overflow is pre-existing debt you're not fixing in this PR, add its entry via `node scripts/check-slide-overflow.js --dump-overflows`. See `docs/slides/AGENTS.md` for the determinism mechanism and the font fail-closed policy.

**Resident budget.** `~/.claude/CLAUDE.md` no longer `@`-imports METHODOLOGY.md or the two rule files - they load only when the `/dinostack` skill is invoked. The two rule files embed verbatim into the generated `.claude/skills/dinostack/SKILL.md`; the methodology body embeds as the minimal corpus (DS-204) - a generated "Deferred at this corpus" pointer block replaces deferred content, naming `.claude/skills/dinostack/METHODOLOGY.md` (the unchanged full-corpus sibling) as where to read the full text when a named trigger fires. `scripts/check-resident-budget.sh` measures only the post-manifest body of `content/templates/claude-managed-content.md` (the Skill Loading table), which is the sole methodology content still resident in every Claude Code session, and fails if it exceeds a fixed threshold. If it fails, trim the table, or if the growth is deliberate and justified, raise `THRESHOLD` in `scripts/check-resident-budget.sh` in the same PR. The generated skill body is governed separately by `scripts/check-skill-embed-budget.sh`, which fails three ways: a FLOOR and a CEILING bounding its byte size, and an embed-completeness check pinning `EXPECTED_SECTION_COUNT`/`EXPECTED_RULES_COUNT` against the actual `content/sections/[0-9][0-9]-*.md` and `content/rules/*.md` (excluding `module-manifest.md`) file counts. Adding, removing, or renumbering any of those source files fails this check until you bump the matching constant in the same commit - the same discipline as the `THRESHOLD` bump above, just against a file count instead of a byte size. Every exit path (pass, below floor, or above ceiling alike) also carries an informational, git-based "burn" line (DS-182) - a B/day rate, not a raw delta, on `SKILL.md` versus its resolved base ref, plus a days-to-limit estimate - purely informational, never a failure condition, since `SKILL.md` is a generated artifact whose size on any branch reflects upstream `content/**` churn as much as this branch's own diff; it renders a distinct "SKIPPED" variant (never a crash, never a blank line, never a false pass/fail) when git or a base ref is unavailable. See the "Resident-set budget ratchet" decision in `AGENTS.md` for detail.

**Command file budget (advisory).** `scripts/check-command-file-budget.sh` measures the raw on-disk byte size of `content/commands/ds-implement-ticket.md` directly, catching unbounded growth of the single largest command file - a class the resident-budget gate above cannot see, since it deliberately measures only the assembled resident set. Runs as a CI job (`command-file-budget.yml`) that fails (goes red, with a `::error::` annotation) on overage like any other check - it is advisory only in the sense that it is deliberately NOT on the `main` ruleset's required-checks list yet, not because the run itself is swallowed. If it fails, trim the file, or if the growth is deliberate and justified, raise `THRESHOLD_BYTES` in `scripts/check-command-file-budget.sh` in the same PR. Since this file is hand-authored (unlike the generated skill body above), it also carries a hard-failing per-PR `DELTA_LIMIT_BYTES` (DS-182) - the file's own byte delta versus its resolved base ref, distinct from the absolute-size `THRESHOLD_BYTES` axis, since a fixed ceiling on a file everyone edits makes pass/fail a function of merge order rather than a given PR's own diff. Both axes degrade gracefully (SKIPPED, never a hard failure) when git or a base ref is unavailable. See the "Command file size ratchet" and "Per-PR delta axis" decisions in `AGENTS.md` for detail.

**Command arg-substitution gate (advisory, DS-192).** `scripts/check-command-arg-substitution.py` fails when a bare `$0`-`$9`/`$ARGUMENTS` token reappears inside an executable (bare/```bash/```sh/```shell/```zsh) fence anywhere under `content/commands/**` - Claude Code's slash-command argument substitution textually replaces those tokens in the delivered instruction BEFORE the model reads it, silently corrupting awk field-selector syntax (e.g. `$0=="branch "b`) at any site relying on it. Runs as a non-required CI job (`command-arg-substitution.yml`); a passing gate is scan-only and never regenerates or diffs `content/commands/ds-implement-ticket.md` against itself, since doing so would flip that file's provenance classification under `scripts/gate-provenance.sh`. `bin/tests/test_check_command_arg_substitution.sh` exercises the six named reddening mutations (a reverted fixed site, a freshly injected bare token, a yaml-fence decoy that must NOT trip the gate, an empty discovery set, an unrecognized fence line, and an unterminated fence block); `bin/tests/test_arg_substitution_field_rewrites.sh` proves each rewritten awk idiom (`$NF`, `-v idx=N '{print $(idx)}'`) produces output byte-identical to its pre-rewrite bare-`$N` form.

**Codex skill budget (advisory; with the Copilot, Gemini and Kimi skill budgets, runs only under `DS_ALL_HARNESSES=1`).** `scripts/check-codex-skill-budget.sh` guards the Codex adapter's trigger-loaded methodology (DS-183): a FLOOR on `.codex/skills/dinostack-codex/METHODOLOGY.md`'s byte size and a CEILING on `.codex/AGENTS.md`'s byte size (the stub is expected to stay small; the methodology body it points at is expected to stay complete), an embed-completeness check (via the same `budget_check_embedded_set` helper `check-skill-embed-budget.sh` uses) pinning the section and rules file counts embedded there, and a rules-reachability check specific to the Codex build. Same axes and degrade behavior as the resident-budget and skill-embed gates above (informational burn line, no hard delta axis - `METHODOLOGY.md` is a generated artifact). Registered in `bin/ds-evaluate`'s `BUDGET_SCRIPTS`, deliberately not on the `main` ruleset's required-checks list. If it fails, see its own script header for remediation.

**Frontmatter sidecars.** Cursor rules require YAML frontmatter. This metadata lives in `.cursor/rules/frontmatter/*.yaml` (one file per rule). The cursor build script combines the sidecar with the rule content to produce the `.mdc` file. Edit the sidecar to change frontmatter; edit `content/rules/` to change rule content.

## Architecture guardrails

**Methodology vs. adapters.** Rules and references live in `content/rules/` and `content/references/`. Adapters (`.claude/`, `.cursor/`) translate those into tool-specific formats. Content changes go in `content/` - never edit generated adapter files directly.

## Developer Certificate of Origin (DCO)

This project uses the [Developer Certificate of Origin](https://developercertificate.org) as a lightweight alternative to a CLA. By adding a `Signed-off-by` line to your commits, you certify that you wrote the contribution or otherwise have the right to submit it under the project's license.

### How to sign a commit

```bash
git commit -s -m "your message"
```

The `-s` flag appends a line like `Signed-off-by: Your Name <you@example.com>` using the name and email from your local git config.

### Fixing missing sign-offs

- Last commit only: `git commit --amend --signoff` then `git push --force-with-lease`
- Multiple commits in a PR: `git rebase --signoff <base-branch>` then force-push

### AI-assisted contributions

If you used AI assistance to author your contribution, certify in the PR description that you reviewed the AI-generated content and have the right to submit it under the project license. The DCO sign-off applies regardless of how the contribution was authored.

PRs without a signed-off commit on every commit will be blocked by the DCO check (configured by `.github/workflows/dco.yml`).

## What stays local (never commit these)

The `.gitignore` is the source of truth. Key entries to know:

- **`docs/planning/`** - Briefs, Plans, ADR working drafts, architect-plan notes, risk registers, rollback docs, and verification-gate files. These are local by design. The `no-planning-docs` CI guard fails any PR that tracks a file under `docs/planning/` (remove with `git rm --cached docs/planning/<file>`).
- **`/.agentic/`** - runtime state: loop/task/event state, worktrees, eval logs. This repo's `.agentic/` is root-anchored and fully gitignored - unlike consumer projects, which carve out `config.json`, `learnings.md`, etc. for committed tracking. Do not add `.agentic/` files to this repo without a deliberate gitignore carve-out.
- **`*.local` env and settings files** - `.claude/settings.local.json`, `.env.local`, and `.env*.local` are secrets. Never commit them.
- **AI assistant adapter dirs** - `.agents/`, `.goose/`, and generated Kimi skill dirs are local-only.

## Where documentation lives (committed homes by audience)

When contributing a new feature, pick the right home for each artifact:

| Audience | Where it lives |
|---|---|
| Code reader | The code itself, with a comment only for what the code cannot show - see `content/rules/code-standards.md` §Code Comments. `bin/` and `hooks/` scripts keep the header docstring their own `AGENTS.md` documents. |
| End user of the feature | `content/commands/<command>.md` or `content/references/<ref>.md`. Note: editing `content/**` requires rebuilding the Claude Code adapter (`bash .claude/build.sh`) in the same PR, or CI (`check-adapter-sync` / `methodology-drift`) fails. |
| Operator / maintainer of a non-trivial feature | A committed feature README co-located with the code (e.g. `hooks/<feature>.README.md`). Include: how to enable/configure it, what state it owns, how to stop/reset it, the security model, and the rollback procedure. This is the committed home for content that would otherwise be stranded in `docs/planning/`. |
| Durable facts and decisions | `MEMORY.md` and `decisions.md`, where the project tracks them as committed files - in DinoStack itself both are gitignored local scratch (DS-129), so use the relevant `AGENTS.md` (agent-facing conventions) instead. |
| Contributors / reviewers (North Star alignment) | `docs/overview/vision.md` - the product-intent lens every PR is measured against. Read it before opening a change that affects operator attention, autonomy, or verifiability. |

## Contributing a feature - documentation checklist

Before opening a PR for a new feature:

- [ ] Keep planning artifacts in `docs/planning/` local - do not commit them.
- [ ] Migrate durable rationale (risk register, rollback plan, security model, operator runbook) out of local planning docs into a committed home (a feature README).
- [ ] Add or update the user-facing command/reference doc if the feature is user-invokable, and rebuild the Claude Code adapter (the pre-commit hook does this automatically on `content/` changes; to rebuild manually, run `bash .claude/build.sh` - `check-adapter-sync` CI verifies it). The other adapters catch up in the [catch-up chore](#non-claude-harnesses-catch-up-chore).
- [ ] Sign every commit with `git commit -s` - the DCO check is required.

## Style

Match existing patterns before adding new ones. Rules are terse by design. Look at existing rule files before writing new content - if it reads longer than the files around it, trim it.

