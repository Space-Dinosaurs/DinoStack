#!/usr/bin/env python3
"""
Purpose: PermissionRequest hook that refuses a subagent's Bash command when
         Claude Code is about to ask the operator about it in bypass
         permissions mode, and tells the agent whether it may rewrite it.
         Without this hook the prompt waits for the operator with no time
         limit.
         It never returns "allow", so Claude Code's safety check stays on.

Catch: 2026-12-23, Claude Code 2.1.354. A read-only loop over a zsh-only
       expansion and a `rmdir "$W/$d"` loop, both run by background
       subagents, waited 33 and 46 minutes for the operator.

Retirement: delete this hook, its install.sh and uninstall.sh entries, its
            bin/ds-doctor MANAGED_HOOK_BASENAMES entry and its docs when
            Claude Code times out or refuses these prompts by itself, or when
            the fire log (hooks/lib/enforcement_log.py) holds no deny row
            from this hook in the last 90 days.

Trigger: PermissionRequest, matcher "Bash". A live probe on 2.1.354 found
         that it fires for a background subagent in bypass mode, that the
         agent receives the message, that `agent_id` is present for a
         subagent and absent for the main session, and that
         `permission_mode` reads "bypassPermissions". A subagent's Monitor
         shell command also reaches this matcher, as a "Bash" call.

Wiring: registered by .claude/install.sh in the guarded form
        `test -f <path> && python3 <path> || exit 0`. Claude Code only.

Public API:
    main() -> None
        Reads the hook payload on stdin. Prints a deny decision, then logs one
        fire row, only when tool_name is "Bash", agent_id is a non-empty
        string and permission_mode is "bypassPermissions".

Limits: the payload does not say why Claude Code is asking, so a command
        matched by the operator's own "ask" rule is refused for subagents too.
        The message may therefore allow only a syntax fix, since a reworded
        command could slip past that rule.

Upstream deps: Python 3 stdlib only. Soft dependency on
               hooks/lib/enforcement_log.py, loaded only on a deny.

Downstream consumers: Claude Code hook runner. content/commands/ds-wrap.md
                      D.5 signal 3(b) skips the rows, as they carry
                      detail.agent_self_corrects.

Failure modes: no output and exit 0, which leaves Claude Code's own prompt in
               place, on malformed input, a missing field, any exception, or
               the kill-switch AE_SUBAGENT_PROMPT_GUARD_DISABLE=1 (read from
               the hook's environment, so set it before the session starts).
               A logging failure cannot undo a printed deny. The command text
               is never logged.

Performance: runs only when Claude Code is about to prompt.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HOOK_NAME = "deny-subagent-bash-prompt"
KILL_SWITCH = "AE_SUBAGENT_PROMPT_GUARD_DISABLE"

MESSAGE = (
    "Blocked (deny-subagent-bash-prompt): nothing ran. A safety check or the "
    "operator's own rule stopped this command. Resend it once, and only if it "
    "used zsh-only syntax, a heredoc, or variables, loops or globs in a "
    "deletion. Change only that syntax, never what the command does or how it "
    "names it: use forms bash and zsh both read, write a heredoc's file with "
    "the Write tool or plain printf, and delete by full literal path, only "
    "what your task names or you created. If it was already plain, or is "
    "refused again, do not try another spelling, a script or another tool: "
    "return blocked and name the command."
)


def _load_log_fire():
    try:
        import importlib.util as _ilu

        mod_path = Path(__file__).resolve().parent / "lib" / "enforcement_log.py"
        spec = _ilu.spec_from_file_location("enforcement_log", str(mod_path))
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.log_fire
    except Exception:
        return lambda *a, **k: None


def _should_deny(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    agent_id = data.get("agent_id")
    return (
        data.get("tool_name") == "Bash"
        and data.get("permission_mode") == "bypassPermissions"
        and isinstance(agent_id, str)
        and bool(agent_id)
    )


def main() -> None:
    if os.environ.get(KILL_SWITCH) == "1":
        return
    try:
        data = json.load(sys.stdin)
        if not _should_deny(data):
            return
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "deny", "message": MESSAGE},
            }
        }))
        sys.stdout.flush()
        _load_log_fire()(
            data, HOOK_NAME, "deny", MESSAGE,
            detail={"agent_self_corrects": True},
        )
    except Exception:
        return


if __name__ == "__main__":
    main()
