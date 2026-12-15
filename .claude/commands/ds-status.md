---
description: "Shows the resolved mode/profile, WHERE each value comes from, what behavior it produces, and how to change it."
---

> **Prerequisite:** If the /dinostack skill has not been loaded in this session, invoke it first before proceeding.

# /ds-status

Read-only inspection of the dinostack activation resolver.
Dumps the resolved global config, project marker, profile, and
first-activation sentinel state. Writes nothing.

Implementation: `bin/ds-status` (Python 3 stdlib).

## Usage

```
ds-status [--codex] [--json]
```

In Codex, run `ds-status --codex`. Setting `AGENTIC_CONFIG_DIR` or `CODEX_HOME`
also selects Codex. The dispatcher validates the selected installation and
activation file in that order of precedence, falling back to the shared Claude
config only when neither variable is set. The marker comes from the project
root, even when invoked in a subdirectory. A comment such as
`<!-- agentic-engineering: opt-out -->` does not match a whole marker line.

`--json` returns the activation decision, including `config_path`, `project_dir`,
`mode`, `marker`, `active` (boolean), `profile`, source fields and `skill_auto_load`.
The human report also shows status and guidance.

Default Claude inputs

- `~/.claude/agentic-engineering.json` (global config)
- `<cwd>/AGENTS.md` (project marker; resolves through `CLAUDE.md` `@AGENTS.md` import if present)
- `<cwd>/.agentic/.activated` (first-activation sentinel)
- `<cwd>/.agentic/config.json` (project config; surfaces the `deferred_wrap_daemon` toggle - prints its value, or `false` when the file or key is absent)
- `<cwd>/.agentic/wrap/lock` plus its `owner.json` / `owner` bodies (wrap-lock state: held / abandoned / free, plus the hold age)

## Output

```
dinostack status
  global config: /Users/<you>/.claude/agentic-engineering.json (found)
  mode: opt-out (source: global config)
  profile: default (source: global)
  set_at: 2026-04-15T12:00:00Z
  project marker file: /path/to/project/AGENTS.md
  marker: none
  active: yes (mode=opt-out + marker=none -> active: opt-out activates everywhere unless a project opts out)
  sentinel: .agentic/.activated (present)
  deferred_wrap_daemon: false (source: .agentic/config.json; out-of-session daemon for deferred /ds-wrap jobs)
  wrap lock: free

Held examples (only when .agentic/wrap/lock exists):
  wrap lock: held role=agent session=f176f720-a218-4cac-84a0-1489abe7aa1d age=3m
  wrap lock: held role=agent session=(none) age=10h18m - past the abandonment threshold; the next `ds-wrap-acquire-lock` clears it if the holder is gone

DEPRECATED example (only shown when a legacy preset key is present at some scope):
  DEPRECATED: preset key 'strict' (global) resolved to profile=strict; migrate by setting
  profile=strict directly - preset support will be removed after the deprecation window.

What this means
  Active here: yes. The methodology governs how work gets done in this project.
  Shippable edits require a worktree-isolated engineer, including Low changes.
  Elevated work also requires an independent Skeptic review.
  Profile 'default': Qualifying local single-file edits and small single-concern changes are Low.
  (relaxed: Low also covers qualifying small UI changes and bounded 2-3 file edits.)
  (strict: UI copy, renames and targeted wording fixes are Elevated. All Elevated work takes the full route.)

How to adjust
  Change the profile for THIS project:
    add a line to /path/to/project/AGENTS.md:  agentic-engineering-profile: relaxed   (or default / strict)
  Change the profile GLOBALLY:
    edit /Users/<you>/.claude/agentic-engineering.json  ->  "profile": "relaxed" | "default" | "strict"
  Turn the skill OFF for this project:        /ds-disable
  Turn it off EVERYWHERE:                      /ds-disable --global
  See every command:                           /ds-help

Note: deleting the sentinel re-arms the first-activation notice only.
To opt out, use /ds-disable.
```

The `source` annotation on `mode` and `profile` records where
the effective value came from:

- `mode` source: `global config` - the mode was read from the selected
  activation file; `global config (default; file missing)`
  - the config file is missing or malformed, so `mode` falls back to its
  `opt-out` default.
- `global` - the profile value comes from a valid `profile:` key in
  the selected activation file.
- `project` - the value comes from a valid `agentic-engineering-profile:`
  line in `AGENTS.md`.
- `global (legacy preset)` - no valid `profile` key at global scope, but a
  legacy `preset:` key resolved to this value via the deprecated preset
  table (see the DEPRECATED notice, which fires on presence of the legacy
  key regardless of whether it wins).
- `project (legacy preset)` - no valid `agentic-engineering-profile:` line
  in `AGENTS.md`, but a legacy `agentic-engineering-preset:` marker resolved
  to this value.
- `global (default; unset)` - nothing valid at any scope; falls back to the
  hardcoded `default`.
- `.agentic/config.json` - the `deferred_wrap_daemon` line comes from the
  project config file; when the file or the key is absent, the line prints the
  documented default (`false`).
- `.agentic/wrap/lock` - the `wrap lock` line reports `free` when the directory
  is absent and `held role=... session=... age=...` when it exists, appending a
  "past the abandonment threshold" note once the hold exceeds 30 minutes (with a
  session id) or 4 hours (without one). It is **advisory, not authoritative**:
  it reports observable facts and does not re-derive the abandonment predicate,
  which lives once in `wrapLockAbandoned` (`hooks/lib/wrap-marker.js`) and is
  acted on only by `ds-wrap-acquire-lock`. This line exists because **no
  operator-invocable command could previously reveal a wedged lock** - the
  10.3-hour orphan that silently discarded 49 `context.md` writes across 6
  sessions had to be diagnosed by hand. `context.md` writes are no longer
  lock-gated, so an abandoned lock is now an inconvenience rather than a
  data-loss condition, but it still blocks `/ds-wrap` until cleared.

The `active` line carries the derivation that produced the active state -
the `(mode=... + marker=... -> active|inactive: <reason>)` clause - so it is
self-explanatory why the project is or is not governed. The "What this means"
block explains the review behavior for active projects (with the other
two profiles shown as parenthetical contrast), and the "How to adjust" block
lists the exact edits to change the profile or turn the skill off. A
DEPRECATED line appears whenever a legacy `preset` key is present at either
scope, independent of whether it won resolution.

## Sentinel as reset

The `.agentic/.activated` sentinel is the per-project record that the
first-activation notice has already been shown. Deleting it re-arms the
notice only - it does NOT change activation state, the global config,
or the project marker. To actually opt the project out, use
`/ds-disable`.

## Exit code

- `0` on success. Claude uses defaults for missing or malformed config.
- `2` on invalid arguments, invalid Codex bindings or unreadable or malformed
  Codex config. No activation decision is printed in this case.
