#!/usr/bin/env python3
"""
Purpose: After a context compaction, make the conductor reload the DinoStack
         skill before it acts. This file holds the only copy of the reload
         text.

Catch (failure prevented): after a compaction the conductor keeps working
       without its delegation and risk rules, because the compacted context
       keeps little or none of the skill body. The reload text alone was
       measured at 1/2 on Claude Code: in failing trial 9d799837 the text sat
       in the system blob and a Bash call ran first. The one-shot PreToolUse
       deny closes that gap.

Retirement: once the harness re-attaches the full skill after compaction,
            or the methodology moves into a system-resident channel that
            survives compaction, delete:
            - this file and hooks/tests/test-compact-skill-reload.py;
            - the .claude/install.sh SessionStart "compact" and PreToolUse "*"
              blocks, and both .claude/uninstall.sh remove_hook lines, with
              bin/tests/test_install_compact_skill_reload.sh;
            - .codex/hooks/compact-skill-reload.sh, its SessionStart and
              PreToolUse groups in .codex/config/hooks.json, the Contains line
              in .codex/install.sh, and its entries and checks in
              bin/tests/test_codex_hooks_resolve.sh,
              bin/tests/test_codex_worker_hook.py,
              bin/tests/test_codex_parity_guard.py and
              scripts/test/test_codex_skills.py;
            - .pi/extensions/dinostack/compact-reload.js, its registration, and
              hooks/tests/test-pi-compact-reload.js;
            - the bin/ds-team AE_COMPACT_RELOAD_DISABLE line and its assertion
              in bin/tests/test_agentic_team.py;
            - the bin/ds-doctor MANAGED_HOOK_BASENAMES entry, the "compact-reload"
              entry in bin/tests/test_agentic_machine_state_registry.py, and
              the compact-skill-reload.py caller note in
              hooks/lib/enforcement_log.py;
            - the docs: hooks/AGENTS.md rows and notes, the
              docs/configuration-reference.md installer bullet and
              AE_COMPACT_RELOAD_DISABLE env row, docs/safe-configuration.md,
              docs/index.html (note and kill-switch card), ADAPTERS.md,
              .claude/README.md and .codex/README.md;
            - the ~/.agentic/compact-reload/ directory on each machine.

Public API: python3 hooks/compact-skill-reload.py <adapter>
            adapter: claude | codex | pi. Reads the hook JSON payload on
            stdin to EOF (2 s total deadline); always exits 0.
            AE_COMPACT_RELOAD_DISABLE=1 makes every branch silent.

Behavior:
    Compact branch (claude, codex: SessionStart `source` "compact"; pi:
    `hook_event_name` "PostCompact"). Prints BASE only when the payload is a
    JSON object with no subagent key (SUBAGENT_KEYS) set, the project at the
    payload `cwd` (else the process cwd) is active for the adapter per
    memory_discovery._active, and the adapter's skill file exists. claude and
    codex print SessionStart hookSpecificOutput JSON; pi prints plain text.
    When claude or codex print and `session_id` matches SESSION_ID, it also
    writes the empty marker ~/.agentic/compact-reload/<session_id>, after
    pruning entries older than PRUNE_SECONDS (never this session's marker).
    Claude and Codex append the scoped milestone when available.

    PreToolUse branch (claude, codex). Silent, marker left in place, when a
    subagent key is set; on codex when `agent_type` is present or `review_only`
    is true; for an agent launch (claude Agent or Task, codex spawn_agent);
    for a claude Skill call with no `skill` field; or when no marker exists
    for this session. A marker older than MARKER_MAX_AGE is removed and
    treated as absent, so a deny never follows long after the compaction it
    names. A skill load claims the marker silently: claude
    Skill(dinostack) or a Read whose real path is the skill file; codex any
    call whose serialized input names SKILL.md and `dinostack-codex` not
    followed by "-". Any other call claims the marker and, if the claim wins,
    prints a PreToolUse deny with reason DENY and logs it through
    lib/enforcement_log.py. A claim is an os.rename, because on
    APFS every concurrent unlink can report success.

Upstream deps: Python 3.9+ stdlib; sibling hooks/memory_discovery.py;
    hooks/lib/enforcement_log.py (optional, loaded only on a deny); git
    (optional - a failure falls back to cwd).

Downstream consumers: .claude/install.sh (SessionStart matcher "compact", and
    PreToolUse "*" behind a shell fast-path), .codex/hooks/compact-skill-reload.sh
    (SessionStart matcher "compact", and PreToolUse with no matcher),
    .pi/extensions/dinostack/compact-reload.js (session_compact), and
    bin/ds-team, which sets AE_COMPACT_RELOAD_DISABLE=1 for its workers.

Failure modes: any error, malformed or late stdin, or unknown adapter prints
    nothing and leaves the tool call to run. A failed marker write still
    prints BASE; the gate just does not fire. Side effects: the per-session
    marker files under ~/.agentic/compact-reload/ and at most one deny per
    compaction. Calls issued in the same response as the denied call still
    run.

Performance: the claude and codex shell front ends start Python on a
    PreToolUse call only when a marker named in the payload exists, so a
    session with no pending reload pays one directory listing. When Python
    runs: a bounded stdin read, a few stat calls; the compact branch adds one
    git call and a directory scan for pruning.
"""

import json
import os
import re
import select
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from memory_discovery import ERRORS, _active, worktree
except Exception:
    sys.exit(0)

# Copied from the tuple in memory_discovery.session_start.
SUBAGENT_KEYS = ("agent_id", "parent_session_id", "parent_id", "subagent_id")
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{8,128}")
PRUNE_SECONDS = 7 * 24 * 3600
MARKER_MAX_AGE = 3600
STDIN_DEADLINE = 2.0
CODEX_CORE_SKILL = re.compile(r"dinostack-codex(?!-)")

