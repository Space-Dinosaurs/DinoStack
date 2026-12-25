<!--
Purpose: Operator-facing guide to .agentic/events.jsonl - the structured
         event log that records orchestration boundaries. Covers the base
         schema, main event types, who writes what, and how ds-cost and
         the ds-eval [steps] section consume the data. Complements docs/identity-telemetry.md (which
         covers identity setup, not the event data model).

Public API: Operator-facing prose. Entry point for operators who want to
            understand what is being logged, consume the log themselves,
            or troubleshoot ds-cost output.
            The full V1 event-type schemas live in
            content/references/events-log.md.

Upstream deps: content/sections/09-events-log.md (writer scope and base
               schema); content/references/events-log.md (full V1 schemas,
               per-developer session log, append discipline, PII boundary).

See also: docs/identity-telemetry.md (identity setup and ds-cost
          team rollup).

Downstream consumers: docs site root index.

Failure modes: Stale if new event types are added, field names change, or
               the per-developer session log schema changes. Update alongside
               content/references/events-log.md.

Performance: Standard.
-->

# Events log telemetry

`.agentic/events.jsonl` is a per-project structured log of orchestration
boundaries. It is optional, gitignored, and written locally - no data leaves
the machine. `ds-cost` reads it to produce token and wall-time reports.

For identity setup (registering a developer handle so sessions are attributed
correctly), see [docs/identity-telemetry.md](identity-telemetry.md).

## Base schema

Each line is one JSON object:

```json
{
  "ts":      "2026-05-28T12:00:00Z",
  "phase":   "worker-spawn",
  "event":   "spawn_start",
  "agent":   "engineer",
  "task_id": "task-001",
  "data":    { ... }
}
```

| Field | Required | Notes |
|---|---|---|
| `ts` | yes | ISO8601 UTC timestamp |
| `phase` | yes | Orchestration phase label (e.g. `worker-spawn`, `session_end`) |
| `event` | yes | Event type (see below) |
| `agent` | - | Spawned agent name; `null` when not agent-scoped |
| `task_id` | - | Correlation id for multi-unit plans; matches `.agentic/tasks.jsonl`; `null` otherwise |
| `data` | - | Free-form object with event-specific fields |

## Who writes what

**The conductor** is the primary writer. It appends one line at each
orchestration boundary: worker spawn, worker return, Skeptic finding/sign-off,
QA result, /ds-wrap completion, finding fix.

**The Stop hook** (`hooks/stop-context.js`) reads `events.jsonl` on every
TURN but no longer appends to it; it writes session totals only to the
per-developer session log (see `session_total` below).

Three hooks do append: `hooks/pre-tool-use-spawn-emit.js`
(`PreToolUse(Task/Agent)`) appends a hook-emitted `spawn_start` mid-turn on
every subagent spawn, and `hooks/subagent-stop-spawn-emit.js` (`SubagentStop`,
DS-160) appends a hook-emitted `spawn_complete` whenever a subagent finishes -
both fire while the conductor's turn is still in progress. The third,
`hooks/conductor-overreach-nudge.js` (a Stop hook), appends a
`conductor_overreach` event, but only when its `ratio_trigger` condition
fires - see below. It also guards against re-firing when the harness
re-invokes Stop after its own `additionalContext` (see below).

The `/ds-implement-ticket` helpers `bin/ds-ticket-ci`, `bin/ds-ticket-commit`
and `bin/ds-ticket-finish` append one `step_outcome` event on every exit,
written to the primary checkout's `events.jsonl` even when run from a linked
worktree (see below).

Subagent agents never emit events themselves; hooks firing on their spawns
and completions do.

## Event types

### spawn_start

Emitted immediately before an `Agent` tool call for engineer, skeptic, or
qa-engineer.

Key `data` fields: `tier`, `tool_use_id`, `agent_id` (null at emission;
Claude Code assigns it after the spawn returns), `session_uuid`.

