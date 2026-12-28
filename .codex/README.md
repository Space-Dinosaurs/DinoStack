# DinoStack Codex adapter

The Codex adapter installs DinoStack's global methodology, named agents,
lifecycle hooks, and exactly four native Codex skills.

## Native skills

`.codex/skills/` is generated and contains only:

| Skill | Source and purpose |
|---|---|
| `dinostack-codex` | Core engineering methodology generated from `content/SKILL.md` and the assembled methodology. |
| `dinostack-codex-brief` | Native `$dinostack-codex-brief` workflow generated from `content/commands/ds-brief.md`. |
| `dinostack-codex-wrap` | Native `$dinostack-codex-wrap` workflow generated from `content/commands/ds-wrap.md`. |
| `dinostack-codex-implement-ticket` | Native `$dinostack-codex-implement-ticket` workflow generated from `content/commands/ds-implement-ticket.md`. |

Each directory has a generated `SKILL.md`, `RESOURCE-MAP.json`, and
`.dinostack-skill.json`. The core skill also has generated `METHODOLOGY.md` and
relative resource symlinks to repository-owned rules, commands, agents,
references, sections, scripts, hooks, binaries, and project templates. The
three workflow skills link their `resources` entry to the core skill instead
of duplicating those resources.

`scripts/codex-skills.py` performs the deterministic transformation.
`.codex/skill-compatibility.yml` is the reviewed occurrence inventory, and
`.codex/skill-frontmatter/*.yml` supplies the four frontmatter blocks. Generated
skill files must not be edited by hand.

## Open workflows

In a local Codex desktop project, type `/prompts:ds-help` in the composer to
find DinoStack's installed custom prompts. To open project onboarding, select
or type `/prompts:ds-init-project`, then submit. Put any workflow arguments
after its name in the same message. Onboarding asks for your choices before
scaffolding. The slash picker uses the `/prompts:` prefix.

Desktop custom prompts are a legacy feature verified in desktop version
26.1117.41037 (build 29803). On builds that lack this picker path, and in
Codex CLI 0.173.0, type `$`, select `dinostack-codex`, and send
`$dinostack-codex workflow` for read-only discovery or
`$dinostack-codex workflow ds-init-project` for onboarding. The native path
works alongside the dedicated brief, wrap, and implement-ticket skills.

Both entry points open the same canonical workflow. Some workflows require
capabilities or data outside the current Codex session. The agent reports
the specific blocker before acting when it cannot execute a required step.
In particular, the global settings helpers in `ds-config`, `ds-status`,
and `ds-disable --global` target the shared activation config and are unavailable
through the workflow entry when a separate profile is active. `ds-cost` and
`ds-failure-audit` use Claude Code telemetry.

## Shared skill namespace and upgrades

Codex uses `dinostack-codex`, `dinostack-codex-brief`, `dinostack-codex-wrap`, and
`dinostack-codex-implement-ticket` as both directory and frontmatter names.
Gemini also discovers `~/.agents/skills`, and prefers it over `~/.gemini/skills`
at the same tier. The Codex namespace prevents its core payload from overriding
Gemini’s `dinostack` skill outside this repository.

Re-run `bash .codex/install.sh --no-identity` after updating. It removes obsolete
`dinostack`, `brief`, `wrap`, `implement-ticket`, and `agentic-engineering` links
only when their normalized targets match this checkout’s generated sources,
including relative and dangling links. Real entries and foreign links survive;
resolve reported conflicts yourself before retrying. No old-name aliases remain.
Use the namespaced dollar invocations above; canonical source command names stay
unchanged. Uninstall applies the same ownership checks.

Other harnesses can still discover these skills. Their Codex-only descriptions
and entry guards catch accidental activation of incompatible dispatch instructions;
they do not filter discovery. Retire the guards when the payload becomes
harness-neutral or discovery becomes harness-isolated.

## Installation

```bash
git clone https://github.com/Space-Dinosaurs/DinoStack.git ~/DinoStack
bash ~/DinoStack/.codex/install.sh
```

The installer runs `.codex/build.sh`, then creates these user-scope skill
symlinks:

```text
~/.agents/skills/dinostack-codex -> <checkout>/.codex/skills/dinostack-codex
~/.agents/skills/dinostack-codex-brief               -> <checkout>/.codex/skills/dinostack-codex-brief
~/.agents/skills/dinostack-codex-wrap                -> <checkout>/.codex/skills/dinostack-codex-wrap
~/.agents/skills/dinostack-codex-implement-ticket    -> <checkout>/.codex/skills/dinostack-codex-implement-ticket
```

