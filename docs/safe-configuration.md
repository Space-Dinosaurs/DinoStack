# Safe configuration

How to configure DinoStack so the agent has enough access to work while the
destructive edges are railed off. This is the operational companion to
[SAFETY.md](../SAFETY.md) (posture), [threat-model.md](threat-model.md) (what
the configuration defends against), and
[secrets-and-permissions.md](secrets-and-permissions.md) (where secrets live).
Report flaws via [SECURITY.md](../SECURITY.md).

Throughout: the configuration here is a **safety rail, not a sandbox**. It
reduces the chance and blast radius of a bad action; it does not make harm
impossible.

For a complete list of every setting and its default, see [configuration-reference.md](configuration-reference.md).

## Permission modes

The Claude Code installer ([`.claude/install.sh`](../.claude/install.sh)) offers
to set `defaultMode: "bypassPermissions"` in `~/.claude/settings.json` (around
line 746). In this mode agents use tools without prompting on every call -
constant prompts otherwise stall subagents. The trade is that the deny-list and
the methodology's review process become the things standing between the agent
and a destructive action, so keeping them in place matters.

If you do not enable `bypassPermissions`, Claude Code prompts per tool call and
you approve each one manually. That is the most restrictive posture and is
appropriate for untrusted or high-stakes work.

## The deny-list

This is the single canonical listing of the deny-list rules. The recommended
permission setup adds these eight patterns to `permissions.deny` in
`~/.claude/settings.json`, defined in the `recommended_deny` array in
[`.claude/install.sh`](../.claude/install.sh) (lines 736-743):

```
Bash(git push --force*)
Bash(rm -rf*)
Bash(git reset --hard*)
Bash(git clean -f*)
Bash(sudo rm*)
Bash(dd if=*)
Bash(shutdown*)
Bash(reboot*)
```

**Merge, not overwrite.** The installer merges these into any existing deny
rules rather than replacing them (`existing_deny | set(recommended_deny)` in
[`.claude/install.sh`](../.claude/install.sh) ~754 and ~782). Your own custom
deny rules are preserved; re-running the installer only adds the missing ones.

**Finite pattern rail caveat.** Each entry matches a **specific command
pattern**. The deny-list blocks the common destructive forms, not the entire
class of destructive actions. A damaging command expressed in a way the patterns
do not match - a different tool, an indirect invocation, a wrapper script - is
not blocked. Treat the deny-list as a rail against the obvious footguns, not as
a comprehensive filter. The matching layers above the deny-list (risk
classification and Skeptic review) exist precisely because the pattern list
cannot be exhaustive.

The recommended **allow-list** (the `recommended_allow` array,
[`.claude/install.sh`](../.claude/install.sh)) grants `Bash(*)`, the bare
`Write` and `Edit` tool rules, and path-scoped `Edit(~/.claude/**)` /
`Edit(~/.claude/projects/**)` rules so routine agent work does not stall.
Only `Edit(path)` rules are matched by Claude Code's file-permission checks -
path-scoped `Write(path)` rules are silently ignored and trigger a startup
warning, so the installer no longer adds them and migrates them out of
existing `~/.claude/settings.json` files that still have them (`legacy_allow`
in the same script). The strip only runs when the bare `Write` rule is
already present in the pre-migration config; if it is absent, the scoped
rule is left in place. This does not change effective permissions either
way - bare `Write` is added by the recommended-merge regardless, and the
scoped rule is inert - it only avoids the installer editing a config a
user may have deliberately narrowed without their input. The trade-off is
that Claude Code's startup warning about the inert scoped rule persists
for that edge case.

## Hooks

DinoStack ships hooks in [`hooks/`](../hooks/). PreToolUse and Stop hooks, and
the SubagentStop/SessionEnd browser reaper, are wired into
`~/.claude/settings.json` by the installer; `pre-commit` is a git hook
installed separately:

- [`enforce-askuserquestion-default.py`](../hooks/enforce-askuserquestion-default.py)
  - PreToolUse; denies a co-equal multiple-choice prompt with no recommended default.
- [`enforce-background-spawn.py`](../hooks/enforce-background-spawn.py)
  - PreToolUse (Task/Agent); (a) enforces background-by-default on both `Task` and `Agent`
  with an asymmetric rule - `Task` denies unless `run_in_background: true`; `Agent` denies only
  an explicit `run_in_background: false` (absent allows, since Agent backgrounds by default);
  (b) sentinel suppression: denies Task/Agent spawns and `oh-my-claudecode:*` Skill calls
  when `.agentic/teamrun/.active` is live. Foreground-exempt agents (wrap-ticket) bypass both.