The hook-emitted variant (`hooks/pre-tool-use-spawn-emit.js`,
`data.source:"hook"`) additionally carries `agentic_root_drift_levels`
(int) and `agentic_root_found_git` (boolean) - diagnostics from
`hooks/lib/repo-root.js`'s `resolveAgenticCwdWithDiagnostics`, which
anchors the `.agentic/` write to the repo root instead of the raw payload
`cwd` (DS-171). `found_git_ancestor:false` means no `.git` ancestor was
found and the write fell back to the payload cwd unchanged. It also
carries `requested_tier`: the spawn prompt's first line-anchored
`Tier: <N>` declaration (N 1-4; prose such as `Tier: 3 or above` does not
count), else the tier of `tool_input.model` (haiku 1, sonnet 2, opus 3,
fable 4), else the tier of the spawned agent's frontmatter `model:` default
(the agent whose frontmatter `name:` is the `subagent_type`, searched
recursively in each `.claude/agents/` from the payload `cwd` up to the
repo root, closest first, then the harness config dir's `agents/`;
managed, `--agents`, plugin and `--add-dir` agents are not read), else
null.
`requested_tier_source` names which: `prompt`, `model_param`,
`role_default`, or null.

### spawn_complete

Emitted immediately after an `Agent` tool call returns.

Key `data` fields: `tier`, `tool_use_id`, `agent_id`, `model`,
`wall_seconds`, `tokens` (`input`, `output`, `cache_creation`, `cache_read`),
`status`, `session_uuid`.

When `agent == "skeptic"`, additional calibration fields are present:
`findings_count` (`{critical, major, minor}`), `diff_lines`, `signed_off`,
`iteration`.

**DS-178 unit A hook-emitted calibration fields.** The hook-emitted variant
described below additionally resolves `unit_key`/`iteration` (via a
tuid-index lookup), `findings_count`/`signed_off` (parsed from the Skeptic's
sign-off statement), and `diff_lines` (a best-effort `git diff --shortstat`
measurement) - each is present with a real value or absent, sharing a single
`calibration_note` field naming which of the three missed and why. It also
always carries `agent_source` (`"sidecar"`, `"paired_start"`, or
`"unknown"`), recording the provenance of the resolved `agent` label. See
`content/references/events-log.md`'s "Hook-emitted calibration fields
(DS-178 unit A)" bullet for the full per-field miss taxonomy - the summary
above is deliberately partial, per this file's own "Update alongside"
discipline.