It does not overwrite a real file/directory or a symlink owned by another
installation. Reinstalling is idempotent, refreshes checkout-owned links, and
migrates the former single core-skill link when present. Old checkout-owned
links under the Codex config directory are removed because Codex user skills
belong under `~/.agents/skills/`.

The installer also:

- links `.codex/AGENTS.md` (the trigger-load stub) to the selected Codex config directory when the
  dinostack-codex skill is reachable, or a real `AGENTS.degraded.md` companion file written inside that
  same Codex config directory (full methodology embedded directly, never inside this checkout so a
  `git clean` cannot remove it) when it is not;
- installs regular `prompts/ds-*.md` files in the selected config directory for
  the desktop custom-prompt picker. It upgrades known legacy symlinks to this
  checkout's own prompt files and preserves user files, foreign links, and edited
  copies. A legacy link with a saved backup is left in place. Use the native
  skill for that workflow while the link occupies the prompt name. Restart the
  desktop app after updating to reload the picker;
- links generated `.codex/agents/` TOML definitions;
- links snapshot-backed lifecycle hooks and adds a missing `codex_hooks` flag to the existing
  `[features]` table (including indented headers), preserving an explicit `false` and string
  contents; unsupported inline or dotted features definitions are left unchanged with a warning;
- links DinoStack command-line helpers into `~/.local/bin`;
- preserves or backs up user-owned config according to the installer guards.

The default activation config is `$HOME/.claude/agentic-engineering.json`.
For a redirected Codex config directory, activation is isolated at
`<selected-config>/agentic-engineering.json`; runtime precedence is
`AGENTIC_CONFIG_DIR` > `CODEX_HOME` > default. A redirected Codex install
does not validate, create, or mutate `$HOME/.claude`. Lifecycle hooks use the same runtime
precedence to locate `<selected-config>/hooks.json`. The installed snapshot runs the selected
installation's `bin/ds-status --codex --json` at the event working directory. Active projects
receive the config path, mode, marker, state and profile on prompt submission. A real opt-out
in opt-out mode suppresses risk and auto-load guidance. Commented examples have no effect.
Use `ds-status --codex` to check either state.
`--config-dir` selects the installation destination only: launch Codex with `AGENTIC_CONFIG_DIR`
or `CODEX_HOME` set to that directory to select it at runtime. The desktop
custom-prompt loader uses `CODEX_HOME`, or `~/.codex` by default. To use its picker
with a redirected install, launch desktop with matching `CODEX_HOME` and DinoStack
config paths. A conflicting `AGENTIC_CONFIG_DIR` will block desktop workflow
execution rather than use another profile.

Create each profile with the installer. When moving a profile, preserve symlinks.
Copying the contents of `hooks.json` breaks the link to the selected snapshot and
older commands can try to run files under the profile's parent directory.
Run `ds-doctor` with the same profile environment to check for broken links and
flattened copies. Re-run `bash .codex/install.sh` in that environment to repair
managed links. The installer saves recognized copies as `hooks.json.flattened-*`
and leaves custom files and existing backups in place. To undo a repair, remove
only the new symlink and move the saved file back. Review changed commands in
Codex `/hooks` before trusting them, then start a fresh session.