- [`enforce-orchestrator-singularity.py`](../hooks/enforce-orchestrator-singularity.py)
  - PreToolUse; denies any `Task` spawn issued from a subagent context; disable via
  `AE_SINGULARITY_GUARD_DISABLE=1`.
- [`enforce-no-abdication.py`](../hooks/enforce-no-abdication.py) - Stop hook;
  detects four shapes in the final assistant message - a permission-seeking interrogative,
  a surface-and-proceed default announced and then not acted on, a prose co-equal
  ballot in an `## Operator decisions` block, or an item there without a
  `[stop: <label> - <reason>]` tag - and blocks the stop, injecting a
  directive; requires `abdication_guard_enabled: true` in `.agentic/config.json`
  (absent/malformed config = guard does not run; the shipped template and
  `/ds-init-project` set it); set to `false` to opt out once enabled;
  disable via `AE_ABDICATION_GUARD_DISABLE=1`.
- [`enforce-turn-shape.py`](../hooks/enforce-turn-shape.py) - Stop hook;
  checks the conductor's final turn against the fixed-shape/warranted-turn
  rule. As of DS-156 this is NOT uniformly advisory: `_execution_prose_flag`
  (a non-Answer turn's structural shape) is BLOCKING and can block the stop,
  injecting a directive to reshape the turn; `_decision_item_sprawl_flag`
  (operator-decisions per-item shape) remains advisory-only and only logs a
  finding. As of DS-ANSWERFIRST the zero-warrant
  status-only check (`_status_only_flag`) is RESTORED to this hook and
  BLOCKING, firing only when all three of: zero warrants, the turn
  is not the first assistant turn following a genuine operator message
  (so it follows a tool result, a background task-notification, or the
  conductor's own prior turn - a transcript-POSITION predicate, not a
  test of the operator's grammar or message length), and the message is
  not answer-shaped prose. The same ticket added `SLOT_LINE_MAX_COUNT` (3), a
  blocking count and duplicate-label bound on the general branch's status
  slot lines; the sole-stoppage branch's `Waiting:` count stays unbounded.
  Two prior checks remain retired from this hook: the
  answer relevance check (`_answer_relevance_flag`,
  opening-preamble/closing-recap) and the whole-message turn-volume check
  (`_turn_charge`/`_volume_flag`). Their always-loaded carrier is the kernel
  paragraph in `content/sections/02-delegation.md`, which reaches every
  harness - NOT the `dinostack` Claude Code output style
  (`content/output-styles/dinostack.md`), which `.claude/install.sh`
  installs but never selects, so it was injected nowhere on any machine
  whose operator had not chosen it via `/config`. `ds-doctor` now WARNs on
  that state and will never write `outputStyle` for you. That style stays a
  real secondary carrier once selected, and additionally carries two
  rules with no prior hook-mechanized form: self-narrating candor, and
  editorial addenda (the ban on any conductor-selected item that carries none
  of the four turn warrants, in any position in the turn and whether or not it
  is bundled - a labelled package of such observations is the canonical form,
  not the boundary). See
  `content/references/conductor-turn-format.md` for the full contract.
  Controlled by
  `turn_shape_guard_enabled` in `.agentic/config.json`, default `true`
  (absent key resolves to on - the inverse of the abdication guard's
  fail-open-to-inactive default; the risk profile is now closer to
  symmetric with the abdication guard than before DS-156, since the
  structural check can block); set to `false` to opt out of both; disable
  per-session via `AE_TURN_SHAPE_GUARD_DISABLE=1`. Unlike its
  sibling enforcers, its `~/.claude/settings.json` registration is **guarded**
  (`test -f ... && python3 ... || exit 0`), so a reverted PR removing the
  script cannot leave a dangling blocking Stop entry.
- [`enforce-worktree-read.py`](../hooks/enforce-worktree-read.py)
  - PreToolUse (Read); denies a worktree-isolated subagent's `Read` when the
  target resolves inside the primary checkout instead of the agent's own
  worktree; never fires on a conductor (main-session) read; disable via
  `AE_WORKTREE_READ_GUARD_DISABLE=1`.
- [`enforce-worktree-write.py`](../hooks/enforce-worktree-write.py)
  - PreToolUse (Write/Edit/MultiEdit); write-side companion to
  `enforce-worktree-read.py` - denies a worktree-isolated subagent's
  Write/Edit/MultiEdit when the target resolves inside the primary checkout
  instead of the agent's own worktree; never fires on a conductor
  (main-session) write under that rule. It also limits a `cross-repo-engineer`
  to the worktree reserved for it with `ds-worker prepare`, and denies every
  other caller, the conductor included, inside a reserved worktree; disable via
  `AE_WORKTREE_WRITE_GUARD_DISABLE=1`.
- [`enforce-worktree-isolation-spawn.py`](../hooks/enforce-worktree-isolation-spawn.py)
  - PreToolUse (Task/Agent; enforcement scoped to "Agent"); denies an `Agent` spawn of `engineer`, `qa-engineer`,
  or `release-orchestrator` when `tool_input.isolation` is not exactly the
  string `"worktree"`, including when the key is entirely absent; `Task`
  spawns are not enforced (no real-payload capture exists proving `Task`
  omits `isolation` the same way `Agent` does). It also denies a
  `cross-repo-engineer` launch without a valid `ds-worker` reservation, and links
  the launched worker to it on PostToolUse (Agent); disable via
  `AE_WORKTREE_ISOLATION_GUARD_DISABLE=1`.
- [`enforce-guarded-rm.py`](../hooks/enforce-guarded-rm.py)
  - PreToolUse (Bash); denies an `rm` command whose operand expands an
  unguarded shell variable (`rm $B/$s/x`), which otherwise makes Claude Code
  stop the operator with an approval dialog; the deny reason names the
  `${VAR:?}` rewrite, so the agent fixes the command itself; applies to the
  main session and subagents; fails open on anything it cannot parse;
  disable via `AE_RM_GUARD_DISABLE=1`, set before the session starts.
- [`deny-removed-worktree-resume.py`](../hooks/deny-removed-worktree-resume.py)
  - PreToolUse (SendMessage); refuses a message that would resume a finished
  agent whose isolation folder is gone or being deleted, because the agent
  could then work in your own checkout. The sender is told to start a new
  agent instead. After an agent finishes without changes, messages to it can
  be refused for up to 5 minutes even if its folder stays. Each refusal is
  logged without the message text; fails open on any error, including
  when it cannot read that agent's metadata;
  disable via `AE_RESUME_GUARD_DISABLE=1`, set before the session starts.
- [`deny-subagent-bash-prompt.py`](../hooks/deny-subagent-bash-prompt.py)
  - PermissionRequest (all tools); runs when Claude Code is about to ask you
  something, and never approves anything. In `bypassPermissions` mode it
  refuses some Bash and Monitor shell commands and tells the agent to fix only
  their syntax:
    - Subagent: every such command. An agent that cannot fix the syntax returns
      blocked. You can no longer approve these by hand, including ones matched
      by your own `ask` rules.
    - Main session: only a command that uses a zsh-only expansion, such as
      `${(f)x}`, or deletes through a variable, loop or glob, such as
      `rmdir "$A/$b"`. The dialog may flash for a moment (12 to 79 ms when
      measured) before the hook removes it; it needs no answer. You can no
      longer approve these forms by hand, even after asking for that exact
      command. A plain dangerous deletion still
      asks you, and so does any command that contains the first word of one of
      your shell `ask` rules. The hook reads those rules from the user,
      project and managed settings files. It cannot see rules from
      `--settings`, from server-managed or MDM settings, or added for one
      session only, or another hook that answers `ask`. A command that only
      one of these would stop may be refused. The
      agent is told to keep its programs, so the fixed command should still
      ask you, but the hook cannot enforce that.
    - Every other prompt still reaches you and adds one row, without the
      command, to `.agentic/.enforcement-fires.jsonl` with `decision` set to
      `prompt`. A folder without `.agentic/` gets none; its rows, refusals
      included, go to `~/.agentic/.enforcement-fires.jsonl`. A `prompt` row
      holds time, session, agent if any, tool, permission mode and the likely
      cause. Claude Code does not
      send a cause, so it is inferred for shell commands in
      `bypassPermissions` mode and otherwise reads
      `not stated by Claude Code`.
    - Disable both parts via `AE_SUBAGENT_PROMPT_GUARD_DISABLE=1`, set before
      the session starts.
- [`reap-agent-browsers.py`](../hooks/reap-agent-browsers.py)
  - SubagentStop and SessionEnd, never Stop; never blocks. Runs
  `agent-browser close --session <name>` only for a session whose live daemon
  started during an `open` in the ending agent's own transcript (within 2 s
  of that command's run, which is capped at the Bash tool's 600 s limit when
  the command never returned), and SIGTERMs only an orphaned Chrome on a
  temporary agent-browser or Playwright profile, or an orphaned headless
  process on a temporary profile whose name starts with an entry in the
  project's `browser_profile_markers`. The operator's own Chrome is
  never matched. Another agent's browser can be closed only if that agent
  started a daemon under the same session name inside such a window - in
  practice, within 600 s of an `open` whose agent was killed mid-command.
  Logs every run to
  `~/.agentic/browser-reaper.log`; disable via `AE_BROWSER_REAPER_DISABLE=1`.
- [`session-start-memory.py`](../hooks/session-start-memory.py)
  - SessionStart; never blocks and writes nothing. Reads root `CLAUDE.md`
  and `MEMORY.md` and, only when root `CLAUDE.md` carries the line
  `<!-- dinostack:memory-main-only -->`, adds `MEMORY.md` (or its head plus
  a directive to Read the rest in full when small, else grep on demand) to the
  main session's context. Prints nothing when the payload has a non-empty
  `agent_id` (a subagent compacting), and `{}` otherwise, including when any
  `CLAUDE.md` still imports `MEMORY.md`.
- [`compact-skill-reload.py`](../hooks/compact-skill-reload.py)
  - Runs after a compaction (Claude Code and Codex SessionStart with source
  `compact`, Pi `session_compact`) and on PreToolUse (Claude Code and Codex).
  After a compaction in an active project, tells the main
  session to reload the DinoStack skill. On Claude Code and Codex it also
  includes the matching [task checkpoint](codex-continuation.md#task-recovery-after-compaction)
  if available, writes an empty marker `~/.agentic/compact-reload/<session_id>` and denies
  the main session's first tool call that is not the skill load, once; agent
  launches are never denied. A marker older than an hour is ignored and
  removed; markers older than 7 days are pruned. Silent in
  subagents, in inactive projects, with `AE_COMPACT_RELOAD_DISABLE=1` and on
  any error.
- [`cache-keepalive.py`](../hooks/cache-keepalive.py)
  - UserPromptSubmit; never writes. In an attended conductor session it asks
  the model to create one session-only 20-minute cron that keeps the prompt
  cache warm, and gates every fire: ping, block before any request, let the
  model delete its own cron, or (after 2h idle with nothing in flight) start
  the in-session wrap, which writes only under the project's `.agentic/`,
  deletes the cron and leaves the session open for the operator to exit. Default off;
  enable with `cache_keepalive: true`; `AE_CACHE_KEEPALIVE_DISABLE=1` disables it even then. See
  [configuration-reference.md](configuration-reference.md#cache-keepalive).
- [`pre-commit`](../hooks/pre-commit) - rebuilds adapter outputs when `content/`
  changes and stamps the docs hub date.

Two caveats that matter for safety:

- **All hooks fail open.** On a parse or logic error they exit without
  blocking, degrading to no-enforcement rather than bricking the session. They
  are also Claude Code specific; other adapters rely on the prose rules.
- **`pre-commit` is skipped inside worktrees** (it detects the worktree git dir
  and exits early) and is a build/reminder hook, not a fail-closed security
  validator. Do not rely on it to catch anything before a commit in a worktree.

## Worktree isolation

Every implementer spawn (`engineer`, `qa-engineer`, `release-orchestrator`) runs
in an isolated git worktree branched from `main`
([content/sections/11-worktree-lifecycle.md](../content/sections/11-worktree-lifecycle.md)).
This keeps the conductor's untracked scaffolding out of Worker commits and stops
parallel Workers from contaminating one shared tree. It scopes **git state**,
and, as of `enforce-worktree-read.py`/`enforce-worktree-write.py`, a subagent's
`Read` and `Write`/`Edit`/`MultiEdit` calls - it does not isolate any other
host filesystem access (e.g. Bash) or the network. Leave isolation on; it is
mandatory in the methodology for the three roles that edit shippable files, with
no in-place exception. Document work uses none of them. On Claude Code, the mandate
itself is mechanically backstopped at the spawn call by
`enforce-worktree-isolation-spawn.py` (see §Hooks above), which denies a
non-isolated `Agent` spawn of the three mandated roles outright; other
adapters rely on the prose rule alone.

A `cross-repo-engineer` works in a worktree of another repository, reserved with
`ds-worker prepare` after you approve that repository. On Claude Code, Codex
and OpenCode its file tools are refused everywhere else; other harnesses, omp
and Hermes included, get the instructions without enforcement. Its shell commands are not checked, so treat
the limit as protection against mistakes, not against a hostile worker. If a
Claude Code or Codex hook is killed at its time limit, the call goes ahead. On
OpenCode a plugin that fails to load leaves the session unguarded, and
`ds-worker prepare` refuses there. Details:
[subagent-protocol.md](../content/references/subagent-protocol.md), "Worker in
another repository".

## Risk profiles

The methodology supports three risk profiles that move the line between Low
(no Skeptic; every shippable edit goes to one engineer) and Elevated
(Worker plus Skeptic). Set the profile in
`~/.claude/agentic-engineering.json` or per-project via an
`agentic-engineering-profile:` marker in `AGENTS.md`
([content/sections/04-risk-classification.md](../content/sections/04-risk-classification.md)):

- **`relaxed`** - more work treated as Low; minimal Skeptic overhead. For rapid
  iteration on well-understood code you trust.
- **`default`** - single-file locally-scoped behavioral edits and small
  single-concern code changes (one source file plus tests/docs, under 100
  changed lines; moving or exporting an unchanged helper within its package
  is not a second source file) are Low; everything else Elevated.
- **`strict`** - more work treated as Elevated; broad Skeptic coverage. For when
  correctness matters more than speed.

Under `default` and `relaxed`, Elevated work that touches no risk surface (no
Mandatory Tier-3 category, no public-API change, not a rework ticket) takes the single-review route:
one engineer, then one Skeptic pass whose findings are fixed once. `strict`
removes that route.

A stricter profile means more independent review before changes are accepted. On
sensitive or shared repos, prefer `strict`.

## Risk profiles and recommended configs

| Context | defaultMode | Deny-list | Risk profile | Notes |
|---|---|---|---|---|
| **Solo / trusted repo** | `bypassPermissions` | Enabled (8 rules) | `default` or `relaxed` | Smooth agent flow; deny-list is your rail. |
| **Shared / sensitive repo** | `bypassPermissions` | Enabled (8 rules), plus your own custom deny rules | `strict` | Maximize independent Skeptic review; keep credentials least-privilege ([secrets-and-permissions.md](secrets-and-permissions.md)). |
| **CI / headless** | Per-prompt or restricted | Enabled (8 rules) | `strict` | No TTY for confirmation prompts; do not run unattended sessions with broad write access to production state. Use short-lived scoped tokens. |

These are starting points, not guarantees. Whatever the context, review
irreversible and shared-state operations before they land - see the run-safely
checklist in [SAFETY.md](../SAFETY.md).

## Controlling token spend (right-sizing review)

The dominant driver of token cost is the Elevated classification. Nearly every
code edit with behavioral effect, new file, multi-file change, and config change
trips Elevated. Each Elevated task fans out to a Worker + Skeptic (and often an
architect, orchestration-planner, and QA engineer too), each re-reading context.
Small tasks pay the full pipeline.

The **risk profile** is the primary lever for cutting that cost. Moving from
`strict` or `default` toward `relaxed` reclassifies more small work as Low, which removes the Skeptic and most of
the pipeline: a Low shippable edit gets one worktree-isolated engineer and no
architect or Skeptic. Non-rework Elevated work that touches no risk surface skips the architect and
gets one Skeptic pass. See the [Risk profiles](#risk-profiles) section above for
the full list of which signals shift at each level.

### Tradeoff

Use `relaxed` for solo work and trusted-repo iteration to reduce
token spend; accept that small behavioral edits skip independent Skeptic review.
Keep `default` or `strict` where a mistake costs time or data - shared repos,
security-sensitive paths, or any work that is hard to revert. The
[recommended configs table](#risk-profiles-and-recommended-configs) maps
common contexts to sensible starting points.
