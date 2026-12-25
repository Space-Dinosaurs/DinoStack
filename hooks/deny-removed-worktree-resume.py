#!/usr/bin/env python3
"""
Purpose: PreToolUse(SendMessage) hook. Refuses a message that would resume a
         finished agent whose isolation folder is gone or being deleted, and
         tells the sender to start a new agent instead.

Catch: 2026-12-24, Claude Code 2.1.354. Claude Code deletes an agent's
       isolation folder when the agent finishes with a clean `git status` and
       no new commits. A message to that agent then resumed it in the parent
       session's own checkout, where it went on working.

Retirement: delete this hook, its install.sh and uninstall.sh entries, its
            bin/ds-doctor MANAGED_HOOK_BASENAMES entry and its docs when
            Claude Code itself refuses these resumes or recreates the folder.

Trigger: PreToolUse, matcher "SendMessage", in the main session and in
         subagents.

Wiring: registered by .claude/install.sh in the guarded form
        `test -f <path> && python3 <path> || exit 0`. Claude Code only.

Public API:
    stdin: PreToolUse JSON payload. Reads `transcript_path`, `cwd` and
           `tool_input.to`: an agent ID, an agent name, or `name [ref]`.
    stdout: a deny decision, or nothing.

Decision, first match wins, from the agent's `.meta.json` under
`<transcript_path minus .jsonl>/subagents/`:
    1. no metadata (other session, unknown name): allow
    2. unreadable metadata, or any error: allow (a lookup by name skips
       unreadable files and decides on the rest)
    3. `worktreeCleanlyRemoved`: refuse, "removed"
    4. no `worktreePath`: allow
    5. the path does not exist: refuse, "missing"
    6. not `finished`: allow
    7. the last recorded stop has `worktree.unchanged: true` and is under
       DELETING_WINDOW_S old: refuse, "deleting"
    8. otherwise: allow
    A name shared by several agents is refused only when every one is.

Upstream deps: Python 3 stdlib only. hooks/lib/enforcement_log.py (log_fire,
               resolve_primary_agentic_root). Reads the `spawn_complete` rows
               that hooks/subagent-stop-spawn-emit.js writes to the primary
               checkout's .agentic/events.jsonl, only for a refusal or case 7.

Downstream consumers: Claude Code hook runner. content/commands/ds-wrap.md
                      D.5 signal 3(b) skips the deny rows, as they carry
                      detail.agent_self_corrects.

Failure modes: no output and exit 0, which lets the message through, on
               malformed input, a missing field, any exception, or the
               kill-switch AE_RESUME_GUARD_DISABLE=1 (read from the hook's
               environment, so set it before the session starts). The
               SendMessage fields, the metadata and Claude Code's deletion
               rule are undocumented; if they change, messages go through.
               Limits: hooks/AGENTS.md. The recipient as typed and the message
               are never logged.

Performance: one small JSON read for an ID, one per agent of the session for
             a name. events.jsonl is read whole, but only for a refusal or
             case 7.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

HOOK_NAME = "deny-removed-worktree-resume"
KILL_SWITCH = "AE_RESUME_GUARD_DISABLE"
DELETING_WINDOW_S = 300
WORKTREES_DIR = "/.claude/worktrees/"

MESSAGE = (
    "Not sent: this agent's isolation folder is gone or being deleted, so "
    "resuming it could run it in this session's own checkout. Start a new "
    "agent instead, with isolation \"worktree\", on the branch that holds the "
    "old agent's work, if any. {location} Give it the task and what it needs "
    "from the old agent's report. Do not ask the user."
)
ON_BRANCH = (
    "At its last recorded finish, it had branch `{branch}` checked out at "
    "commit `{head}`; check that its work is there. "
    "If the branch is gone, start from the commit."
)
DETACHED = (
    "At its last recorded finish, it had commit `{head}` checked out with no "
    "branch; check that its work is there."
)
NOT_FOUND = (
    "No record of the branch it finished on was found; find it from the old "
    "agent's report or `git log --all`."
)


def _load_log_lib():
    import importlib.util as _ilu

    mod_path = Path(__file__).resolve().parent / "lib" / "enforcement_log.py"
    spec = _ilu.spec_from_file_location("enforcement_log", str(mod_path))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_agents(data: dict) -> list:
    """(agent id, metadata) of every agent of this session that `to` names."""
    to = data["tool_input"]["to"].strip()
    folder = Path(data["transcript_path"].removesuffix(".jsonl")) / "subagents"

    def read(path):
        meta = json.loads(path.read_text(encoding="utf-8"))
        return path.name[len("agent-"):-len(".meta.json")], meta

    if re.fullmatch(r"[A-Za-z0-9_-]+", to):
        path = folder / f"agent-{to}.meta.json"
        if path.exists():
            return [read(path)]
    name = re.sub(r"\s*\[[^\[\]]*\]$", "", to)
    agents = []
    for path in sorted(folder.glob("agent-*.meta.json")):
        try:
            agent, meta = read(path)
            if meta.get("name") == name:
                agents.append((agent, meta))
        except Exception:
            continue
    return agents


def _last_stop(agent: str, meta: dict, cwd: str) -> dict:
    path = meta.get("worktreePath") or ""
    # Resolve from the folder's own repository: the sender may be in another.
    if WORKTREES_DIR in path:
        start = path.rpartition(WORKTREES_DIR)[0]
    else:
        start = path if os.path.exists(path) else cwd
    root = _load_log_lib().resolve_primary_agentic_root(start)
    last: dict = {}
    try:
        with open(os.path.join(root, ".agentic", "events.jsonl"),
                  encoding="utf-8", errors="replace") as events:
            for line in events:
                if agent not in line or '"spawn_complete"' not in line:
                    continue
                try:
                    row = json.loads(line)
                    if (row["event"] == "spawn_complete"
                            and row["data"]["agent_id"] == agent):
                        last = row
                except (ValueError, KeyError, TypeError):
                    continue
    except FileNotFoundError:
        pass
    return last


def _worktree(stop: dict) -> dict:
    return stop.get("data", {}).get("worktree") or {}


def _is_missing(path: str) -> bool:
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    return False


def _refusal(agent: str, meta: dict, cwd: str) -> str | None:
    if meta.get("worktreeCleanlyRemoved") is True:
        return "removed"
    path = meta.get("worktreePath")
    if not path:
        return None
    if _is_missing(path):
        return "missing"
    if meta.get("finished") is not True:
        return None
    stop = _last_stop(agent, meta, cwd)
    if _worktree(stop).get("unchanged") is not True:
        return None
    stopped = datetime.datetime.fromisoformat(stop["ts"].replace("Z", "+00:00"))
    age = datetime.datetime.now(datetime.timezone.utc) - stopped
    return "deleting" if age.total_seconds() < DELETING_WINDOW_S else None


def _describe(agent: str, meta: dict, cwd: str) -> tuple:
    """(location sentence, log detail) for the one agent refused."""
    detail = {"target_agent_id": agent}
    recorded = {}
    try:
        recorded = _worktree(_last_stop(agent, meta, cwd))
    except Exception:
        pass
    path = meta.get("worktreePath") or recorded.get("path")
    if path:
        detail["worktree_path"] = path
    branch, head = recorded.get("branch"), recorded.get("head")
    if meta.get("finished") is not True or not head:
        return NOT_FOUND, detail
    detail["head"] = head
    if not branch:
        return DETACHED.format(head=head), detail
    detail["branch"] = branch
    return ON_BRANCH.format(branch=branch, head=head), detail


def main() -> None:
    if os.environ.get(KILL_SWITCH) == "1":
        return
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "SendMessage":
            return
        cwd = data.get("cwd") or os.getcwd()
        agents = _find_agents(data)
        cases = [_refusal(agent, meta, cwd) for agent, meta in agents]
        if not cases or None in cases:
            return
        location, detail = NOT_FOUND, {}
        if len(agents) == 1:
            location, detail = _describe(*agents[0], cwd)
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": MESSAGE.format(location=location),
            }
        }))
        sys.stdout.flush()
        _load_log_lib().log_fire(
            data, HOOK_NAME, "deny", f"resume refused: {cases[0]}",
            detail={"agent_self_corrects": True, **detail},
            create_dir=False,
        )
    except Exception:
        return


if __name__ == "__main__":
    main()