BASE = (
    "DINOSTACK COMPACT RELOAD: the conversation was just compacted. "
    "Make your next tool call {i}, on its own, then continue the task."
)
DENY = "This tool call was blocked and did not run. " + BASE
RETEST = (
    " Re-test every unanswered question the summary carries against the stop "
    "conditions: decide and report any that none admits; never act on the rest."
)


def _skill(adapter):
    home = Path.home()
    if adapter == "claude":
        base = os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CLAUDE_CONFIG_DIR") or str(home / ".claude")
        return Path(base) / "skills" / "dinostack" / "SKILL.md"
    if adapter == "codex":
        return home / ".agents" / "skills" / "dinostack-codex" / "SKILL.md"
    base = os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("PI_CODING_AGENT_DIR") or str(home / ".pi" / "agent")
    return Path(base) / "skills" / "dinostack" / "SKILL.md"


def _instruction(adapter, skill):
    if adapter == "claude":
        return "invoke the `dinostack` skill with the Skill tool"
    return "read " + str(skill)


def _marker_dir():
    return Path.home() / ".agentic" / "compact-reload"


def _session(event):
    sid = event.get("session_id")
    if isinstance(sid, str) and SESSION_ID.fullmatch(sid):
        return sid
    return None


def _is_subagent(event):
    return any(event.get(key) is not None for key in SUBAGENT_KEYS)


def reload_context(adapter, event):
    if adapter not in ("claude", "codex", "pi") or not isinstance(event, dict):
        return None
    if _is_subagent(event):
        return None
    if adapter == "pi":
        if event.get("hook_event_name") != "PostCompact":
            return None
    elif event.get("source") != "compact":
        return None
    cwd = event.get("cwd") or os.getcwd()
    try:
        root = worktree(cwd)
    except ERRORS:
        root = None
    if not _active(root or Path(cwd), adapter):
        return None
    skill = _skill(adapter)
    if not skill.is_file():
        return None
    return BASE.format(i=_instruction(adapter, skill)) + RETEST, root


def write_marker(sid):
    directory = _marker_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - PRUNE_SECONDS
        for entry in directory.iterdir():
            if entry.name == sid:
                continue
            try:
                if entry.lstat().st_mtime < cutoff:
                    entry.unlink()
            except OSError:
                pass
        (directory / sid).touch()
        return True
    except OSError:
        return False


def _live_marker(sid):
    marker = _marker_dir() / sid
    try:
        if time.time() - marker.stat().st_mtime <= MARKER_MAX_AGE:
            return marker.is_file()
        marker.unlink()
    except OSError:
        pass
    return False


def claim(sid):
    marker = _marker_dir() / sid
    taken = marker.with_name("%s.%d.claim" % (sid, os.getpid()))
    try:
        os.rename(marker, taken)
    except OSError:
        return False
    try:
        taken.unlink()
    except OSError:
        pass
    return True


def _is_launch(adapter, name):
    if name in ("Agent", "Task"):
        return True
    return adapter == "codex" and name.endswith("spawn_agent")


def _same_file(path, skill):
    try:
        return os.path.realpath(os.path.expanduser(path)) == os.path.realpath(str(skill))
    except (TypeError, ValueError):
        return False


def gate(adapter, event):
    """Return the deny reason for this PreToolUse call, or None to stay silent."""
    if adapter not in ("claude", "codex") or not isinstance(event, dict) or _is_subagent(event):
        return None
    if adapter == "codex" and ("agent_type" in event or event.get("review_only") is True):
        return None
    name = event.get("tool_name")
    if not isinstance(name, str) or _is_launch(adapter, name):
        return None
    sid = _session(event)
    if sid is None or not _live_marker(sid):
        return None
    tool_input = event.get("tool_input")
    skill = _skill(adapter)
    if adapter == "claude":
        if name == "Skill":
            requested = tool_input.get("skill") if isinstance(tool_input, dict) else None
            if not isinstance(requested, str):
                return None
            loads = requested == "dinostack"
        else:
            path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
            loads = name == "Read" and isinstance(path, str) and _same_file(path, skill)
    else:
        serialized = json.dumps(tool_input)
        loads = "SKILL.md" in serialized and CODEX_CORE_SKILL.search(serialized) is not None
    if not claim(sid) or loads:
        return None
    return DENY.format(i=_instruction(adapter, skill))


def _log_deny(event, reason):
    try:
        import importlib.util

        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "enforcement_log.py")
        spec = importlib.util.spec_from_file_location("enforcement_log", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.log_fire(event, "compact-skill-reload", "deny", reason)
    except Exception:
        pass


def read_stdin():
    fd = sys.stdin.fileno()
    end = time.monotonic() + STDIN_DEADLINE
    chunks = []
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return None
        ready, _, _ = select.select([fd], [], [], left)
        if not ready:
            return None
        chunk = os.read(fd, 65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def main():
    if len(sys.argv) != 2 or os.environ.get("AE_COMPACT_RELOAD_DISABLE") == "1":
        return
    adapter = sys.argv[1]
    raw = read_stdin()
    if not raw:
        return
    event = json.loads(raw)
    if isinstance(event, dict) and event.get("hook_event_name") == "PreToolUse":
        reason = gate(adapter, event)
        if reason:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }}))
            sys.stdout.flush()
            _log_deny(event, reason)
        return
    context = reload_context(adapter, event)
    if not context:
        return
    text, root = context
    if adapter == "pi":
        print(text)
        return
    sid = _session(event)
    if sid:
        write_marker(sid)
    if sid and root and event.get("cwd"):
        try:
            from lib.task_checkpoint import recover

            text += recover(adapter, event, root)
        except Exception:
            # Optional task recovery must never suppress the skill reload.
            pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