After a root-session compaction in an active project, the SessionStart `compact` hook
tells Codex to read the installed `dinostack-codex` `SKILL.md` again, and the PreToolUse
hook denies the first other root-session tool call once. Agent launches are never denied.
Trust the new PreToolUse hook in `/hooks` after re-installing.
The reload includes a [task checkpoint](../docs/codex-continuation.md#task-recovery-after-compaction)
when the main agent saved one for the matching session.

### Worker launches and edits

In an active project the conductor handles planning, reservations and release automatically.
The [worker procedure](../docs/codex-worker.md) describes the underlying commands.
The trusted hooks use the selected installation's dispatcher and the versioned snapshot.
Reservations live in `~/.agentic/workers/`, shared with Claude Code. Inactive projects skip
these checks, except that a reserved worktree stays closed to other callers and a reserved
worker or `cross-repo-engineer` keeps its limits. For a worker in another repository, see
"Worker in another repository" in [subagent-protocol.md](../content/references/subagent-protocol.md).

- `PreToolUse` checks `spawn_agent`, including the Codex 0.177.4 spelling
  `collaborationspawn_agent`. It rejects nested launches, checks explicit tier and Skeptic
  constraints and requires a fresh reservation for implementation workers. Codex starts
  agents asynchronously. A tier downgrade is enforceable only when `ds-models`
  can read a Codex `tier-map.yml` with PyYAML and identify the requested model.
  Skeptic round extensions require recorded main-session `UserMessage` events.
  Ephemeral sessions lack that evidence.
- `PostToolUse` binds the returned child identity to its reservation. A binding failure
  leaves the child without patch access. It cannot undo a launch. Codex v2 needs
  the parent transcript to identify the child from the returned task path.
- `PreToolUse` checks `apply_patch` paths. It blocks conductor edits to shippable files
  and restricts a bound implementation worker to its assigned checkout, or a document
  worker to the files its reservation lists
  ([Document work](../docs/codex-worker.md#document-work)). Use absolute
  worktree paths because the child can inherit the conductor's working directory.
  Read-only agents cannot patch files. A `qa-engineer` still needs a reserved checkout
  to run tests but cannot patch it. The named capture roles retain their project
  contracts. `learning-extractor` updates learnings, `learnings-agent` captures learnings
  and memory, and `wrap-ticket` updates memory, decisions and recent focus under the
  existing wrap lock. A line such as `Decision log: notes/decisions.md` in the root
  `AGENTS.md` selects a custom decision log. Otherwise the hook looks for
  `decisions.md`, `docs/decisions.md` or `docs/adr/` in order, falling back to
  a new root `decisions.md` when none exist.

These checks prevent accidental shared-checkout edits, including a writer targeting
the parent directory. Keep them until equivalent native controls cover launch prerequisites,
exclusive worktrees and patch paths. They require enabled, trusted hooks, matching events
and correct role and risk declarations. A pre-tool refusal exits 2. Shell commands, scripts,
other tools and unmediated filesystem writes remain outside the patch checks. If Codex kills
a hook at its time limit, the call goes ahead. There is no
filesystem sandbox. Reserve the shell for inspection, builds and tests.

To update:

```bash
cd ~/DinoStack
git pull
bash .codex/install.sh
```

To remove only the desktop prompts from a selected profile:

```bash
python3 "$HOME/DinoStack/.codex/lib/desktop-prompts.py" uninstall \
  --repo "$HOME/DinoStack" --config-dir "/absolute/path/to/codex-profile"
```

Prompt removal preserves user files, foreign symlinks, edited prompts, and
other profiles. For a proven legacy link, it restores the newest regular
user backup when safe.

To remove the whole adapter, including its shared skills and default
configuration artifacts:

```bash
bash ~/DinoStack/.codex/uninstall.sh
```

Owned hook-flag removal targets the real `[features]` assignment, preserving
strings, unrelated settings, surrounding comments, and table headers.
Ambiguous definitions retain the flag and marker for manual cleanup.

## Build and verification lifecycle

`.codex/build.sh`:

1. assembles `.codex/AGENTS.md` and translates its workflow guidance through
   the same native-skill/manual-dispatch contract used by the skill generator;
2. rebuilds the relative `.codex/commands/` and `.codex/references/` symlink
   mirrors plus the shared hook symlink;
3. generates exactly four native skills through `scripts/codex-skills.py`;
4. regenerates named-agent TOML files.

Run the public build:

```bash
bash .codex/build.sh
```

Run the read-only skill and mirror check:

```bash
bash scripts/check-codex-skill-sync.sh
```

The equivalent direct check works from any current directory:

```bash
python3 scripts/codex-skills.py check --repo /absolute/path/to/DinoStack
```

If a reviewed canonical prose change creates or removes compatibility
occurrences, inspect and refresh the inventory before rebuilding:

```bash
python3 scripts/codex-skills.py inventory --repo . > .codex/skill-compatibility.yml
bash .codex/build.sh
bash scripts/check-codex-skill-sync.sh
```

CI runs the read-only check, the generator/mutation suite, a clean-clone build,
the public build, and a final clean-diff assertion. The repository pre-commit
hook also invokes the Codex skill check whenever relevant canonical inputs,
generator configuration, workflow gates, mirrors, or generated outputs are
staged.

## Other Codex adapter artifacts

- `.codex/AGENTS.md` - generated global stub (runtime binding preamble, activation-preflight
  pointer, and a skill-load-on-trigger instruction). The full methodology body loads on trigger
  via the `dinostack-codex` skill (`.codex/skills/dinostack-codex/METHODOLOGY.md`), not from this file
  (DS-183). `.codex/install.sh` normally symlinks the installed `AGENTS.md` at this stub; when the
  skill link is unhealthy at install time it instead writes the full body into a separate
  `AGENTS.degraded.md` companion file inside the selected Codex config directory (never inside
  this checkout, so nothing here can delete it) and symlinks the installed `AGENTS.md` at that
  file instead - never at a real, non-symlinked destination, since
  `bin/ds-codex-dispatch runtime-bindings` requires the installed entry to be a symlink.
- `.codex/agents/*.toml` - generated named-agent definitions.
- `.codex/config/hooks.json` - lifecycle hook configuration.
- `.codex/hooks/` - Codex hook implementations and the shared-hook symlink.
- `.codex/commands/` - relative symlink mirror of canonical command documents
  for manual workflows not exposed as native skills.
- `.codex/references/` - relative symlink mirror of canonical references.

The workflow entries use the repository dispatcher to read canonical command
documents for workflows without a dedicated skill. The repository-only
`.codex/prompts/` build output is distinct from the installed desktop prompt
copies.

## Coexistence and permissions

Codex uses `~/.codex/` and `~/.agents/skills/`; Claude Code uses
`~/.claude/`. The adapters can coexist. Codex's current Stop hook writes
session continuity to `~/.codex/projects/[hash]/context.md`. Project-local
`<cwd>/.agentic/context.md` adoption belongs to the separate
context-writer-migration unit and has not shipped in this generator unit.

For a trusted checkout, the recommended Codex configuration is:

```toml
sandbox_mode = "danger-full-access"
approval_policy = "never"
```

Use stricter settings for untrusted repositories or prompts. See
[`docs/codex-permissions.md`](../docs/codex-permissions.md) for details.

## Continuing authorized work

Examples and questions leave the agreed outcome unchanged. For a full Elevated launch,
the independent reviewer checks the request, acceptance criteria, applicable corrections
and any approval for changing architecture. The dispatcher validates the
[review record](../docs/codex-worker.md). Its fields cannot establish consent or prove
that a correction was saved. Verify the saved entry before a dependent brief, keeping
private memory out of the record.

The [Codex continuation guard](../docs/codex-continuation.md) can request one
additional pass for unfinished work, including after a side task. A promise grants no
new authority. Respect pauses and approval requirements. Use `ds-continuation status`
to check counts. If tracking is unavailable, retain outstanding work in context and
report evidence or a specific blocker for each requested outcome. It uses the project's
`abdication_guard_enabled` opt-in. Check hook registration, snapshot freshness
and current-session evidence with `ds-doctor`. The existing Stop context writer
remains independent.

## Headless conductor lanes

`ds-lane` launches the invoking harness: Codex native `CODEX_THREAD_ID` selects
Codex; Claude native session markers select Claude. Installed binaries never
choose the backend. `AE_ADAPTER` and `DS_LANE_HARNESS=codex|claude` must agree
with native identity. Missing or conflicting identity or live policy refuses
without fallback. `doctor [--json]` reports the selected harness and permission
readiness separately from optional watch views (a detached tmux window inside
tmux; macOS Terminal tabs only with `DS_LANE_VIEWER=terminal`); headless lanes
work without a controlling terminal. Auth and quota are unverified until a run.

Claude uses streaming print mode and accepts live `send`. Codex uses finite
`exec --json` input: live `send` refuses, `close` leaves execution running, and
messages are delivered by `resume` after exit. Both support task markers,
status, tail, reap, wait, stop and exact-session resume. Fatal backend events
override completion markers; a successful turn alone is not task completion.
A Claude lane closes its own input once its turn ends with `LANE-DONE`, so it
exits and frees its slot with no command run. Routine commands reap first,
which also closes a `LANE-BLOCKED` lane's input, so its ruling goes by `resume`
once it has exited. `send` refuses a `done` lane (use `resume` after exit), and
`wait <name>...` blocks until a named lane is done, blocked or dead.

Resume uses the original saved executable, config, cwd and permission context,
even when another harness invokes it. Claude preserves its live permission
mode; explicit mode cannot override a different native mode. Codex preserves
supported danger-full-access, read-only or workspace-write sandbox context and
denies unattended escalation (`approval_policy=never`). Unknown policy shapes
refuse. `CODEX_HOME` selects Codex runtime config; `AGENTIC_CONFIG_DIR` remains
an activation binding. Marker-less callers require explicit harness binding
plus Claude `DS_LANE_PERMISSION_MODE` or absolute `DS_LANE_CODEX_CONTEXT_FILE`
containing `{cwd, approval_policy, sandbox_policy}`. Executable overrides are
`DS_LANE_CODEX_BIN` and `DS_LANE_CLAUDE_BIN`.

Legacy records with `claude_bin` remain Claude. Legacy resume requires
`DS_LANE_LEGACY_CLAUDE_CONFIG_DIR` plus captured Claude init permission mode and
cwd; there is no guessed migration. See the canonical
[runbook conductor procedure](../content/references/runbook-conductor.md) for
launch, pending ruling delivery, and optional watch views. Native Windows
headless detachment and new bridge terminal UI are unsupported.
