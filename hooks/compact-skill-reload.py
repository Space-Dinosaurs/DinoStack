#!/usr/bin/env python3
"""
Purpose: After a context compaction, tell the conductor to reload the
         DinoStack skill. This file holds the only copy of the reload text.

Catch (failure prevented): after a mid-turn auto-compaction the conductor
       keeps working without its delegation and risk rules, because the
       compacted context keeps little or none of the skill body.

Retirement: delete this hook, its adapter registrations, its uninstall
            removals, its bin/ds-doctor MANAGED_HOOK_BASENAMES entry and its
            docs rows once the harness re-attaches the full skill after
            compaction, or the methodology moves into a system-resident
            channel that survives compaction.

Public API: python3 hooks/compact-skill-reload.py <adapter>
            adapter: claude | codex | pi. Reads the hook JSON payload on
            stdin; always exits 0.

Behavior: emits only when every condition holds, otherwise prints nothing:
    - the payload is a JSON object with no subagent key (SUBAGENT_KEYS) set;
    - claude, codex: `source` is "compact" (SessionStart);
      pi: `hook_event_name` is "PostCompact";
    - the project at the payload `cwd` (else the process cwd) is active for
      the adapter, per memory_discovery._active;
    - the adapter's skill file exists.
    claude and codex print SessionStart hookSpecificOutput JSON; pi prints the
    plain text.

Upstream deps: Python 3.9+ stdlib; sibling hooks/memory_discovery.py; git
    (optional - a failure falls back to cwd).

Downstream consumers: .claude/install.sh (SessionStart matcher "compact"),
    .codex/hooks/compact-skill-reload.sh (SessionStart matcher "compact"),
    .pi/extensions/dinostack/compact-reload.js (session_compact).

Failure modes: any error, malformed stdin or unknown adapter prints nothing.

Performance: one bounded stdin read (1 s select, one os.read), one git call,
    a few small file reads.
"""

import json
import os
import select
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from memory_discovery import ERRORS, _active, worktree
except Exception:
    sys.exit(0)

# Copied from the tuple in memory_discovery.session_start.
SUBAGENT_KEYS = ("agent_id", "parent_session_id", "parent_id", "subagent_id")

TEXT = (
    "DINOSTACK COMPACT RELOAD: the conversation was just compacted. If the DinoStack methodology "
    "was guiding this session before compaction, its full text is no longer in context: {i} "
    "before your next action, then continue the task."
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
        return "invoke the `dinostack` skill again with the Skill tool"
    return "read " + str(skill)


def reload_text(adapter, event):
    if adapter not in ("claude", "codex", "pi") or not isinstance(event, dict):
        return None
    if any(event.get(key) is not None for key in SUBAGENT_KEYS):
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
        root = Path(cwd)
    if not _active(root, adapter):
        return None
    skill = _skill(adapter)
    if not skill.is_file():
        return None
    return TEXT.format(i=_instruction(adapter, skill))


def main():
    if len(sys.argv) != 2:
        return
    ready, _, _ = select.select([sys.stdin], [], [], 1.0)
    if not ready:
        return
    text = reload_text(sys.argv[1], json.loads(os.read(sys.stdin.fileno(), 65536)))
    if not text:
        return
    if sys.argv[1] == "pi":
        print(text)
    else:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
