# hooks/

Lifecycle hooks and helpers enforce methodology rules, deliver guidance and
record telemetry. The table below lists 36 scripts across adapters, including
25 Python scripts (16 PreToolUse/Stop enforcers), 7 Node lifecycle handlers
and 4 Bash helpers.
`pre-commit` is also present but is a git hook, not a Claude Code lifecycle
hook, and is out of scope for this table. `lib/` holds shared utilities;
the repo-root resolver trio specifically (`lib/repo_root.py`/
`lib/repo-root.js`/`lib/repo-root.sh`, added by DS-171) is consumed by 17 JS
files, 5 Python hooks, 3 Bash hooks, and 6 `bin/` scripts respectively - see
the `lib/` table below for the three new rows and their exact consumer
lists. Other `lib/` modules have their own, different consumer counts
(round-3 rework, Major 5: this previously said "the JS hooks and one bin
script", stale since the trio was added; round-4 rework, Minor 1: the
"5/1/6" figures scoped this sentence to the trio only, since the same
sentence used to read as a `lib/`-wide claim and contradicted
`lib/enforcement_log.py`'s own row, which is consumed by all sixteen
enforce-*.py hooks, not five; DS-176 round-2 rework: bumped 7 JS -> 10 JS
and 1 Bash -> 3 Bash for the 3 new adapter hook consumers added by
DS-176's stop-context and session-start ports; this trio's 7/5/1/6 counts
have now drifted twice (once before this rework, once during it) with no
mechanical gate catching either. `_ENFORCER_SUBCOUNT_SITES` in
`bin/tests/test_tracker_writeback_ranking_spec.py` explicitly excludes
this trio by name ("a DIFFERENT fact about a different module... are
deliberately not derived here") because it derives its counts from a
uniform `hooks/enforce-*.py` glob, whereas this trio's consumers are
scattered across `hooks/`, `bin/`, and per-adapter directories with no
single glob or `require`/`source`/`import` discovery helper today - adding
one is a real, separate unit of work, not a cheap extension of the
existing sweep. Deferred, not silently dropped: counts corrected by hand
in this rework, mechanical enforcement left as a named gap). Each script
ships with a
header docstring (Purpose / Public API / Upstream deps / Downstream
consumers / Failure modes); read the script for full detail. This file is the
module-group map.

## Entry points

| Script | Lang | Hook event | One-line role |
|---|---|---|---|
| `cache-keepalive.py` | Python | UserPromptSubmit (attended main session only) | Opt-in (default off) prompt-cache keepalive for idle conductor sessions (`subagents/` dir beside the transcript) in projects the activation preflight resolves to active (`bin/ds-status`, loaded from `repo_dir`). On a genuine prompt it injects a note asking the model to create one session-only 20-minute cron (`CRON_EXPR`) that re-submits `PING_PROMPT` (which asks for nothing without a note on the same turn, so a blocked fire left in context is inert; an unanswered create note is repeated on later turns, up to `MAX_CREATE_NOTES`); on each fire it emits `GATE_NOTE` with a one-line reply the model echoes in place of `ok` (ping, 1 request), a wrap note (idle 2h, nothing in flight, permission mode `auto` or `bypassPermissions` per `WRAP_PERMISSION_MODES`: the in-session wrap in `content/commands/ds-wrap-deferred.md`, written through `bin/ds-keepalive-wrap`, which deletes the cron and leaves the session open for the operator to `/exit`), a release note naming the live job ids (the model deletes the cron: ineligible, cost-capped, or idle 2h in any other permission mode; if that delete is ignored, later fires in the same idle stretch are blocked), or `{"continue": false, "suppressOutput": true}` (block, 0 requests, 2 terminal lines). Logic in `lib/cache_keepalive.py`; never writes. On only with `cache_keepalive: true`; `AE_CACHE_KEEPALIVE_DISABLE=1` turns it off even then. Catch, retirement and measurements in its module docstring. |
| `codex_continuation.py` | Python | UserPromptSubmit and Stop | Handle manual refresh before guard configuration and state access. Combine selective guidance changes with normal prompt output. Record Codex continuation evidence and request at most one retry for unfinished authorized work. |
| `compact-skill-reload.py` | Python | SessionStart matcher `compact` (Claude Code, Codex); PreToolUse `*` (Claude Code, behind a POSIX sh marker fast-path) and PreToolUse with no matcher (Codex); Pi `session_compact` via `.pi/extensions/dinostack/compact-reload.js` | After a compaction in an active project, tell the main session to reload the DinoStack skill (Claude: invoke the `dinostack` skill; Codex and Pi: read the installed `SKILL.md`). On Claude Code and Codex it also writes an empty marker `~/.agentic/compact-reload/<session_id>` (ignored after an hour, pruned after 7 days) and denies the session's first tool call that is not the skill load, once, logging the deny via `lib/enforcement_log.py`. Never denies an agent launch, a subagent call, or a Codex `review_only` call. Silent on any other source, in a subagent, in an inactive project, when the skill file is missing, with `AE_COMPACT_RELOAD_DISABLE=1` (set by `bin/ds-team` for its workers), or on any error. Holds the only copy of the reload text. Catch and retirement condition in its module docstring. |
| `conductor-overreach-nudge.js` | Node | Stop | Read the real Stop payload (`session_id`, `transcript_path`, `cwd`, `stop_hook_active`), compute the conductor-vs-subagent tool-call overreach ratio via `lib/overreach-detector.js`, and on `ratio_trigger` append a `conductor_overreach` event to `.agentic/events.jsonl` plus an advisory `additionalContext` line. Not warn-only in effect: a Stop hook's `additionalContext` is surfaced by the harness as feedback that continues the turn, so the monotonic trigger would loop forever without TWO loop-guard layers (mirroring `lib/loop_guard.py`'s two-layer pattern for the sibling Python Stop hooks): Layer 1 exits 0 before computing or appending on a `stop_hook_active` re-entrant call; Layer 2 is a once-per-session sentinel file (`.agentic/.conductor-overreach-fired-<session_id>`, written before emitting) backstopping CC bug #54360, under which Layer 1 can fail to propagate - no reset logic, since the trigger can only ever get less true via a spawn, which clears it permanently. Each successful write also runs a best-effort 7-day-retention prune of `.conductor-overreach-fired-*` entries (never any other `.agentic/` file) so the sentinel population stays bounded rather than accumulating one zero-byte file per session forever. No transcript-content suppression logic by design. |
| `deny-removed-worktree-resume.py` | Python | PreToolUse (SendMessage) | Refuses a message that would resume a finished agent whose isolation folder is gone (`removed`, `missing`) or probably being deleted (`deleting`: its last recorded stop has `worktree.unchanged: true` and is under 5 minutes old), and tells the sender to start a new agent. Reads the agent's `.meta.json` beside the transcript and, for a refusal or a finished agent whose folder exists, the `spawn_complete` rows of `subagent-stop-spawn-emit.js`. It states a branch and commit only when that row recorded them. Fails open, except that a lookup by name skips unreadable metadata files and decides on the rest. Limits: a name shared by a kept and a removed agent is allowed; an agent stopped by hand has no stop row, so a send during its deletion is allowed and no branch is named; if the stop hook's own git calls run out of time, `unchanged` is missing and a send during deletion is allowed; an unchanged agent whose folder stays is refused for up to 5 minutes; typing into an agent's panel probably bypasses the hook. Kill-switch: `AE_RESUME_GUARD_DISABLE=1`, set before the session starts. Catch and retirement condition in its docstring. |
| `deny-subagent-bash-prompt.py` | Python | PermissionRequest (*) | Runs when Claude Code is about to ask the operator. In `bypassPermissions` mode it refuses, with a hint, every subagent shell command (Bash or Monitor), because that prompt would wait with no time limit, and a main-session shell command only when it uses a zsh-only expansion or deletes through a variable, loop or glob in a form shown live to prompt. A main-session payload without `permission_suggestions` is never refused, since it came from the operator's `ask` rule in every probe, nor is a command containing the first word of a shell `ask` rule in the user, project or managed settings files. Never approves. Every other prompt, from any tool and mode, still reaches the operator and leaves one `"prompt"` row (none in headless `claude -p`, which has no operator); denies carry `detail.agent_self_corrects`. Both rows go to `~/.agentic/` when the project has no `.agentic/`, and neither holds the command. A Monitor command arrives as `Monitor` under the `*` matcher but as `Bash` under a `Bash` matcher, so keep both names in the hook. Kill-switch for both parts: `AE_SUBAGENT_PROMPT_GUARD_DISABLE=1`, set before the session starts. Catch and retirement condition in its docstring. |
| `disk-space-warn.sh` | Bash | PostToolUse (`*`) | Advisory, never blocks, never reads stdin: at most once per 30 minutes machine-wide (`~/.agentic/disk-warn.stamp`), runs `df` on the project's volume and, when free space is below `AE_DISK_WARN_FREE_GB` GiB (default 50, `0` off), injects `additionalContext` naming `ds-disk --sweep` and `ds-cleanup-worktrees --dry-run --explain` by absolute path, and logs the fire to `~/.agentic/disk-warn.log`. Catch: on 2026-10-29 `skc-oauth-*` temp dirs filled the disk at about 8 GB/day with no session noticing. Retire when Claude Code ships its own low-disk warning, or when the log shows no fire in 90 days. |
| `enforce-askuserquestion-default.py` | Python | PreToolUse (AskUserQuestion) | Deny co-equal-ballot `AskUserQuestion` calls lacking a `(Recommended)` label. |
| `enforce-background-spawn.py` | Python | PreToolUse (Task/Agent) | (a) Deny `Task` spawns missing `run_in_background: true` (legacy Task tool only - `Agent` uses a separate asymmetric rule: deny only when `run_in_background` is explicitly `False`, since the harness omits the field entirely rather than stripping it when unset); (b) sentinel suppression: deny Task/Agent spawns and OMC Skills when `.agentic/teamrun/.active` is live. Foreground-exempt agents (wrap-ticket) bypass both checks. |
| `enforce-guarded-rm.py` | Python | PreToolUse (Bash) | DS-261: deny an `rm` command whose operand expands an unguarded shell variable (`rm $B/$s/x`, `rm "$f"`), which otherwise makes Claude Code stop the operator with an approval dialog even under bypassPermissions. The deny reason names the `${VAR:?}` rewrite; `${VAR:?}`, `${VAR:-literal}`, `$(...)`, special parameters and literal paths are allowed. Quote-aware lexer, command-position `rm` only; wrapped `rm` (`sudo`, `xargs`), `git rm`, `find -delete`, heredocs and `case` arms are named residuals. Main session and subagents alike. Logs each deny with `detail.agent_self_corrects`, which `/ds-wrap` Part D.5 leaves out of its guardrail-fire tally. Fail-open on any parse or runtime error. Kill-switch: `AE_RM_GUARD_DISABLE=1`, set before the session starts. |
| `enforce-nested-worktree-spawn.py` | Python | PreToolUse (Task/Agent) | DS-190: ADVISORY-ONLY (never denies) - warns once per session when a Task/Agent spawn is issued from a conductor session whose own `cwd` is itself inside a git worktree (`lib/git_worktree.py`'s `is_git_worktree()`) rather than the primary checkout. Never fires on a subagent call (`agent_id` present) or when no `.git` worktree is detected. Fail-open, kill-switch `AE_NESTED_WORKTREE_GUARD_DISABLE=1`. |
| `enforce-no-abdication.py` | Python | Stop (main session only) | Block turns that end with permission-seeking interrogatives, a stalled surface-and-proceed commitment, a prose co-equal ballot (`## Operator decisions` block with 2+ unrecommended items), OR an item there without a `[stop: <label> - <reason>]` tag; inject a two-exit directive (proceed now OR explicitly wait for authorization) for the first two, a revise-now directive for the ballot, and a two-exit directive (decide it now OR keep it with a reasoned tag naming the stop condition that holds) for the untagged item. Logs EVERY verdict path (not only blocks) to `.agentic/.enforcement-fires.jsonl` via `lib/enforcement_log.py`, each row carrying a `detail` object with the gate/classifier state - see the `lib/` table below for why this hook alone takes that posture. |
| `enforce-orchestrator-singularity.py` | Python | PreToolUse (Task/Agent) | Deny subagent spawns issued from inside a subagent context (no nested orchestration). |
| `enforce-planning-artifact-spawn.py` | Python | PreToolUse (Write/Edit) | WARN-ONLY: surface an advisory (never deny) when a `docs/planning/**` write has no architect spawn on record in the last 4h. |
| `enforce-shippable-edit.py` | Python | PreToolUse (Write/Edit/MultiEdit) | Deny a conductor-direct (`agent_id` absent) Write/Edit/MultiEdit against a shippable file inside the repo, per METHODOLOGY.md §Git Workflow's shippable/exempt classifier. Engineer subagent edits (`agent_id` present) always allow. |
| `enforce-skeptic-neutrality.py` | Python | PreToolUse (Task/Agent, `subagent_type == "skeptic"`) | Mechanically enforces exactly two bounded surfaces of Skeptic-brief neutrality at spawn time (`content/references/skeptic-protocol.md` §7 "Neutrality requirement", DS-187 - not the full rule stated there; see §7 "Scope of the ban" - which is itself now the Skeptic-specific instance of the general recipient-neutral rule at `content/references/subagent-protocol.md` §11 "Spawn-brief provenance"). PRIMARY deny surface: `field7_violation()` is a structural conformance check over the Global-context field-7 ("Conductor spawn brief") region - any non-exempt sentence lacking a provenance tag, an attribution marker, or a self-referential ticket mention is denied, regardless of its wording (closes an untagged-claim defect class no phrase-scan can express; two real Skeptic spawns issued during this ticket's own session were independently flagged for exactly this shape). The brief region is NOT scoped by the structural rule (proven: all 10 canonical §8 templates would deny under it, since none carry provenance tags) - it instead keeps a narrow phrase-deny, categories B ("I think/believe/suspect/bet/am confident") and C ("construct/build the case where", "look hard at"), proven zero-collision against all 10 templates. A genuine "Resolved issues preflight" HEADING (line-anchored, mandatory colon) is stripped from the prompt before extraction, and an UNBOLDED, mid-prose quoted mention of another heading phrase inside that block (e.g. a paraphrased historical steer) is never mistaken for the block's real end (round-4 fix - the boundary check now requires the mandatory bold every genuine heading carries); a narrower residual remains when the quote reproduces a heading's exact bolded markdown, which is still lexically indistinguishable from a real heading. Both surfaces share a paragraph-scoped exemption. Missing brief/field-7 markers log a distinct `allow_advisory` coverage-reduced note each, never a deny. Fail-open on any error. Kill-switch `AE_SKEPTIC_NEUTRALITY_GUARD_DISABLE=1`. `content/agents/skeptic.md` Step 3.9 is the control for every steer shape outside these two bounded surfaces; do not cite this row as evidence the brief body is mechanically screened beyond them. |
| `enforce-skeptic-round-cap.py` | Python | PreToolUse (Task/Agent, `subagent_type == "skeptic"`) | Mechanically enforces the Skeptic round-budget policy's round count (content/sections/05-qa-gate.md §Re-route limits): denies a 4th Skeptic round for the same unit (keyed off the stable unit key that must lead the spawn prompt's mandatory "Diff under review" line as `<KEY> | <diff detail>`, never the conductor's own branch - `.agentic/skeptic-round-<unit-key>.json`) unless the operator granted it in the main-session `transcript_path`: a plain reply (whole text "grant" or another `_PLAIN_GRANT_REPLIES` reply, as the first genuine operator turn after a cap deny, on a line whose `sessionId` is the payload's `session_id`) lifts the cap for every unit for the rest of that session up to `_SESSION_GRANT_CEILING` (6) rounds per unit; past 6, each plain reply reopens one more round, and only for a unit whose latest deny for its current round it is the first operator turn after; an operator turn containing the optional `skeptic-grant-<8 hex>` token the deny prints reopens that unit and round only (a genuine operator turn is a human-origin `user` line, a human-origin `queued_command` attachment for a message typed mid-turn, or an origin-less line `lib/loop_guard.py`'s `genuine_user_text` accepts, minus compaction summaries and sidechain lines). A decision written to the state file is ignored. A grant-allowed round whose state write fails is denied, the hook's one fail-closed path (see §Failure-mode discipline). Known limits: a conductor's own headless `claude -p --resume` turn counts as operator input, and a spawn whose "What to review" body is byte-identical to the last allowed round's coalesces onto it without a grant. The hook acts only when the "Diff under review" line is present and recognizable in one of the supported formats (numbered, hyphen/asterisk bullet, bold with or without a bullet, backticked) and carries a single unambiguous value; when it is absent, malformed (e.g. missing the colon, or an empty bolded field with nothing after the closing bold marker), or ambiguous (two differing values in one field), the hook fails open with no state written - it never falls back to a weaker key. A present, unambiguous value with no valid key (no `|`, or a left side that fails the key-shape or file-path check) is denied with a reason naming the key form and the derivation rule in `content/references/skeptic-protocol.md` §Stable unit key contract; that deny writes no round state, only its fire-log line, so the retry with a key is not charged for it. Known residual: `_LOOKS_LIKE_FILE_PATH_RE` only rejects a first path with an extension-shaped suffix, so a first path lacking one (e.g. `LICENSE | a.py`, `.gitignore | a.sh`) is accepted as a key shared with any other unit whose first path is identical. The hook does not enforce Critical-never-ships. A `skeptic_strategy: multi-dimensional` parallel fan-out reviewing the same Worker output coalesces to one charged round via a content fingerprint, not a time window. Before persisting an ALLOW decision, the hook also consults `enforce-skeptic-neutrality.py`'s, `enforce-tier.py`'s, `enforce-background-spawn.py`'s, and `enforce-orchestrator-singularity.py`'s own `would_deny(data)` on the identical payload (importlib by path), but ONLY when that sibling's registration on the Task/Agent PreToolUse matcher is POSITIVELY confirmed against the settings files Claude Code would load (user-level `settings.json` under the resolved harness config dir, plus this unit's own project-level `.claude/settings*.json`) - round-2 rework, closing the inverse defect a registration-blind consultation would have caused (an installed-but-unregistered sibling silently treated as "would deny", under-charging real rounds an unbounded number of times). A spawn a CONSULTED sibling would deny never advances round_count, closing the case where a sibling PreToolUse hook denies a spawn this hook would itself have allowed (`content/references/skeptic-protocol.md` §Round budget and value-per-round gate, item 1). Every uncertain case - registration unconfirmed (no settings file found, unreadable, malformed, or the basename simply absent), or a sibling import/call failure - falls back to this hook's own pre-existing persist behavior (charges the round), never a false deny. Every registered Task/Agent spawn-matcher hook that can deny a skeptic spawn specifically is consulted; `enforce-worktree-isolation-spawn.py` is also registered on that matcher and also deny-capable, but never on a skeptic spawn (its `MANDATED_ROLES` never includes "skeptic"), so it is out of scope for consultation rather than a tracked gap. |
| `enforce-ticket-batching.py` | Python | PreToolUse (`mcp__mcp-atlassian__jira_create_issue`, `mcp__linear__save_issue`, `Bash`) | Enforces the Follow-up Ticket Creation Discipline's operator-confirmation rule (`content/references/delegation-detail.md` §Follow-up Ticket Creation Discipline): the 1st tracker-ticket creation this session allows silently only while the transcript shows no `Agent`/`Task` spawn other than `learnings-agent` or `product-discovery` and no existing-ticket arrival (the Ticket-offer gate's create); every other creation denies unless a one-shot `bin/ds-ticket-grant` grant exists. Classifies a creation across `jira_create_issue` (always), `linear__save_issue` (only when no `id` field - an id-bearing call is an update), and a `Bash` direct-API bypass (a Jira REST POST to `/rest/api/<n>/issue` not followed by `/<key>`, or Linear's `issueCreate` GraphQL mutation name). Session-wide exemption when the transcript carries a `/ds-feedback-triage` command marker. Keyed per `<cwd>/.agentic/.ticket-batch-<session_id>.json`. Fail-open on any error, kill-switch `AE_TICKET_BATCH_GUARD_DISABLE=1`. |
| `enforce-tier.py` | Python | PreToolUse (Task/Agent) | Deny an explicit sub-Tier-3 `model` downgrade on a mandated-Tier-3 review agent (security-auditor always; skeptic when the brief matches a Tier-3 escalation signal); an explicitly chosen Fable id also passes. Escalate-only, fail-open. |
| `enforce-turn-shape.py` | Python | Stop | Four checks with different postures (DS-156; DS-171 retired two, DS-ANSWERFIRST/#870 restored one; the stopped-lane wait check added one): `_execution_prose_flag` (execution-turn structural shape) is BLOCKING and can block the stop; `_status_only_flag` (zero-warrant turns) is BLOCKING again as of #870, gated so it never fires on the first assistant turn after a genuine operator message or on answer-shaped prose, and fail-open on an unreadable transcript or an unavailable loop-guard module; `_decision_item_sprawl_flag` (operator-decisions per-item shape) remains advisory-only and only logs, via `lib/enforcement_log.py`; `_stopped_lane_wait_flag` is BLOCKING on any turn whose unfenced `Waiting:` line names a ds-lane lane whose `run/<name>.meta` status is `blocked` or `done` (lane state read directly from the files in the run dir `bin/ds-lane` resolves, never by running ds-lane; fail-open on any unresolvable dir, missing or unreadable meta, or error). #870 also added `SLOT_LINE_MAX_COUNT` (3), a count/duplicate-label bound on recognized slot lines in `_execution_prose_flag`'s general branch only - the sole-stoppage branch's `Waiting:` count stays unbounded. `_answer_relevance_flag` (answer-turn opening-preamble/closing-recap phrasing) and the turn-charge volume check remain DELETED (DS-171); those rules live in the `dinostack` Claude Code output style (`content/output-styles/dinostack.md`) and, since #870, as prose in the always-loaded kernel paragraph of `content/sections/02-delegation.md`. A two-layer loop guard (`stop_hook_active` silent-exit plus a per-`cwd` counter cap, machinery in `lib/loop_guard.py`) bounds how many times these checks can re-invoke the model on consecutive non-conforming turns - ONE shared counter/cap governs all four, checked once before dispatch. |
| `enforce-worktree-isolation-spawn.py` | Python | PreToolUse (Task/Agent; enforcement scoped to `tool_name == "Agent"` only - `Task` fails open, unproven predicate) | Deny an `Agent`-spawned `engineer`/`qa-engineer`/`release-orchestrator` whose `isolation` is not exactly `"worktree"` (including an absent key), per `content/sections/02-delegation.md`'s no-exception worktree-isolation mandate. Fail-open on every uncertain input, kill-switch `AE_WORKTREE_ISOLATION_GUARD_DISABLE=1` (reinstated - the mandate is absolute but its enforcement mechanism must stay recoverable; see §No gating on inferred session capability). No config-driven exemption list, unlike its worktree-read/write siblings - see the hook's own module docstring "Exemption-list decision". Also registered on PostToolUse (Agent): a `cross-repo-engineer` launch must carry a valid `ds-worker` reservation, which PreToolUse claims and PostToolUse links to the launched worker; the reservation prefix is refused on every other type. Any spelling of the type name gets these checks, and only the exact name can launch. That type is refused when the check cannot complete (§Fail-closed exception for the cross-repository worker). |
| `enforce-worktree-read.py` | Python | PreToolUse (Read) | Deny a worktree-isolated subagent's (`agent_id` present, `cwd` a proper subdirectory of `CLAUDE_PROJECT_DIR` AND a genuine linked git worktree per `lib/git_worktree.py`'s `is_git_worktree()` - not an ordinary subdirectory, submodule, or nested clone) `Read` that resolves inside the primary checkout instead of the agent's own worktree (DS-150). `caller_root` from the payload's `cwd`, `primary_root` from `CLAUDE_PROJECT_DIR`, both `realpath`-normalized before the containment test. Never fires on a main-session call or a non-isolated subagent. Config-driven exemption list (`worktree_read_guard_exemptions` in `<primary_root>/.agentic/config.json`) ships empty. Also allows reads into the installed DinoStack methodology tree (`<repo_dir>/content`, `<repo_dir>/.claude/skills/dinostack`; `repo_dir` is the config's `repo_dir` when `<repo_dir>/.git` exists, else `~/DinoStack` when `~/DinoStack/.git` exists - narrower than `scripts/lib/repo-dir.sh`, which accepts any path inside a git repo) when that install is a proper subdirectory of the primary checkout and does not contain the agent's worktree - the realpath of a `~/.claude/skills/dinostack/...` pointer when DinoStack is cloned inside the consumer repo (`bootstrap.sh`'s default). Before refusing, it also allows a linked `cross-repo-engineer` to read its own reserved worktree. Fail-open, kill-switch `AE_WORKTREE_READ_GUARD_DISABLE=1`. |
| `enforce-worktree-write.py` | Python | PreToolUse (Write/Edit/MultiEdit) | Write-side companion to `enforce-worktree-read.py`, sharing the same `lib/git_worktree.py::is_git_worktree()` discriminator: deny a worktree-isolated subagent's `Write`/`Edit`/`MultiEdit` that resolves inside the primary checkout instead of the agent's own worktree. Catches the case `enforce-shippable-edit.py` cannot - a subagent that has silently fallen back to the primary checkout still carries a present `agent_id` and passes that guard's agent_id-absence check. Same `caller_root`/`primary_root` derivation and `realpath` normalization as the read guard. SEPARATE config-driven exemption list (`worktree_write_guard_exemptions` in `<primary_root>/.agentic/config.json`) ships empty. Before that logic, it applies the worker reservations: a `cross-repo-engineer` may write only its reserved worktree, and nobody else may write in a reserved worktree. Fail-open except for that type (§Fail-closed exception for the cross-repository worker), kill-switch `AE_WORKTREE_WRITE_GUARD_DISABLE=1`. |
| `post-tool-use-capture-nudge.js` | Node | PostToolUse (Task/Agent) | Surface an in-session capture-gap nudge when a subagent call returns a finished result and a learning-worthy event has no captured learning. On a background launch it runs only the opt-in skill-candidate nudge; that agent's completion never reaches PostToolUse, so the Stop-hook backstop in `stop-context.js` covers its learning. Stdin read via `lib/stdin-guard.js` (bounded, never blocks). |
| `pre-tool-use-spawn-emit.js` | Node | PreToolUse (Task/Agent) | Append a `spawn_start` event to `.agentic/events.jsonl` on every subagent spawn (populates telemetry in ad-hoc sessions), with a self-generated `data.spawn_id` correlation key plus best-effort `data.tool_use_id`/`data.parent_agent_id`, and write the `.last-architect-spawn` sentinel on architect spawns. DS-246: written to the primary checkout's file, with `task_id` from `lib/active-ticket.js`. Stdin read via `lib/stdin-guard.js` (bounded, never blocks). |
| `reap-agent-browsers.py` | Python | SubagentStop / SessionEnd (never Stop) | Cleanup, never blocks: close the `agent-browser` sessions the ending agent provably opened (an `agent-browser ... open` in its own transcript whose window contains the live daemon's start time; SessionEnd also scans the session's `subagents/agent-*.jsonl`), skip the close while work that subagent launched is still in flight (a `background_tasks`/`session_crons` entry other than itself whose id its own transcript names - both lists are session-wide and list the ending subagent itself), then SIGTERM orphaned automation Chrome (temp agent-browser/Playwright profile, parent gone; plus headless orphans on a temp profile whose name starts with an entry of the project's `browser_profile_markers`, read from the primary checkout's `.agentic/config.json`). One log line per run, every verdict, to `~/.agentic/browser-reaper.log`; kill switch `AE_BROWSER_REAPER_DISABLE=1`. Catch and retirement condition in its module docstring. |
| `session-end-wrap.js` | Node | SessionEnd | Finalize the deferred-`/ds-wrap` pending-to-ready marker transition and optionally launch `wrap-daemon.js` detached. Stdin read via `lib/stdin-guard.js` (bounded, never blocks). |
| `memory_discovery.py` | Python | SessionStart (main only) | Emit lookup pointers at startup. On Claude Code and Codex, `project_instructions.py` also checks project guidance and returns explicitly shared corrections on startup, resume, clear and compact events. See [delivery limits and retirement](../docs/memory-discovery.md#shared-project-corrections). |
| `session-start-memory.py` | Python | SessionStart (main session only) | Never blocks, never writes: in a repo whose root `CLAUDE.md` carries the line `<!-- dinostack:memory-main-only -->` (the `MARKER` constant) instead of an import of `MEMORY.md`, emit root `MEMORY.md` as `additionalContext` at startup, resume, compact and clear - whole when its JSON-escaped length fits `CAP` (8500), otherwise a whole-line head that fits plus a directive for the rest: Read the remaining lines in full when they total at most `READ_BUDGET` (30000) bytes, else grep `MEMORY.md` on demand and Read only windows around hits, with a `limit` sized so no span of that many consecutive lines exceeds `READ_BUDGET` (1 when a single line does) (one Read caps at 25,000 tokens). Prints nothing when the payload has a non-empty `agent_id` (a subagent compacting), and `{}` with no marker, when `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` still imports `MEMORY.md`, or when `MEMORY.md` is absent; an unreadable file yields a fallback directive naming its path. Catch and retirement condition in its module docstring. |
| `session-start-version-check.sh` | Bash | (sub-script, not wired directly) | Emit a "newer version available" `systemMessage` via the version-check core; called by `session-start-wrap.sh`. |
| `session-start-wrap.sh` | Bash | SessionStart | Compose NINE concerns into one fail-open handler: version notice, hooks-snapshot staleness nudge, auth-failure notice, artifact migration, guarded daemon launch, a deferred-work open-count nudge, a worktree-accumulation nudge, an opt-in machine-wide worst-project nudge, and a detached worktree sweep (`ds-cleanup-worktrees --min-age-hours 24`) of this repo and every other repo with a log in `~/.agentic/worktree-reap/`, at most once per 6 h per repo (the cross-repo sweep also takes an exclusive per-repo claim file, so at most one session sweeps another repo per 6 h window), `AE_WORKTREE_REAP_DISABLE=1` to suppress per repo (session env writes an opt-out marker; or set it in the repo's `.claude/settings.json` `env`). Both worktree nudges and the sweep skipped when `source` is `compact`. A payload with a non-empty `agent_id` (a subagent compacting) exits at once: no output, no writes, no launches. The version notice shows at most once a day and the deferred-work notice once a day per project; `~/.agentic/session-notices/` holds the date each was last shown, written only by a start the operator sees (not `AGENTIC_QUIET=1`, headless, or the wrap daemon). |
| `session_refresh.py` | Python | UserPromptSubmit helper | Verify the active install and request changed guidance sections on ordinary main prompts. The whole prompt `DinoStack refresh` (trimmed and case-folded) requests a full reread and stops before normal turn handling. See `docs/updating.md` for setup and scope. Retire selective refresh when both hosts natively update changed guidance in open sessions. |
| `skill-auto-load-check.sh` | Bash | UserPromptSubmit / BeforeAgent | Emit the skill-load instruction when `skill_auto_load=true` in the selected activation config (Codex: `AGENTIC_CONFIG_DIR` > `CODEX_HOME` > `~/.claude`; Claude/Gemini: `~/.claude`; missing or malformed config is silent, without fallback) AND an applicability filter (DS-218) finds the turn's prompt looks like a software-development request. With automatic reminders off, Claude checks for guidance refresh in the existing config process using only immediately available input. Other adapters skip stdin. When enabled, it reads a best-effort JSON payload off stdin via a second, structurally-independent command substitution: `select()` bounds the wait to 1.0s, then a single `os.read` syscall (never a buffered/looping read) returns whatever is currently available. Any stdin failure mode - timeout, partial/truncated payload, malformed JSON, missing/non-string `prompt`, an empty or whitespace-only `prompt` string (round 4 Major 1) - resolves to `unknown` and still fires (fail-open); only a confident keyword non-match suppresses the banner. Refresh uses the main session ID independently of keyword matching. Kimi's SessionStart nudge is an independent reimplementation, not a consumer of this file - a repo-wide grep for `skill-auto-load-check` returns no `.kimi` hit. |
| `stop-context.js` | Node | Stop; Pi `session_shutdown` via `.pi/extensions/dinostack/index.ts` | Write session context to `.agentic/context.md`, write per-developer telemetry, run capture-gap backstop. `--cadence=turn` (the Stop wiring, and Pi `fork`/`resume`) only refreshes active loop/batch liveness; `--cadence=session` (Pi `quit`/`new`) marks them interrupted. Pi `reload` does not run it. |
| `subagent-stop-spawn-emit.js` | Node | SubagentStop | DS-160: append a `spawn_complete` event to `.agentic/events.jsonl` deterministically when a subagent actually finishes (unlike PostToolUse, which fires at spawn launch). Pairs back to the matching `spawn_start` via `data.spawn_id` (FIFO/tool_use_id heuristic, session-scoped) and computes real `data.wall_seconds` (`null` with `data.suspect:true` when the computed duration exceeds 86400s). Replaces reliance on the conductor LLM remembering to emit `spawn_complete` inline. DS-246 (telemetry v2): writes to the primary checkout's file, writes nothing for harness-internal agents, numbers resumed runs, and dedupes tokens per `message.id` - see `content/references/events-log.md`. Waits up to 1 s for the run's final assistant record to reach the transcript before summing tokens (else a `partial` `tokens_note`); Skeptic/QA results parse the payload's `last_assistant_message` first. For an agent with an isolation folder it adds `data.worktree` (path, branch, commit, and whether the folder meets Claude Code's test for deleting it), with its git calls capped at 1.5 s and ended by 4.5 s after the hook starts. Stdin read via `lib/stdin-guard.js` (bounded, never blocks); events.jsonl read is bounded on both bytes (tail-read, not full-file) and lines. |
| `wrap-daemon.js` | Node | (launched detached by SessionEnd/SessionStart) | Background daemon that drains the deferred-`/ds-wrap` ready-marker queue by headlessly resuming forgotten sessions. |

## Shared library (`lib/`)

| File | Role |
|---|---|
| `lib/task_checkpoint.py` | `ds-continuation` saves a private, scoped [task checkpoint](../docs/codex-continuation.md#task-recovery-after-compaction). On Claude Code and Codex compaction, `compact-skill-reload.py` appends matching context after the reload instruction. Failure leaves the original reload intact. |
| `lib/refresh_probe.py` | Compare installed file metadata with a private per-session cache. Claude keepalives and harness notifications leave the baseline untouched. Defer activation and section comparison until metadata changes or the session has no baseline. |
| `lib/capture-gap.js` | Detect learning-worthy sessions with no captured learning; used by `post-tool-use-capture-nudge.js` and `stop-context.js`. |
| `lib/spawn-events.js` | DS-246: `spawnEventsPath(cwd)` puts hook spawn rows in the PRIMARY checkout's `.agentic/events.jsonl`, so a worktree-isolated stop is not lost with its worktree; `readSessionEventsRaw(cwd, sessionId)` merges this session's primary-root spawn rows into the cwd-root file for readers whose own writes stay at the cwd root; `streamLines()` is the shared chunked line reader; `requestedTierOf()` (with `agentDefaultModel()` for the role-default source) and `tierOfModel()` give the spawn rows' `requested_tier`/`requested_tier_source` and `resolved_tier`. Used by both spawn-emit hooks, `stop-context.js`, `lib/capture-gap.js` and `lib/active-ticket.js`. |
| `lib/active-ticket.js` | DS-246: `resolveActiveTicket()` gives every hook spawn row a `task_id` - active `batch-state.json` ticket, else the session's newest `/ds-implement-ticket` invocation (slash tag or Skill tool_use) unless a veto or expiry guard marks it stale after a plain-text ticket switch, else none with a note. Incremental transcript scan cached in `.agentic/.ticket-scan-<session>.json`. Used by both spawn-emit hooks. |
| `lib/prune-aged.js` | `pruneAgedFiles(dir, prefix, retentionMs)`: best-effort, never-throwing sweep of prefix-named files older than a retention window. Used by `lib/active-ticket.js` (`.ticket-scan-*` caches) and `conductor-overreach-nudge.js` (`.conductor-overreach-fired-*` sentinels), both at 7 days. |
| `lib/version-check-core.sh` | Adapter-neutral core for the "newer version available" SessionStart notice: resolves clone dir, reads behind-count cache, kicks off throttled detached git-fetch refresh; used by `session-start-version-check.sh` and `session-start-wrap.sh`. |
| `lib/repo-dir-fallback.sh` | Shared `AE_REPO_DIR` resolver (`resolve_ae_repo_dir_with_fallback`): tries `scripts/lib/repo-dir.sh`'s `resolve_repo_dir` first, falls back to an inline config-read + git-validate + `$HOME/DinoStack` default when that lib is absent (the deployed hooks-snapshot layout, where `scripts/` is never copied). Extracted from a prior duplication between `lib/version-check-core.sh` and `session-start-wrap.sh`; used by both, and by `disk-space-warn.sh` to name the cleanup tools by absolute path. |
| `lib/wrap-marker.js` | Single source of truth for all deferred-`/ds-wrap` marker reads, transitions, lock acquire/release, and PID helpers; used by `session-end-wrap.js`, `session-start-wrap.sh`, `stop-context.js`, `wrap-daemon.js`, and `bin/ds-wrap-release-lock`. |
| `lib/stdin-guard.js` | Shared bounded-stdin reader (`readStdinGuarded`) with a first-byte timeout, a re-armed inactivity timeout, a one-shot absolute deadline, a max-bytes cap, and early-completion-by-parse (gated behind a cheap tail precheck), so a stdin-blocking hook cannot hang a harness's shutdown path when the spawning process never closes stdin; wired into all 10 consumers: `stop-context.js`, `post-tool-use-capture-nudge.js`, `session-end-wrap.js`, `pre-tool-use-spawn-emit.js`, `subagent-stop-spawn-emit.js`, the `.codex/hooks/stop-context-codex.js`, `.gemini/hooks/stop-context-gemini.js`, and `.copilot/hooks/stop-context-copilot.js` ports, the `.cursor/hooks/stop-context-cursor.js` port, plus the generated `.github/hooks/stop-context-copilot.js` mirror. |
| `lib/hooks-staleness-core.sh` | DS-54: classifies the methodology checkout's hooks-snapshot state (`never_migrated` / `half_applied` / `stale_but_stable` / `current`, evaluation order in that order - mutually exclusive by construction) and prints at most one nudge line; used by `session-start-wrap.sh`. Fail-open, always exits 0. |
| `../../scripts/lib/hooks-snapshot.sh` | DS-54: lives outside `hooks/` (shared with the adapter `install.sh`/`uninstall.sh` scripts, not just hook code) but is the load-bearing dependency both `hooks-staleness-core.sh` and every in-scope adapter installer source. Owns hooks-snapshot key/dir resolution, the source-hash function, `sync_hooks_snapshot`/`remove_hooks_snapshot` (bounded-delete guarded), and `hooks_config_points_at_snapshot`. |
| `lib/enforcement_log.py` | Shared fire-logging helper: appends one line to `.agentic/.enforcement-fires.jsonl`. Dynamically imported (best-effort, fails open to a no-op), lazily from inside each caller's logging branch, by all sixteen enforce-*.py hooks, by `compact-skill-reload.py` for its denies, by `deny-removed-worktree-resume.py` for its denies, and by `deny-subagent-bash-prompt.py` for its denies and for each permission prompt it leaves to the operator. Two caller postures: ACTION-ONLY (fifteen hooks) logs only a non-passthrough action - a deny, or an allow-with-advisory-reason - and a silent allow never calls it; EVERY-VERDICT (`enforce-no-abdication.py` alone) also logs plain `"allow"` rows for every verdict path reached after its enablement gate, because action-only logging leaves "this guard never fires" unfalsifiable. The every-verdict posture is safe only for a Stop hook (once per conductor turn); do not copy it to a PreToolUse hook, which runs at tool-call volume. Accepts an optional keyword-only `detail` dict for structured discriminators, omitted from the line entirely when absent so every action-only caller's row stays byte-identical to the canonical 4-field schema. Also copies `session_id`, `agent_id`, and `tool_use_id` from the payload into the row when each is a non-empty string, omitting them otherwise (schema and rationale: `content/references/events-log.md`). `enforce-no-abdication.py` additionally keeps its own per-session `.abdication-guard-fire-count-<session_id>` counter file, which this module never touches. Resolves the write target through `lib/git_worktree.py::resolve_worktree_primary_root()` in addition to `lib/repo_root.py`, so a fire from inside a linked isolation worktree lands in the PRIMARY checkout's fire log, not a discarded worktree-local copy - see "Failure-mode discipline" above. |
| `lib/git_worktree.py` | Shared `is_git_worktree(caller_root)` discriminator: True only when `caller_root`'s `.git` entry is a FILE whose gitdir pointer contains `/worktrees/` (a genuine linked git worktree), False for an ordinary subdirectory, a submodule (`/modules/` gitdir), an independent nested clone (`.git` as a real directory), or any unparseable/unreadable `.git`. Fails to False on every ambiguity - only ever narrows a caller's deny path, never widens it. Dynamically imported (best-effort, fails open to `False`) by `enforce-worktree-read.py`, `enforce-worktree-write.py` and `enforce-nested-worktree-spawn.py`. Also exposes `resolve_worktree_primary_root(caller_root)`, the same discriminator but returning the PRIMARY checkout root (parsed from the gitdir pointer's `.git/worktrees/<name>` admin-dir path) instead of a bool, or `None` on any non-worktree shape; consumed by `lib/enforcement_log.py`, to redirect fire-log writes, by `enforce-turn-shape.py`, to find the primary checkout's ds-lane run dir, by `reap-agent-browsers.py`, to read the primary checkout's `browser_profile_markers`, and by `bin/_telemetry.py`; mirrored in JS by `lib/repo-root.js`'s `resolveMainRepoRoot()` (DS-246), so a change to either requires the other. Not an `enforce-*.py` hook itself - no `main()`, never registered in `~/.claude/settings.json`, not subject to `bin/ds-doctor`'s `MANAGED_HOOK_BASENAMES` or any enforcer subcount. |
| `worker-guard.py` | Not a Claude hook and never registered in `settings.json`: applies the rules of `lib/worker_reservation.py` to one JSON event from a harness whose guard is a plugin, today only OpenCode (`.opencode/worker-guard-core.mjs`). The verdict is one JSON line on stdout; the exit code means nothing. |
| `lib/worker_reservation.py` | Reservations of one worktree for one worker, in another repository or, on Codex, in its own, and on Codex of named documents in the project folder itself: the per-user store `~/.agentic/workers/reservations.sqlite3`, its states (`prepared`, `claimed`, `bound`), and the plan, review, base, checkout, identity and path checks. With no remotes the base is a local branch. Used by `bin/ds-worker` and `bin/ds-codex-dispatch`, and loaded from the snapshot by `enforce-worktree-isolation-spawn.py`, `enforce-worktree-write.py`, `enforce-worktree-read.py` and `.codex/hooks/write_guard.py`, and from the checkout by `worker-guard.py`. One deadline per hook run, 3 seconds on Claude Code and 15 on Codex and OpenCode, bounds every SQLite wait, Git call and `ds-status` call. Its `time_limit` refuses a call whose check outlasts it, because a killed check lets the call through: Codex uses it for the whole check once a reservation exists, OpenCode for another caller's paths. Another caller's paths are first resolved without `realpath`, which hides errors. An unknown store version is refused, never recreated. Not an `enforce-*.py` hook itself. |
| `lib/base_branch_declaration.py` | The one reader of the `BASE_BRANCH:` declaration in `AGENTS.md`. Used by `lib/worker_reservation.py` and, for the bin tools, `bin/_lib.py`. It lives here because an installed snapshot has no `bin/`. Not an `enforce-*.py` hook itself. |
| `lib/repo_root.py` | DS-171: resolves the repo-root directory to anchor `.agentic/` state writes/reads instead of trusting a harness-payload `cwd` verbatim (`.git`-ancestor walk, existence-only, file-or-dir). `resolve_agentic_cwd_with_diagnostics(start_dir)` returns `{root, drift_levels, found_git_ancestor}`; `resolve_agentic_cwd(start_dir)` returns just `root`. Consumed via a lazy `importlib.util` dynamic loader (best-effort, fails open to `None`/raw cwd depending on caller) by all 17 of: 9 Python hooks-side files (`enforce-no-abdication.py`, `enforce-turn-shape.py`, `enforce-skeptic-round-cap.py`, `enforce-planning-artifact-spawn.py`, `enforce-ticket-batching.py`, `enforce-background-spawn.py` (DS-175), `reap-agent-browsers.py`, `lib/enforcement_log.py`, `lib/loop_guard.py`) and 8 `bin/` files (`bin/ds-agentic-repair`, `bin/ds-cost`, `bin/ds-identity`, `bin/ds-status`, `bin/ds-memory`, `bin/ds-models`, `bin/ds-ticket-grant`, `bin/_telemetry.py`). `enforce-shippable-edit.py` has its own `_resolve_repo_root()` and is NOT a consumer; `bin/ds-codex-dispatch` and `bin/ds-cleanup-worktrees` likewise have their own local `repo_root()`/kwarg and are NOT consumers. Most callers use the plain `.git`-only result and never fall back further; two callers (`enforce-skeptic-round-cap.py`'s round-counter state path and `bin/ds-identity`'s Stop-hook session-log `write-hook`/`resolve-hook`) genuinely SKIP the write/read entirely when `found_git_ancestor` is False, since a write at the wrong location would corrupt cross-session state - see the module's own Failure modes docstring section for the full caller-tier rationale. |
| `lib/repo-root.js` | Node port of `lib/repo_root.py` (same `.git`-ancestor walk, same `{root, drift_levels, found_git_ancestor}` diagnostics shape). DS-246 adds `resolveMainRepoRoot(startDir)`, the JS mirror of `lib/git_worktree.py`'s `resolve_worktree_primary_root()` (a change to either requires the other; parity pinned by `tests/test-repo-root.js`). Consumed by 17 JS files: `session-end-wrap.js`, `post-tool-use-capture-nudge.js`, `conductor-overreach-nudge.js`, `pre-tool-use-spawn-emit.js`, `subagent-stop-spawn-emit.js`, `stop-context.js`, `wrap-daemon.js`, `lib/wrap-marker.js`, `lib/state-mark.js`, `lib/capture-gap.js`, `lib/skill-candidate-detector.js`, `lib/spawn-events.js`, `bin/ds-wrap-acquire-lock`, `bin/ds-wrap-release-lock`, plus DS-176's `.copilot/hooks/stop-context-copilot.js`, `.github/hooks/stop-context-copilot.js`, and `.cursor/hooks/stop-context-cursor.js` (`.opencode/plugins/session-context.ts` is NOT a consumer - a standalone TS reimplementation, not a `require()` of this file; see this file's own module docstring). |
| `lib/repo-root.sh` | Bash port of `lib/repo_root.py`/`lib/repo-root.js`, consumed by 3 Bash hooks: `session-start-wrap.sh`, plus DS-176's `.copilot/hooks/session-start-copilot.sh` and `.github/hooks/session-start-copilot.sh`; every `.agentic/` write it guards is conditioned on `-n "$resolved_root"`/`-n "$CWD"` (zero fallback on resolution failure - the strict-skip tier, same discipline as `enforce-skeptic-round-cap.py` and `bin/ds-identity`'s write-hook above). |
| `lib/loop_guard.py` | Shared two-layer loop-guard machinery for the two Stop hooks that act on the conductor's final message (`enforce-no-abdication.py` and `enforce-turn-shape.py`); `enforce-skeptic-round-cap.py` is a third consumer, calling only `genuine_user_text` to find an operator grant: the `stop_hook_active` primary guard is checked by the hooks themselves, and this module supplies the Layer-2 counter-cap backstop (CC bug #54360) - per-hook counter filename + cap, `read_counter`/`write_counter`/`reset_counter` (pid-suffixed tmp + atomic replace, fail-open toward allow), `count_turn_starts` (the abdication hook's turn count: genuine human turns plus `turnOrigin` records such as notifications), and `count_user_messages`/`is_genuine_user_turn`/`last_genuine_user_text` (filters out tool_result, meta, and harness-injected lines; `last_genuine_user_text` added DS-155 for `enforce-turn-shape.py`'s answer-warrant detector). Counter files: `.abdication-guard-fire-count-<session_id>` (one per session, cap 2 per turn, deleted by `clear_counter` on a clean turn) and `.turn-shape-guard-fire-count` (cap 2), both under `.agentic/`. Also holds the cache-keepalive literals (`MARKER`, `PING_PROMPT`, `LEGACY_PING_PROMPTS`, `PING_PROMPTS`, `GATE_NOTE`, `GATE_REPLY_LEAD`, `WRAP_MARKER`, `RELEASE_MARKER`), `read_tail_records`, `starts_turn`, `is_ping_record`, and `is_ping_ack_turn`, which `enforce-turn-shape.py` calls right after its `stop_hook_active` check to exempt a ping's "ok" or gate-note reply line (CronList/CronDelete only) and the wrap turn. |
| `lib/cache_keepalive.py` | Decision logic for `cache-keepalive.py`: the timing constants (`PERIOD_S` 1200, `COLD_AFTER_S` 3480, `ACTIVE_WINDOW_S` 2280, `RELEASE_AFTER_S` 7200), `session_state`, `decide`, `cron_jobs`/`cron_status`, `creation_due`, `in_flight` (this process's tasks only), `release_note`, `is_conductor`, the wrap note and kickoff command, and the derivation figures in its docstring. Imported by `cache-keepalive.py`, `bin/ds-cache-keepalive-sim` and `bin/ds-keepalive-wrap` (resume constants). |

## Upstream dependencies

- Python hooks: Python 3 stdlib only (`json`, `sys`, `os`, `importlib.util`
  for all sixteen enforce-*.py hooks' best-effort dynamic import of
  `lib/enforcement_log.py`, and `compact-skill-reload.py`'s).
- Node hooks: Node built-ins only (`fs`, `path`, `child_process`) plus `lib/wrap-marker.js`, `lib/capture-gap.js`, and `lib/stdin-guard.js` (no npm packages).
- Bash hooks: `bash`, `python3` (for JSON escaping), `jq` (with grep/sed fallback), `node`.
- Session refresh reads installed guidance and stores metadata and section fingerprints under the active profile's `dinostack-refresh/`. Other hook inputs include `[cwd]/.agentic/` state, identity files at `~/.agentic/` and `compact-skill-reload.py`'s markers under `~/.agentic/compact-reload/`.

## Downstream consumers

Hook commands are NOT wired directly at this checkout's `hooks/` (DS-54).
`.claude/install.sh` (and the equivalent `.codex/install.sh`,
`.gemini/install.sh`, `.kimi/install.sh` installers) first sync `hooks/` plus
each in-scope adapter's own hook sources into a session-stable per-checkout
snapshot at `$HOME/.agentic/hooks-snapshot/<key>/` via
`scripts/lib/hooks-snapshot.sh`, then wire `~/.claude/settings.json` (and the
Codex/Gemini/Kimi equivalents) to point at that snapshot dir, not the live
checkout. This is why a bare `git pull` cannot silently change what an
already-running session's hooks do: the wired command resolves to the
snapshot copy, which only changes when an installer re-syncs it. Re-running
the relevant `install.sh` refreshes the snapshot in place and an open
session picks it up on its next tool call; a snapshot that has drifted from
the live checkout surfaces as a SessionStart nudge
(`lib/hooks-staleness-core.sh`, composed into `session-start-wrap.sh`).
`bin/ds-wrap-release-lock` depends on `lib/wrap-marker.js`.
`content/sections/` methodology prose documents the rules these hooks
enforce. `enforce-worktree-read.py` specifically is documented in
`content/references/delegation-detail.md` §Worktree-read hook, alongside
the singularity and tier-escalation hooks it sits next to. Its write-side
companion `enforce-worktree-write.py` is documented alongside it. Its
config key (`worktree_read_guard_exemptions`) and kill-switch
(`AE_WORKTREE_READ_GUARD_DISABLE`) are not both documented at every
additional site - README.md:226 and docs/configuration-reference.md
document BOTH; content/references/risk-config-and-tiers.md documents
BOTH; docs/safe-configuration.md documents the kill-switch ONLY;
content/references/conventions-detail.md, docs/components.md, and
content/commands/ds-init-project.md document the config key ONLY;
docs/index.html documents the kill-switch ONLY.

**Merged is not live.** A hook fix merged to `main` does not take effect on
this machine until an installer re-syncs the snapshot - the SessionStart
nudge above only fires at a brand-new session's first tool call, never
mid-session and never at merge time, so a merge that lands while sessions are
already open (the common case) leaves the fix dormant indefinitely absent
some other trigger. Three mechanisms now close that gap, in order of how
reliably they fire: (1) `bin/ds-doctor`'s `check_hooks_snapshot_staleness`
check classifies staleness on demand (`never_migrated` / `half_applied` /
`stale_but_stable`) by shelling out to `lib/hooks-staleness-core.sh` and
inspecting its exit code (a NONZERO exit is a WARN, never silently treated
as "current" - the classifier's own contract is "always exits 0", so a
nonzero return means it broke mid-run, not "nothing to report"); `--fix`
calls `sync_hooks_snapshot` - the identical call every adapter `install.sh`
already makes unconditionally, so this introduces no new mutation hazard
under the DS-54 invariant (it only fires on an explicit `--fix`, never a
passive scan). `sync_hooks_snapshot` only refreshes SNAPSHOT CONTENT, never
an adapter's own hook config, so it fully resolves `never_migrated` and
`stale_but_stable` but NOT `half_applied` (config still points at the
checkout) - `--fix` on `half_applied` still runs the sync, then reports the
finding unfixable with an actionable "re-run that adapter's install.sh"
message rather than silently claiming it resolved; (2) `bin/ds-base-sync`
prints the same staleness nudge as a non-blocking advisory note after every
invocation, independent of which project's repo it just synced - this is
the one guaranteed post-merge trigger point, since it runs unconditionally
at `/ds-implement-ticket` Phase 12; it is read-only and never calls
`sync_hooks_snapshot` itself; (3) `bin/ds-update` compares the live hooks/
source hash against the snapshot's stored hash even when nothing new was
pulled by that invocation (`_hooks_snapshot_diverged`, closing the gap where
an operator manually `git pull`ed a hooks change before running `ds-update`,
so there was no diff for `ds-update`'s own rebuild-trigger logic to see) and
forces the adapter-install loop when they diverge - both `ds-doctor --fix`
invocations that already run on `ds-update`'s early-return paths UNLESS the
operator passed `--no-doctor` independently cover the rest.
`scripts/update.js` (the interactive updater) has no direct equivalent of
`_hooks_snapshot_diverged` and relies entirely on its own unconditional
`runDoctor()` call to close this same gap transitively - a known,
intentional cross-language asymmetry. All three hashing call sites (the
sync writer, this classifier, and `ds-update`'s divergence check) call the
SOLE `hooks_source_paths` function in `scripts/lib/hooks-snapshot.sh` -
never a hand-copied path list, so the three can never independently drift
on what counts as "the hook source". Friction cost: any operator with
uncommitted local `hooks/` edits gets the full adapter-install loop forced
on every `ds-update` "already up to date" run, since the live hash then
differs from the last sync by construction - expected, not a bug. None of
the three can auto-rewire a live session's hooks from a passive trigger;
only an explicit `--fix` or an adapter `install.sh` run ever calls
`sync_hooks_snapshot`.

**Adapter asymmetry.** Claude Code, Codex, Gemini, and Kimi are all
snapshotted (this section). `.cursor/install.sh` and `.opencode/install.sh`
instead symlink their hook config directly into the live checkout, so those
two harnesses pick up a hook change on the next `git pull` with no dormancy
gap and no snapshot-staleness concept at all - counterintuitively, the
primary harness (Claude Code) is the one subject to the dormancy gap this
section describes, not the exception to it.

## Two config layers: matcher registration vs snapshot script body

Hook configuration reaches a running session through two independent layers, and they refresh on different schedules. Both statements below are true; neither supersedes the other.

- **Matcher registration** (the hook entries in `~/.claude/settings.json`: which events, which `matcher` patterns, which command strings) resolves ONCE, per session, at session start. Subagents inherit the spawning session's already-resolved registration. A session therefore cannot observe its own edits to matcher registration - not directly, and not indirectly through the agents it spawns.
- **Snapshot script body** (the file each registered command points at, under `$HOME/.agentic/hooks-snapshot/<key>/`) is re-read from disk per tool call. This is the layer §Downstream consumers describes: re-running `install.sh` refreshes the snapshot in place and an already-open session picks up the new script body on its next tool call, with no restart.

Practical consequence: editing a hook's LOGIC is observable in the current session; adding, removing, or re-scoping a MATCHER is not, and needs a freshly started session to test. Establish a positive control before concluding a matcher is wrong - the DS-150 experiment appended a probe to the already-working `Bash` matcher and saw it fire 20 times for an unrelated live session while firing zero times for the editing session's own agents, which is what isolated the layer boundary. Do not use `ps` process start time to decide whether a session is "fresh": a daemon architecture (`claude daemon run`, `bg-pty-host`, `bg-spare`) serves new sessions from long-lived processes, so process age is unrelated to session age. Before mutating GLOBAL hook config at all, confirm no other Claude Code session is live - a global edit reaches every running session, and any probe left in place must be fail-open.

## Failure-mode discipline

Every hook is fail-open: parse errors, missing files, and unexpected payloads
exit 0 without denying the triggering action. Enforcement gaps are preferable
to blanket blocks. Hooks never raise to the Claude Code harness; non-fatal
errors are swallowed or written to stderr. Intentional side effects
include private refresh cache replacements, append-only writes to `.agentic/` files and deny decisions on clearly
violating tool calls, plus `compact-skill-reload.py`'s per-session marker under
`~/.agentic/compact-reload/` and its one-shot post-compaction deny of an
otherwise valid tool call. Two exceptions: `enforce-skeptic-round-cap.py` denies a
round allowed by an operator grant past the cap when its state write fails,
because allowing it would let one grant re-allow every retry; and
`enforce-shippable-edit.py` denies a conductor edit to an otherwise-shippable
path when git errors or times out while checking its gitignore exemption,
because allowing it would let any git failure exempt a tracked file. All sixteen enforce-*.py hooks additionally
append a fire-log line to `.agentic/.enforcement-fires.jsonl` via
`lib/enforcement_log.py`: fifteen of them on every non-passthrough action only,
and `enforce-no-abdication.py` on every verdict path it reaches after its
enablement gate (including plain `"allow"`), so its allow/deny ratio is
measurable rather than inferred. That hook also keeps its own separate
per-session `.agentic/.abdication-guard-fire-count-<session_id>` counter - see the `lib/`
table above. `compact-skill-reload.py` logs its deny the same action-only way.

Fire-logging is strictly observability and is never allowed to change a
verdict. Every caller loads the helper lazily from inside its own logging
branch, calls it only AFTER the decision has already been printed, and
wraps the call in its own `try/except` - so a missing lib file, a
half-applied snapshot with a stale signature, or a raising `log_fire()`
all lose the telemetry row and nothing else.
`hooks/tests/_fire_log_test_helper.py` pins exactly that with an
unconditionally-raising stub.

`lib/enforcement_log.py` writes to the PRIMARY checkout's fire log even
when the firing hook is running inside a linked isolation worktree
(`.claude/worktrees/agent-<id>`), not a worktree-local copy. A worktree's
own `.git` is a FILE (existence-only, per `resolve_agentic_cwd()`), so the
plain repo-root walk used to stop right there; `log_fire()` now also
consults `lib/git_worktree.py::resolve_worktree_primary_root()` and, when
the resolved root is itself a genuine linked worktree, follows its
`gitdir:` pointer to the primary checkout before writing. Before this fix,
every fire from a subagent working inside an isolation worktree landed in
that worktree's own `.agentic/.enforcement-fires.jsonl` and was discarded
the moment the worktree was removed - `bin/ds-hook-fire-report` and every
other consumer of the primary log undercounted by an unbounded amount.
This is scoped to the fire log only (see `resolve_worktree_primary_root()`'s
docstring for why `resolve_agentic_cwd()` itself was deliberately left
unchanged - it is pinned against a shared cross-language fixture and other
callers may depend on its per-worktree scoping).

## Test-suite discipline: these tests are script-mode, not pytest

`hooks/tests/test-*.py` are SCRIPT-MODE suites. Their `test_*` functions
RETURN a failure count (`-> int`) and a `main()` sums those returns and sets
the exit code; they do not `assert` and they are not pytest tests. Run them
as `python3 hooks/tests/test-<name>.py` and read the exit code. This is the
contract the CI job uses.

**Known-live false-green class.** Collecting these files with `pytest`
DISCARDS the returned failure count, so a suite reports "N passed" while
every one of its checks failed. The files that currently have this property
are enumerated below - the list carries no cardinal on purpose, because a
hand-typed count of it goes stale silently the moment a new zero-arg `-> int`
returner appears. `bin/tests/test_tracker_writeback_ranking_spec.py` derives
the true set off disk and asserts this list matches it in both directions:

- `hooks/tests/test-doc-sync-abdication-guard.py` - all 8 `test_*` functions
  are zero-arg `-> int` failure-count returners.
- `hooks/tests/test-enforce-no-abdication.py::test_six_source_enumeration` -
  same shape, in an otherwise assert-based file.

This is recorded here rather than left in a commit message because a commit
message is not a surface anyone reads before running a suite, and it is
recorded in `hooks/AGENTS.md` rather than only in those files because
the person misled by the false green is running the suite, not necessarily
reading it. It is deliberately NOT fixed: converting them to `assert` is a
different contract with a different fix, out of scope for whatever change
brought you here. It is also not silent - pytest emits
`PytestReturnNotNoneWarning` for each one, which is the signal to check the
exit code instead of the summary line. Do not add new `-> int` returners;
new hook tests should assert.

## Test isolation: a hook test never writes to a real `.agentic/`

This covers a checkout's `.agentic/` and `$HOME`'s. When a payload
carries no `cwd`, `log_fire()` falls back to the hook process's own cwd, and
from a linked worktree that resolves to the PRIMARY checkout - so a test that
spawns a hook with the caller's cwd and a `cwd`-less payload appends fixture
rows to the operator's real `.agentic/.enforcement-fires.jsonl` on every run.
`test-enforce-turn-shape.py` did exactly that (77 rows per run, reached three
ways: directly, through `test-hooks-pep604-guard.py`, and through
`bin/tests/test_enforce_skeptic_neutrality.py`, which runs that guard). Give
every hook subprocess a temp-dir process cwd, or a payload `cwd` under a temp
dir. `bin/tests/test_hook_tests_agentic_isolation.sh` enforces this for the
Python suites by running them from a linked worktree of a scratch repo and
requiring the scratch primary's `.agentic/` to stay byte-identical; the JS and
sh suites are outside it on cost, and nothing guards `$HOME`. A test that
drives `stop-context.js` down its standard exit path must also set `HOME` to a
temp dir: that path writes session telemetry under `$HOME/.agentic/`, which is
how `test-capture-gap.js` put a fixture session in a real session log.

## Registering a new enforce-*.py hook: the Pillar-8 naming obligation

Per `docs/overview/vision.md` Pillar 8, a new `enforce-*.py` hook does not ship
without naming a specific failure it would have caught and the condition
under which it retires. This is the naming obligation only, not the full
registration procedure - the mechanical steps (the guarded
`test -f <path> && python3 <path> || exit 0` wiring form documented in each
new hook's own header docstring, adding the basename to `bin/ds-doctor`'s
`MANAGED_HOOK_BASENAMES`, and updating every site in
`bin/tests/test_tracker_writeback_ranking_spec.py`'s `_ENFORCER_SUBCOUNT_SITES`)
live at those symbols directly, not restated here.

## Fail-closed exception for the cross-repository worker

Hooks here fail open. The one exception is the agent type `cross-repo-engineer`: its launch, and each of its Write, Edit and MultiEdit calls, is refused when the reservation library or store is missing, unreadable, or slower than the internal deadline. The type name is a literal in both hooks, so the refusal still works when the library cannot load. The refusal is JSON on stdout, because the installer's command guard turns exit 2 into allow. Every other caller falls back to the ordinary rules then, but while the store can be read and holds a reservation, a path that cannot be resolved is refused for them too. A hook the harness kills, or one where Python cannot start, still lets the call through.

Codex applies the same exception in `.codex/hooks/write_guard.py`, before it looks at the project's on/off setting. Its hooks refuse with exit 2, and a failed Python start also refuses. Once the store has been read and holds a reservation, a patch whose file paths cannot be checked, or whose check takes more than about 16 seconds, is also refused for every other caller. A store that stays locked or cannot be read still lets them through. A Codex hook killed at its time limit lets the call through.

OpenCode applies it in `.opencode/worker-guard-core.mjs`, which refuses by throwing. No verdict from `worker-guard.py` within 18 seconds refuses the worker and lets everyone else through; to keep crafted paths from causing that, the command itself refuses another caller's write whose paths take more than 8 seconds. A plugin that does not load enforces nothing, so `ds-worker prepare` asks for a marker that only the loaded plugin can put in that chat's shell.

Do not extend this to another type without the same two properties: the refused agent has no other permitted place to write, and the operator approved the limit.

## Fail-open on absent tool_input fields

A PreToolUse hook that gates on a `tool_input` field must fail OPEN (exit 0 /
allow) when that field is entirely ABSENT from the payload for the guarded
`tool_name` - this is distinct from present-but-false, which MAY deny. A
field that is present and `false` is a real signal from the harness; a field
that never appears in the payload at all is not a signal by default - it
usually means this harness/tool-name combination does not emit that field,
and denying on its absence blocks every call unconditionally.

**Narrow evidence-gated exception:** a hook MAY deny on a field's absence
ONLY IF a real per-`tool_name` `PreToolUse` payload capture has proven, for
that exact `tool_name`, that the field is present-when-explicitly-set and
omitted-when-unset (i.e. the harness genuinely never sends the field until
the caller sets it, as opposed to stripping or renaming it unconditionally)
- and the gating hook's own docstring cites that capture at the point where
it makes the deny decision. Absent that proof, the general prohibition above
stands unchanged: gating on an unproven absent field is exactly the
unverified-predicate deny this section exists to prevent, and remains
prohibited regardless of how confident the guard's author is. This exception
narrows an established rule with measured evidence; it does not create a
default, and it must never be read as license to deny on an unverified
field. `enforce-worktree-isolation-spawn.py`'s `isolation` field on
`tool_name == "Agent"` is an audited instance of this exception - §Spawn
payload mechanics below records the capture (2026-08-23) proving
`isolation` is present-when-set/omitted-when-unset for `Agent`
specifically - but it is not the only deny-on-absent gate in the repo.
`enforce-background-spawn.py` also denies a `Task` spawn whose
`run_in_background` key is entirely absent (verified by execution: a
`{"tool_name":"Task","tool_input":{"subagent_type":"engineer", ...}}`
payload with no `run_in_background` key is denied), and it predates this
exception's evidence requirement - no per-`tool_name` capture exists
proving `Task` omits `run_in_background` only when unset (as opposed to
stripping it unconditionally). Treat it as grandfathered debt, not as
compliant precedent: do not cite it to justify a new unverified
deny-on-absent gate, and do not assume its `Task` behavior is safe
without obtaining the capture. A future engineer extending this
exception to a new field or hook must obtain and cite an equally real
capture, scoped to the exact `tool_name` being gated - never generalize
a capture from one `tool_name` to a "related" one, and never point to
`enforce-background-spawn.py` (grandfathered debt, not compliant
precedent) as evidence the bar has already been met.

An exception satisfied by a capture showing only one shape
(present-when-set alone, or omitted-when-unset alone), or by prose
alone, does not meet the bar above. At minimum: both the present-when-explicitly-set and
omitted-when-unset shapes must actually have been
observed for the exact `tool_name` being gated (not inferred from a
schema or from a different `tool_name`); the observed `tool_input` key
lists must be transcribed into the gating hook's own docstring, not left
only in a gitignored capture log a reviewer or worktree-isolated engineer
cannot read; and the citing text must say explicitly that the capture
does not generalize to any other `tool_name`.

Cautionary example: `enforce-background-spawn.py` originally denied any
`Task`/`Agent` spawn missing `run_in_background: true`. The Claude Code
harness OMITS `run_in_background` from the `Agent` tool's PreToolUse
payload entirely WHEN THE SPAWNER LEAVES IT UNSET (confirmed by live
payload capture, 2026-08-23: `tool_input` keys for an unset-isolation,
unset-`run_in_background` `Agent` spawn were exactly `['description',
'prompt', 'subagent_type']`) - `Agent` is background-by-default at the
harness level, so an unset field simply never arrives. This is
present-when-explicitly-passed, omitted-when-unset, the SAME shape as `isolation`
(§Spawn payload mechanics below) - it is NOT stripped from the `Agent`
payload unconditionally; a spawn that explicitly passes
`run_in_background: false` DOES carry the key (a real `Agent` spawn with
`run_in_background: false` was denied by this hook in-session, which is
only possible if the key was present in that payload). The hook denied
every `Agent` spawn missing the field until this was found and fixed; the
fix did not exempt `Agent` from enforcement - it changed the gating
predicate to match the field's actual per-tool shape. `Agent` remains
enforced today with an asymmetric rule: deny ONLY when
`run_in_background` is explicitly `False` (an absent field allows, since
`Agent` backgrounds by default at the harness level); `Task` (legacy)
keeps the stricter deny-unless-exactly-`True` rule. Whether `Task`
genuinely omits the field only when unset (as opposed to stripping it
unconditionally) has never been captured - see the grandfathered-debt
paragraph above.

**Discipline before gating on a field:** capture or obtain one real
`PreToolUse` payload for the guarded `tool_name` and confirm the field is
actually present in that harness's real shape. Do not assume a field
documented for one tool name (or one harness) is present for a related tool
name or a different harness - verify per tool_name.

## No gating on inferred session capability

A hook may gate on what the payload states. It may not gate on what the *session
is capable of at runtime*: which tools the harness will actually honour, or what
an injected system prompt forbids. Neither has a payload representation, and
neither is derivable from an on-disk artifact - a settings file states the
operator's configured permission rules, which is not the same fact as what this
session's harness will honour, and a session-scoped state file can record that
something already happened, never that it is unavailable. A hook written
against an inferred capability is written against a predicate it cannot
evaluate; it will either never fire or fire unconditionally, and which one is a
coin toss at implementation time.

The corollary bounds deny scope. Before adding a deny, name the action the
agent is expected to take instead, and confirm that action is still permitted
under every other active guard. A guard that denies the last remaining
permitted action class is a deadlock, not stricter enforcement. The worked
instance - why no hook may deny conductor Read/Grep/Glob to force delegation -
is `content/references/delegation-detail.md` §Harness-Injected Instruction
Conflicts.

The non-hook layers were settled separately: see `content/references/delegation-detail.md` §Delegation suppression (Collision 2).

## Worktree isolation scope

Worktree isolation is enforced on Bash git operations aimed at the shared checkout, and, as of DS-150, on `Read` too. Historically (pre-DS-150) a plain `Read` of an absolute path into the primary checkout succeeded unconditionally from inside an isolation worktree, including for files absent from that worktree (`.agentic/`, `docs/planning/`, `evals/`) - isolation constrained where an agent could write and run git, not what it could see. `hooks/enforce-worktree-read.py` (see §Entry points and content/references/delegation-detail.md §Worktree-read hook) now denies a worktree-isolated subagent's `Read` when the target resolves inside the primary checkout rather than the agent's own worktree, closing that gap for the `Read` tool specifically. Grep/Glob remain unguarded by design (scope was fixed to `Read`, the only tool confirmed as a working PreToolUse matcher for this purpose by live capture) - a worktree-isolated agent can still discover the existence of primary-checkout paths via those tools even though reading their content through `Read` is now denied. This hook never denies a main-session (conductor) `Read`, only a worktree-isolated subagent's.

The write-side gap is closed by `hooks/enforce-worktree-write.py` (see §Entry points and content/references/delegation-detail.md §Worktree-write hook): a subagent whose worktree was cleaned up mid-task and silently fell back to the primary checkout (see the sequential-spawn worktree-cleanup note in `AGENTS.md`) still carries a present `agent_id`, so `enforce-shippable-edit.py`'s conductor-vs-subagent check never fires, and shippable edits land directly on the primary checkout - real instances landed on `main` this way (commits `1577c984`, `3142a803`, `530ad687`). `enforce-worktree-write.py` denies a worktree-isolated subagent's `Write`/`Edit`/`MultiEdit` when the target resolves inside the primary checkout rather than the agent's own worktree, using the same `caller_root`/`primary_root` derivation and `realpath` normalization as the read guard, and a SEPARATE config exemption key (`worktree_write_guard_exemptions`, not the read guard's `worktree_read_guard_exemptions`). Bash is an equally unguarded write path (e.g. a redirect or `sed -i` against a primary-checkout path) and should not be assumed covered.

A `cwd` that is a proper subdirectory of `CLAUDE_PROJECT_DIR` is NOT by itself proof of worktree isolation: an ordinary repo subdirectory, a submodule, and an independent nested clone are all proper subdirectories too, and denying a `Read` or `Write`/`Edit`/`MultiEdit` from any of them is a false positive - a blocking hook denying a legitimate read or write is worse than the isolation gap it guards. Both `enforce-worktree-read.py` and `enforce-worktree-write.py` additionally require `caller_root`'s `.git` entry to match the genuine-linked-worktree shape via the shared `lib/git_worktree.py::is_git_worktree()` helper (gitdir pointer containing `/worktrees/`, as opposed to a submodule's `/modules/` gitdir, a nested clone's real `.git` directory, or an ordinary subdirectory with no `.git` at all) before treating it as isolated; failing that check fails open (ALLOW).

For a worktree-isolated subagent, `cwd` and `CLAUDE_PROJECT_DIR` name different roots and are not interchangeable. The payload's `cwd` is the agent's OWN worktree root (`<primary>/.claude/worktrees/agent-<id>`); `CLAUDE_PROJECT_DIR` is the PRIMARY checkout root. A hook detecting a cross-boundary read must therefore take `caller_root` from `cwd` and `primary_root` from `CLAUDE_PROJECT_DIR`, `realpath`-normalize both, and test relative containment - isolation worktrees live INSIDE the primary root, so an unnormalized prefix test is not sufficient. Sourcing `caller_root` from `CLAUDE_PROJECT_DIR` compares the primary root against itself and the guard never fires. Read the payload's `cwd` field, never `os.getcwd()`: the two are distinct by construction - the payload field is what the abdication guard threads through to its counter path (`enforce-no-abdication.py` takes `cwd = data.get("cwd", "")` and passes it via `lg.read_counter(cwd, counter_filename)`, reaching `counter_path()` in `hooks/lib/loop_guard.py`), and test harnesses must set it explicitly. Them agreeing in one capture is not a licence to substitute one for the other.

## Spawn payload mechanics

PreToolUse hook mechanics for Agent/Task spawns: `tool_input` on a spawn call exposes `subagent_type`, `prompt`, `description`, `model` (absent - not null - when the spawner omitted it), `run_in_background`, and `isolation`; there is no env or metadata parameter, so a conductor cannot inject a marker into a subagent's payload. **That parameter list is read from the `Agent` tool's schema, not from a captured payload** - it differs from the live `Agent` capture recorded in KNW-20260707-001. `isolation` specifically HAS now been re-verified against real `Agent`-spawn payloads (project-scoped capture hook, first captured 2026-08-23; the log grows with every spawn, so the SHAPES below are the load-bearing evidence, not a pinned record count, which goes stale the next time anyone reads the live log): present with the exact string value `"worktree"` when the spawner set it, absent from `tool_input` entirely when unset - never present-with-null. `run_in_background` was absent from every captured record with `isolation` unset, consistent with present-when-set/omitted-when-unset, not evidence it is stripped from the `Agent` payload entirely. `model` and the remaining fields are still schema-derived only and still need their own re-verification before any hook gates on them.

Independent of the tool name, the top-level payload key set is CONDITIONAL on the caller, and the difference is the discriminator. Measured on Claude Code v2.1.220 (4 records, Read and Bash calls, 2 sessions):

- **Subagent call - 12 keys:** `agent_id, agent_type, cwd, effort, hook_event_name, permission_mode, prompt_id, session_id, tool_input, tool_name, tool_use_id, transcript_path`. `agent_type` is present and correct (e.g. `engineer`), so a hook may scope enforcement by subagent role.
- **Main-session call - 10 keys:** the same list MINUS `agent_id` and `agent_type` - both keys are ABSENT, not present-with-null, so read them with `.get()` and branch on absence rather than indexing.

**The absence of `agent_id`/`agent_type` is the main-session marker.** This is the same signal `enforce-shippable-edit.py` (absent `agent_id` means conductor-direct) and `enforce-orchestrator-singularity.py` (present means subagent) already rely on, now corroborated by direct capture. Never code against an unconditional 12-key list, and never read `agent_type` outside the subagent branch. `Read` is a valid matcher and fires on real Read calls issued from inside an isolation worktree; a hookable `Read` paired with a reliable `agent_type` is what makes a role-scoped read guard mechanically enforceable rather than inferred. Every list above is a point-in-time observation - re-verify per the discipline in §Fail-open on absent tool_input fields before gating on any field.

To deny a spawn, print `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}` and exit 0. To warn without blocking (an advisory nudge), use `"permissionDecision":"allow"` with a `permissionDecisionReason` - this surfaces text to the model without a human prompt and without denying; it is the mechanism behind the planning-artifact advisory hook.