**DS-160 hook-emitted variant.** `hooks/subagent-stop-spawn-emit.js`
(`SubagentStop`) also emits a deterministic `spawn_complete` with
`data.source:"hook"`, independent of the conductor-emitted event described
above - both may exist for the same spawn. The hook variant carries
`data.paired_spawn_id`, `data.wall_seconds` (real when paired, `null` if
unmatched or if the paired duration exceeds a 24h sanity ceiling, in which
case `data.suspect` is also `true`), and `data.tokens` (real, summed from
the subagent's own transcript, when it can be found, read, and yields at
least one parsed assistant-with-usage record) OR `data.tokens_note` (a
descriptive reason when it cannot - never a zero-filled stand-in for "we
could not determine this"). The two are mutually exclusive except for one
case: the hook waits up to 1000 ms for the run's final assistant record to
reach the transcript, and a transcript still without it then carries its
partial `tokens` plus `tokens_note: "partial (final assistant record not on
disk after 1000 ms)"`. The Skeptic and QA parses read the SubagentStop
payload's `last_assistant_message`, falling back to the transcript only when
it is absent. It does NOT carry the conductor-side `tier`/`status` fields
above; instead it carries `data.requested_tier` and
`data.requested_tier_source` (from the paired hook `spawn_start`) and
`data.resolved_tier` (the resolved model's tier: haiku 1, sonnet 2, opus 3,
fable 4), each null when unknown. A `spawn_complete` paired to a
`spawn_start` written before `requested_tier_source` existed carries
`requested_tier` with `requested_tier_source` null (source unknown), so a
null source does not always mean no tier was requested. For an agent with an
isolation folder it also carries `data.worktree` (`path`, `branch`, `head`,
`unchanged`), the folder's state when the agent finished. See
[content/references/events-log.md](../content/references/events-log.md) for
the full schema and how consumers avoid double-counting the two variants.

### session_total

No longer written to `events.jsonl`. The Stop hook (and the OpenCode
plugin on `/ds-wrap`) used to append one, and it printed a zero aggregate
whenever no spawn rows existed. Historical rows stay in old logs and
readers ignore them.

Session totals now live only in `.agentic/session-log/<developer_id>.jsonl`
(event name still `session_total`), for team rollup via `ds-cost team`,
written by `bin/ds-identity write-hook`. `write-hook` performs its own
repo-root resolution and skips the write entirely when neither a `.git`
ancestor nor an `.agentic/` directory already present at the cwd itself is
found (DS-171 round-3 rework: the `.agentic/`-marker fallback previously
walked upward from cwd and could resolve to the always-present global
`~/.agentic/` store, silently poisoning it - it never climbs past the
starting cwd now), so an existing session-log line does correctly imply
resolution succeeded.

### meta_review_complete

Emitted when a sampled meta-Skeptic returns a divergence report.
`agent == "skeptic-meta"`.

Key `data` fields: `original_task_id`, `divergence` (`{critical_missed,
major_missed, minor_missed}`), `agreement`, `session_uuid`.

### tool_failure_workaround

Emitted when the conductor resolves a tool or command failure via retry or
workaround.

Key `data` fields: `tool` (tool or command name - no args, no secrets),
`domain_tag` (short domain label), `note` (one sentence describing the
workaround - no file contents, no output, no secrets), `session_uuid`.

This feeds the skill-candidate detection system. See
[docs/skill-candidates.md](skill-candidates.md).

### tracker_writeback

Emitted by the conductor at the W1 (Phase 1, In Progress) tracker-writeback
call site in `content/commands/ds-implement-ticket.md`, one event per W1 gate
evaluation the conductor actually reaches. It does NOT detect, and nothing
currently emits a signal for, the case where the conductor never reaches the
W1 prose at all.

Key `data` fields: `site` (currently always `"W1"`), `outcome`
(`"skipped"` | `"dispatched"` | `"dispatch_failed"`), `reason` (populated
only when `outcome == "skipped"`; one of `tracker_none`, `ticket_id_format`,
`prefix_mismatch`, `fetch_failed` - `null` for `dispatched`/`dispatch_failed`),
and `target_state`. Does not carry `session_uuid` - this is a boundary event,
not a spawn-bracketing one.

### conductor_overreach

Emitted by the registered Stop hook `hooks/conductor-overreach-nudge.js`
when the conductor made more than the configured
`conductor_overreach_threshold` (default 12; config-reversible
via `.agentic/config.json`) investigation-shaped tool calls
(`Read`/`Grep`/`Glob`, plus read-shaped `Bash`) with zero subagent spawns,
cumulatively across the ENTIRE session transcript - not a per-turn count.
Since `ratio_trigger` requires zero spawns for the whole transcript, a
session that spawns even once can never trigger for the rest of that
session. The transcript is read from `payload.transcript_path` (the real
Stop payload shape is `{session_id, transcript_path, cwd, hook_event_name,
stop_hook_active}` - there is no `transcript` array field on the live
payload), parsed as JSONL with a size ceiling and malformed-line tolerance,
after subtracting a mandated-preflight whitelist (including a post-spawn
spot-check window bound specifically to an Agent-tool spawn's own
`tool_result` - any other tool's result must not open or extend it).

**Re-entry guard (two layers).** The hook's exit code is always 0, but that
does not mean it never affects the stop: the Claude Code harness surfaces a
Stop hook's `additionalContext` as "Stop hook feedback" and continues the
turn instead of letting it end. Since `ratio_trigger` is computed
cumulatively over the whole transcript, it is monotonic - only a spawn can
clear it, and that clears it permanently for the rest of the session - so
an unguarded advisory would refire on every subsequent Stop call for the
rest of the session, re-entrant or not. Layer 1: the hook exits 0
immediately - before computing overreach or appending the event - whenever
`payload.stop_hook_active === true`. Layer 2: a once-per-session sentinel
file (`.agentic/.conductor-overreach-fired-<session_id>`) backstops Claude
Code bug #54360, under which `stop_hook_active` can fail to propagate when
a UserPromptSubmit hook interleaves system reminders. The sentinel is
written before anything is emitted, and needs no reset (unlike the
cap-2/reset-on-user-turn pattern used by the sibling `hooks/lib/loop_guard.py`
Python hooks), since a genuine new user turn cannot make the monotonic
trigger any less true. A missing `session_id`, or a failed sentinel write,
also results in no emission - fail toward silence. On a successful write,
a best-effort sweep also deletes `.conductor-overreach-fired-*` entries
older than a 7-day retention window - never any other file in `.agentic/` -
so the sentinel population stays bounded instead of accumulating one
zero-byte file per session forever; a prune failure never affects whether
the current advisory fires.

**Calibration.** `bin/ds-measure-conductor-tool-calls` measures this exact
cumulative whole-transcript statistic (not a per-turn or run-length proxy)
against real session transcripts. The default of 12 is a provisional floor
used when the zero-spawn sample (the only sessions where `ratio_trigger`
can ever fire) is thin - re-run the calibrator on a larger sample before
trusting the default in a new environment.

Key `data` fields: `source` (always `"hook"`), `session_uuid`,
`conductor_tool_calls`, `live_or_completed_spawns` (always `0` when this
event fires), `ratio_trigger` (always `true` when this event fires),
`whitelisted_reads_excluded`, `transcript_note` (string or `null` - mirrors
`spawn_complete`'s `tokens_note`; always `null` on an event that actually
fires, since `ratio_trigger` requires a successfully-read transcript;
reserved so the detector's return shape never conflates "transcript
unavailable" with "genuinely zero calls").

**Non-redundancy.** `spawn_start`/`spawn_complete` fire only when a spawn
happens and carry no denominator for a spawn-free session;
`conductor_overreach` is the only event type carrying conductor tool-call
volume for a session with zero spawns. `ds-cost session`/`ds-cost project`
render a trended (by ISO week) rollup line of `ratio_trigger:true` counts
when present.

**Telemetry trend discontinuity.** Before the Layer 2 sentinel, a single
looping session could contribute many `ratio_trigger:true` events to one
ISO week (one per re-entrant Stop call). After it, a session contributes at
most one. A week's count in the rollup is therefore a session count, not a
fire count, and weeks either side of this change are not directly
comparable.

### step_outcome

Appended through `bin/ds-emit` by `bin/ds-ticket-ci` (Phase 10),
`bin/ds-ticket-commit` (Phase 8) and `bin/ds-ticket-finish` (`ledger` and
`merge`), once on every exit, to the primary checkout's `.agentic/events.jsonl`
(`scripts/lib/step-outcome.sh`). `agent: null`; `task_id` is the ticket or
`null`.

Key `data` fields: `step` (a step id), `outcome`, `helper` (the script name),
and, when known, `pr` (number) and `branch`. Each helper's manifest header
defines its step and its closed `outcome` enum; they are not restated here.

**Read by `[steps]`.** `bin/ds-eval` and `bin/ds-evaluate` (via
`bin/_eval.py`) count fires and outcomes per step id from `step_outcome`
rows, the W1 and Phase 11e writeback rows, and ticket-ledger fields. Step
ids come from the existing command and section headings; the rules live in
the module header of `bin/_steps.py`. A step's 0 is real only when its own
source wrote rows in the window; otherwise it reads ABSENT.

## ds-cost

`ds-cost` reads `events.jsonl` and the per-developer session logs to
produce token and wall-time reports.

```bash
ds-cost            # current session summary
ds-cost team       # per-developer rollup across all committed session logs
```

Session logs at `.agentic/session-log/<developer_id>.jsonl` are committed to
git via `/ds-implement-ticket` Phase 8 (when `commit_telemetry: true` and
identity is confirmed). `ds-cost team` therefore reflects sessions from
all developers whose telemetry has landed on the branch via pull after merge.
Session logs written before 2026-08-08 hold one cumulative row per turn;
since then `bin/ds-identity` upserts one row per `session_uuid`.
`ds-cost team`/`operator` and `ds-change-delta` count each `session_uuid`
once, using its latest row (greatest `ts`). A session whose rows carry more
than one `project_slug` is credited by `ds-cost operator` only to its latest
row's project.

## Practical notes

**Append discipline.** No fsync, no lock file. Multiple writers append
(conductor, the two spawn-telemetry hooks, the
conductor-overreach Stop hook, and the `bin/ds-ticket-*` helpers, all noted
above) via `appendFileSync`/`>>`,
each an `O_APPEND` write, so lines never interleave mid-write; no
cross-writer locking is needed.

**Retention.** Not auto-rotated. Manual `mv events.jsonl events-prev.jsonl`
if the file grows past concern. Roughly 50 KB per active session.

**PII boundary.** Only structured fields are written. Excluded: prompt
content, file paths in tool I/O, user messages, finding text, task
descriptions, commit messages, environment variable values.

**No events.jsonl.** `/ds-wrap` works normally on projects with no events log.
The log is supplementary signal for the session skeleton, not required.

## Related references

- `content/references/events-log.md` - full V1 event-type schemas with
  field-level `data` shapes, session-log schema, append discipline,
  atomicity, retention, and PII boundary
- `content/sections/09-events-log.md` - writer scope and base schema
  (the section that events-log.md expands)
- `docs/identity-telemetry.md` - identity setup and ds-cost team
  rollup (the prerequisite for attributed session logs)
- `docs/skill-candidates.md` - how tool_failure_workaround events feed
  the skill-candidate detection system
