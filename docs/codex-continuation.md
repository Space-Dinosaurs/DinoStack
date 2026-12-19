# Continuing authorized work in Codex

A directive covers the requested outcome. After a local commit, tool upgrade
or side task, keep working on the remaining authorized steps. If a step needs
approval, finish independent steps while waiting. Pause when asked, when the
outcome is complete or when every remaining step has a genuine blocker.

## Enable and verify

1. Update DinoStack and run `bash .codex/install.sh` from its checkout for
   the intended Codex profile. Reinstalling refreshes both the snapshot and
   registrations. A checkout update alone can leave old hooks installed.
2. In an active DinoStack project, merge `"abdication_guard_enabled": true`
   into the existing `.agentic/config.json`. Projects already using this
   setting for Claude also opt into Codex after the adapter upgrade. Project
   opt-out still takes precedence.
3. Review the new UserPromptSubmit and Stop commands in the client you use.
   Honor its hook trust and permission settings. Start a fresh session.
4. Run `ds-doctor` inside the project. Inspect `codex_continuation` in its
   output or JSON findings. For a redirected profile, use the same
   `AGENTIC_CONFIG_DIR` or `CODEX_HOME` as the client, in that precedence
   order. The default profile is `~/.codex`.

| Finding | Meaning |
| --- | --- |
| `enabled=false` | The project, activation settings or environment disabled the check. |
| `hooks=disabled` | A hook setting explicitly disables the integration. |
| `submit` or `stop` is `missing`, `changed` or `duplicate` | Inspect the selected profile and reinstall the managed registration if appropriate. |
| `snapshot=missing` or `snapshot=stale` | An installed wrapper or Python dependency is absent or differs from this checkout. |
| `trust=unverified` | The doctor checks installed files. Only the client can establish effective runtime trust. |
| `observed=unobserved` | No recent matching session receipt is visible. An ordinary terminal may lack the session ID. |
| `observed=submitted` | The prompt hook recorded a turn. |
| `observed=stopped` | The Stop handler processed a matching turn and allowed it to end. |
| `observed=block_requested` | The hook requested a continuation. Verify that another model pass actually ran in the client. |

An OK result reports static readiness. It cannot prove either that the current
client loaded the hooks or that a previous client honored a decision.
A new prompt can replace the previous turn's observation. The doctor never
grants trust or changes these settings, including with `--fix`.

## Track independent steps

For a task with two runnable steps and one that needs approval, the main
session can record the counts and then update them as work progresses.

```sh
ds-continuation set --runnable 2 --blocked 1
ds-continuation status
ds-continuation set --runnable 0 --blocked 1
```

At this point the assistant should explain the specific blocker. After
approval, update the counts for the approved work. When the requested outcome
is complete, clear the outstanding counts. During a side request such as an
export, `status` shows the temporary counts even if Stop requests a retry.
Use `done` to restore the main goal's inherited counts. After resuming the main
goal, `done` clears those counts. If the entire goal was completed during a
side request, explicitly use `set --runnable 0 --blocked 0`.

```sh
ds-continuation set --runnable 1 --blocked 0
ds-continuation done
```

Run these commands in the original session and worktree. They use
`CODEX_THREAD_ID` or `CODEX_SESSION_ID`. Never invent an ID or increase
permissions to write state. If tracking is unavailable, keep the remaining
work in context. The CLI exits 1 with `status=unavailable` and a bounded
`reason` when it cannot use the tracker.

| Reason | Meaning |
| --- | --- |
| `guard-disabled`, `inactive-project` | The guard or methodology is off. |
| `worktree-unavailable`, `config-unavailable`, `profile-unavailable` | The project, settings or private profile could not be resolved. |
| `no-session`, `no-turn`, `expired` | The client supplied no session ID, no matching prompt was recorded or its receipt expired. |
| `inactive-turn` | This turn permits no count updates. |
| `state-unavailable`, `handoff-unavailable` | A private receipt or count exchange was inaccessible, busy or invalid. |

The hooks keep the turn identity, retry limit, current and inherited counts in
the selected profile's `dinostack-continuation/` directory. In a workspace-write
sandbox the CLI needs read access to this profile and write access to
`/tmp/dinostack-continuation-<uid>/`, a private directory owned by the current
user. It hands off only counts and a hash bound to the profile, worktree,
session and turn. The hook consumes the handoff on Stop or the next prompt.
It ignores state older than 24 hours and cleans up stale handoffs on a
best-effort basis. A sandbox that denies temporary writes may return
`unavailable`. Leave the sandbox intact. The guard does not store prompt or
reply text. The separate continuity writer may still record the last
assistant message.

## Limits and rollback

The guard requests at most one additional pass per matching turn. A
continuation grants no new authority for spending, irreversible actions,
additional scope or access. Explicit cancellation, pauses and requests for
status alone should end the turn. A question or example cannot authorize a
change. If a reply promises unrequested work, correct the promise or identify
the missing decision. Continue only work the operator separately authorized.

In a read-only sandbox the handoff can fail. When the profile receipt is
available, wording alone can still catch a clear first-person commitment,
even for one step, or a side-task milestone after a request to proceed.
This check can miss implicit unfinished work or misread a summary. The client must send
matching main-session events with usable session and turn IDs and support a
Stop decision. Test the CLI and desktop client independently.

Claude's language-pattern guard, output style and other lifecycle hooks are
separate integrations. This Codex guard does not add Claude's delegation,
worktree, session-end or subagent checks. A Claude output-style warning
does not diagnose Codex enforcement.

To disable the guard temporarily, launch the client with
`AE_ABDICATION_GUARD_DISABLE=1`. To disable it for the project, set
`abdication_guard_enabled` to `false` or remove it. This shared setting also
affects Claude. Start a fresh session and verify the result with `ds-doctor`.
The normal Codex continuity writer remains available.
