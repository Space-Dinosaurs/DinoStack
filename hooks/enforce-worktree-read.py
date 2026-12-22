#!/usr/bin/env python3
"""
Purpose: PreToolUse hook that detects a worktree-isolated subagent reading a
         file from the PRIMARY checkout instead of its own isolation
         worktree. A subagent branched via `isolation: "worktree"` is meant
         to reason only against the files inside its own worktree branch;
         a `Read` that reaches into the primary checkout defeats isolation
         silently - the agent reasons against files that are not in its
         branch, and the defect surfaces much later as "why did this
         engineer act on code that isn't in its diff?" (DS-150). This
         converts that prose expectation into a mechanical PreToolUse
         gate, mirroring how enforce-orchestrator-singularity.py and
         enforce-shippable-edit.py backstop their own prose invariants.

         Design is pinned by live payload measurement (Claude Code
         v2.1.220, 4 records, 2 sessions, Read + Bash) - see
         hooks/AGENTS.md sections "Spawn payload mechanics" and "Worktree
         isolation scope" for the full measured-fact record this hook
         implements:
         - The top-level payload key set is CONDITIONAL on caller: a
           subagent call carries agent_id/agent_type, a main-session call
           does not carry either key at all (absent, not null). The
           ABSENCE of agent_id/agent_type is the main-session marker.
         - For a worktree-isolated subagent, the payload's `cwd` field is
           the agent's OWN worktree root; `CLAUDE_PROJECT_DIR` (an env var,
           not a payload field) is the PRIMARY checkout root. The two are
           complementary, never interchangeable - caller_root always comes
           from the payload's cwd, never from CLAUDE_PROJECT_DIR and never
           from os.getcwd().
         - Isolation worktrees live INSIDE the primary root, so a naive
           unnormalized prefix test on the two roots is not sufficient;
           all three operands (target, caller_root, primary_root) are
           realpath-normalized before the containment test.
         - A proper-subdirectory `caller_root` is NOT by itself proof of
           worktree isolation: an ordinary repo subdirectory, a
           submodule, and an independent nested clone are all proper
           subdirectories too, and none of them are worktree-isolated.
           This hook additionally requires caller_root's `.git` entry to
           match the genuine-linked-worktree shape (gitdir pointer
           containing `/worktrees/`) via the shared
           hooks/lib/git_worktree.py::is_git_worktree() helper before
           treating caller_root as isolated - otherwise it fails open
           (ALLOW), matching this hook's narrow-never-widen discipline.
           Ported from enforce-worktree-write.py's `_is_git_worktree()`
           (PR #736) so both hooks share identical semantics.

         Accepted limitations (intentional, not oversights):
         - Only fires on the `Read` tool. Grep, Glob, and Bash (e.g. `cat
           <primary path>`) are not guarded by this hook; scope was fixed
           by the ticket to Read (the only tool confirmed as a working
           PreToolUse matcher for this purpose by live capture). Bash in
           particular is an equally unguarded read path and should not be
           assumed covered.
         - Config-driven exemption list ships EMPTY - no built-in entries.
           A prior upstream handoff for this ticket carried an rclone.conf
           exemption that does not exist in this repo and was deliberately
           dropped (grep -rn rclone content/ returns zero here).
         - Kill-switch: AE_WORKTREE_READ_GUARD_DISABLE=1 disables the guard
           entirely (fail-open before stdin is even read).

Trigger: PreToolUse on tool_name == "Read".

Public API: Run as a Claude Code PreToolUse hook (matcher: "Read"). Reads
            JSON from stdin, writes hookSpecificOutput JSON to stdout only
            when denying, exits 0 always.

Upstream deps: Python 3 stdlib only (json, os, sys, pathlib, importlib.util).
               Reads CLAUDE_PROJECT_DIR from the process environment (the
               primary checkout root, per Claude Code hooks docs). Reads
               an optional exemption list from
               <CLAUDE_PROJECT_DIR>/.agentic/config.json's
               "worktree_read_guard_exemptions" key (a list of strings,
               each a path prefix relative to the primary root; matching
               is a normalized-path prefix test). Absent/malformed config
               is treated as an empty exemption list. On the deny path
               only, reads repo_dir from
               ~/.agentic/agentic-engineering-config.json (fallback
               ~/DinoStack) to locate the installed methodology tree.
               Also a soft-
               dependency on the sibling hooks/lib/enforcement_log.py
               fire-logging helper (dynamic import, fails open to a no-op)
               and on hooks/lib/git_worktree.py's is_git_worktree()
               (dynamic import, fails open to "not a worktree" -> ALLOW),
               and hooks/lib/worker_reservation.py on the deny path of a
               `cross-repo-engineer`.

Downstream consumers: Claude Code hook runner (PreToolUse event for Read).
                      Wired via ~/.claude/settings.json by .claude/
                      install.sh (one matcher block: "Read"). Documented
                      in hooks/AGENTS.md §Entry points,
                      content/references/delegation-detail.md §Worktree-
                      read hook (DS-150), and (pointer only, canonical
                      mechanics stay in delegation-detail.md)
                      content/sections/02-delegation.md. The
                      worktree_read_guard_exemptions config key and the
                      AE_WORKTREE_READ_GUARD_DISABLE kill-switch are not
                      both documented at every site below - each site
                      covers only what its own scope calls for: README.md
                      :226 and docs/configuration-reference.md document
                      BOTH; content/references/risk-config-and-tiers.md
                      documents BOTH; docs/safe-configuration.md documents
                      the kill-switch ONLY; content/references/
                      conventions-detail.md, docs/components.md, and
                      content/commands/ds-init-project.md document the
                      config key ONLY; docs/index.html documents the
                      kill-switch ONLY.

Failure modes: FAIL-OPEN IS THE WHOLE POINT. Every failure mode below
               resolves to sys.exit(0) with no deny output:
    - Kill-switch (AE_WORKTREE_READ_GUARD_DISABLE=1): fail-open
      immediately, before reading stdin.
    - Malformed/empty stdin, JSON that is not an object: fail-open.
    - Non-Read tool_name: passthrough (exit 0).
    - agent_id absent or blank at the TOP LEVEL (a main-session call, per
      the measured absence-is-the-marker rule): fail-open (ALLOW) -
      never gate on inferred session capability, only on payload facts.
    - Missing/non-dict tool_input, missing/blank file_path: fail-open.
    - CLAUDE_PROJECT_DIR unset/blank, or not a real directory: fail-open
      (cannot resolve primary_root).
    - cwd (payload field) unset/blank, or not a real directory: fail-open
      (cannot resolve caller_root).
    - caller_root == primary_root (a subagent that is NOT worktree-
      isolated, e.g. a foreground non-worktree spawn): fail-open (ALLOW) -
      there is no isolation boundary to defeat.
    - caller_root not a proper subdirectory of primary_root (an
      unexpected topology): fail-open (ALLOW) - the "isolation worktrees
      live inside the primary root" assumption does not hold, so this
      hook has nothing reliable to enforce.
    - caller_root IS a proper subdirectory of primary_root but is NOT a
      genuine linked git worktree per is_git_worktree() (an ordinary
      subdirectory, a submodule, or an independent nested clone): fail-
      open (ALLOW) - there is no worktree-isolation boundary to defeat.
    - target path resolution raises (e.g. embedded null byte): fail-open
      (caught by the outer try/except).
    - target resolves outside primary_root entirely: fail-open - not
      this hook's concern, no isolation boundary is at stake.
    - target resolves inside caller_root (the agent's own worktree):
      fail-open (ALLOW) - this is exactly what isolation intends.
    - target matches a configured exemption prefix: fail-open (ALLOW).
    - target resolves inside the installed DinoStack methodology tree
      (`<repo_dir>/content` or `<repo_dir>/.claude/skills/dinostack`)
      when that install is a proper subdirectory of primary_root and does
      not contain caller_root: ALLOW (see _install_methodology_roots).
    - agent_type is `cross-repo-engineer` and the target is inside the
      checkout its live reservation names: ALLOW. If that lookup fails, the
      rules above decide.
    - Any other unexpected exception anywhere in the body: caught by the
      outer try/except, fail-open.
               The single deny path requires ALL of: no kill-switch, valid
               JSON, tool_name == "Read", agent_id present (subagent),
               valid tool_input.file_path, a resolvable primary_root, a
               resolvable caller_root that is a proper subdirectory of
               primary_root AND a genuine linked git worktree per
               is_git_worktree() (genuine worktree isolation), a target
               inside primary_root but NOT inside caller_root, no
               matching exemption, and not inside the installed
               methodology tree.

Performance: < 2 ms per call (in-memory JSON parse, a handful of path
             operations, one optional small JSON config read, one small
             `.git` file read at most via the dynamically-imported
             hooks/lib/git_worktree.py::is_git_worktree(), no network).
             Measured end-to-end (including interpreter startup) is ~37 ms
             per invocation; unlike its Task/Write-matched siblings, this
             hook is registered on the highest-frequency tool in the repo
             (Read), so its per-call cost is paid far more often.
"""

# Kill-switch + recovery:
#   To temporarily disable this guard:
#     1. Set AE_WORKTREE_READ_GUARD_DISABLE=1 in your environment, then
#        restart Claude Code so the hook process inherits the variable.
#     2. Alternatively, remove the "enforce-worktree-read" entry from the
#        Read PreToolUse block in ~/.claude/settings.json, then restart.
#   To re-enable: unset the variable (or re-run .claude/install.sh).
#
# agent_id / agent_type semantics (per official Claude Code hooks docs,
# https://code.claude.com/docs/en/hooks, corroborated by live payload
# capture recorded in hooks/AGENTS.md §Spawn payload mechanics):
#   "Present only when the hook fires inside a subagent call."
#   - Main/conductor session: agent_id AND agent_type are ABSENT from the
#     payload (not present-with-null).
#   - Subagent session (e.g. a worktree-isolated engineer Worker):
#     agent_id and agent_type are PRESENT.
#   Therefore: a deny candidate exists only when agent_id is present (non-
#   blank string) at the TOP LEVEL of the parsed JSON (NOT inside
#   tool_input). agent_type is read ONLY inside that same subagent branch
#   (never evaluated unconditionally) and is carried into the deny reason
#   as context; it does not itself gate the decision in this version.

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

_START = time.monotonic()


def _load_is_git_worktree():
    """Dynamic import of the shared hooks/lib/git_worktree.py helper,
    mirroring _load_log_fire()'s pattern (avoids a hard package-relative
    import so this hook stays runnable when invoked as a bare script by
    the Claude Code hook runner). Falls back to a function that always
    returns False (fail-open: treats caller_root as NOT a worktree, which
    routes to this hook's ALLOW branch) if the sibling module cannot be
    loaded."""
    try:
        import importlib.util as _ilu

        here = Path(__file__).resolve().parent
        mod_path = here / "lib" / "git_worktree.py"
        spec = _ilu.spec_from_file_location("git_worktree", str(mod_path))
        mod = _ilu.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)
        return mod.is_git_worktree
    except Exception:
        return lambda *a, **k: False


DENY_MESSAGE_TEMPLATE = (
    "Worktree-read guard: this worktree-isolated subagent (agent_id={agent_id!r}"
    "{agent_type_suffix}) read {path}, which resolves inside the PRIMARY "
    "checkout ({primary_root}) rather than this agent's own worktree "
    "({caller_root}). Reading outside your own worktree defeats isolation - "
    "act only on the files inside your own branch. If this file is genuinely "
    "needed, ask the conductor to include its content in your spawn brief, "
    "or ask an operator to add the entry {exempt_entry!r} (paths there are "
    "relative to the primary checkout) to worktree_read_guard_exemptions "
    "in <primary_root>/.agentic/config.json."
)


def _load_log_fire():
    """Best-effort dynamic import of the shared fire-logging helper.

    Falls back to a no-op when the sibling module cannot be loaded (missing
    file, syntax error, snapshot copy drift) - fire-logging is additive
    telemetry, never a hard dependency of the enforcement decision itself.

    Called lazily from inside the deny branch (never at module scope) so
    the overwhelming majority of invocations - every silent allow - never
    read, compile, or exec this file at all.
    """
    try:
        import importlib.util as _ilu

        here = Path(__file__).resolve().parent
        mod_path = here / "lib" / "enforcement_log.py"
        spec = _ilu.spec_from_file_location("enforcement_log", str(mod_path))
        mod = _ilu.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)
        return mod.log_fire
    except Exception:
        return lambda *a, **k: None


def _load_exemptions(primary_root: str) -> list:
    """Read the config-driven exemption list. Ships empty - no built-in
    entries. Absent/malformed config.json is treated as [] (never raises).

    Each entry is a path prefix relative to primary_root; a target whose
    normalized-relative-path starts with an exempt prefix (path-segment
    aware, not a raw string prefix) is allowed even when it would otherwise
    be a cross-boundary violation.
    """
    config_path = os.path.join(primary_root, ".agentic", "config.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        raw = config.get("worktree_read_guard_exemptions", [])
        if not isinstance(raw, list):
            return []
        return [str(e).strip() for e in raw if isinstance(e, str) and e.strip()]
    except Exception:
        return []


def _is_exempt(rel_target: str, exemptions: list) -> bool:
    """Path-segment-aware prefix match: rel_target == prefix, or
    rel_target starts with prefix + os.sep. Prevents a prefix like "docs"
    from wrongly matching "docs-internal"."""
    for prefix in exemptions:
        norm_prefix = prefix.strip(os.sep)
        if not norm_prefix:
            continue
        if rel_target == norm_prefix or rel_target.startswith(
            norm_prefix + os.sep
        ):
            return True
    return False


def _install_methodology_roots(primary_root: str, caller_root: str) -> list:
    """Realpaths of the installed DinoStack methodology tree that a
    worktree-isolated agent may Read even though they sit inside
    primary_root: `<repo_dir>/content` and
    `<repo_dir>/.claude/skills/dinostack`, the targets that
    `~/.claude/skills/dinostack/...` pointers in agent definitions resolve
    to. repo_dir is `repo_dir` from
    ~/.agentic/agentic-engineering-config.json when `<repo_dir>/.git`
    exists, else ~/DinoStack when `~/DinoStack/.git` exists. This is
    narrower than scripts/lib/repo-dir.sh's resolve_repo_dir, which
    accepts any path inside a git repo.

    Catches: an install nested inside the consumer's checkout (bootstrap.sh
    clones to `$(pwd)/DinoStack` by default) makes every methodology
    reference realpath into primary_root, so the guard denied reads the
    agent has no worktree copy of. Retires when no agent definition points
    at the installed tree.

    Returns [] (no allowance) when the install lies outside primary_root
    (already allowed), contains caller_root, or cannot be resolved. The
    caller_root test covers the install being primary_root itself
    (developing DinoStack, where the worktree carries its own copy) and a
    worktree placed under a nested install, whose own files must not be
    read from the install's primary copy.
    """
    home = os.path.expanduser("~")
    repo_dir = ""
    try:
        with open(
            os.path.join(home, ".agentic", "agentic-engineering-config.json"),
            "r",
            encoding="utf-8",
        ) as f:
            config = json.load(f)
        if isinstance(config, dict) and isinstance(config.get("repo_dir"), str):
            repo_dir = config["repo_dir"].strip()
    except Exception:
        repo_dir = ""
    if not (repo_dir and os.path.exists(os.path.join(repo_dir, ".git"))):
        repo_dir = os.path.join(home, "DinoStack")
        if not os.path.exists(os.path.join(repo_dir, ".git")):
            return []
    install_root = os.path.realpath(repo_dir)
    if _relpath_or_none(install_root, primary_root) is None:
        return []
    if _relpath_or_none(caller_root, install_root) is not None:
        return []
    return [
        os.path.join(install_root, "content"),
        os.path.join(install_root, ".claude", "skills", "dinostack"),
    ]


def _resolve_target(file_path: str, cwd: str) -> str:
    """Join a relative file_path against cwd (when cwd is provided), then
    realpath-normalize. May raise (e.g. embedded null byte) - callers must
    catch."""
    if not os.path.isabs(file_path):
        joined = os.path.join(cwd, file_path) if cwd else file_path
    else:
        joined = file_path
    return os.path.realpath(joined)


def _relpath_or_none(target: str, root: str):
    """Return the relpath of target under root, or None if target is not
    contained in root (including target == root, which returns '.')."""
    rel = os.path.relpath(target, root)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        return None
    return rel


CROSS_REPO_ROLE = "cross-repo-engineer"


def _is_cross_repo_role(value) -> bool:
    """The harness accepts other cases and separators for an agent type."""
    return isinstance(value, str) and re.sub(r"[\W_]", "", value).casefold() == CROSS_REPO_ROLE.replace("-", "")


def _in_reserved_checkout(data: dict, target: str) -> bool:
    """Whether a linked cross-repository worker is reading its own checkout.
    Any failure means no, so today's rule decides."""
    if not _is_cross_repo_role(data.get("agent_type")):
        return False
    try:
        import importlib.util as _ilu

        path = Path(__file__).resolve().parent / "lib" / "worker_reservation.py"
        spec = _ilu.spec_from_file_location("worker_reservation", str(path))
        reservations = _ilu.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(reservations)
        reservations.set_deadline(_START + 3)
        checkout = reservations.worker_checkout(reservations.claude_caller(data, CROSS_REPO_ROLE))
        return _relpath_or_none(target, str(checkout)) is not None
    except Exception:
        return False


def main() -> None:
    # Kill-switch: fail-open immediately before touching stdin.
    if os.environ.get("AE_WORKTREE_READ_GUARD_DISABLE") == "1":
        sys.exit(0)

    try:
        try:
            data = json.load(sys.stdin)
        except Exception:
            sys.exit(0)

        if not isinstance(data, dict):
            sys.exit(0)

        if data.get("tool_name") != "Read":
            sys.exit(0)

        # agent_id present (non-empty string) at the TOP LEVEL means this
        # is a subagent call - only subagents can violate worktree
        # isolation, so a main-session call always allows.
        agent_id = data.get("agent_id")
        if not (isinstance(agent_id, str) and agent_id.strip()):
            sys.exit(0)

        # agent_type is read ONLY inside this subagent branch, per the
        # measured payload rule - it is absent on a main-session call and
        # must never be evaluated unconditionally.
        agent_type = data.get("agent_type")
        agent_type_suffix = ""
        if isinstance(agent_type, str) and agent_type.strip():
            agent_type_suffix = ", agent_type=" + repr(agent_type.strip())

        tool_input = data.get("tool_input")
        if not isinstance(tool_input, dict):
            sys.exit(0)

        file_path = tool_input.get("file_path")
        if not (isinstance(file_path, str) and file_path.strip()):
            sys.exit(0)
        file_path = file_path.strip()

        # primary_root: CLAUDE_PROJECT_DIR only - never the payload cwd.
        raw_primary = os.environ.get("CLAUDE_PROJECT_DIR", "")
        if not (isinstance(raw_primary, str) and raw_primary.strip()):
            sys.exit(0)
        if not os.path.isdir(raw_primary):
            sys.exit(0)
        primary_root = os.path.realpath(raw_primary)

        # caller_root: the payload's cwd field only - never CLAUDE_PROJECT_DIR
        # (that would compare primary_root against itself) and never
        # os.getcwd() (the payload field is authoritative even where the two
        # happen to agree in a given capture).
        raw_cwd = data.get("cwd", "")
        if not (isinstance(raw_cwd, str) and raw_cwd.strip()):
            sys.exit(0)
        if not os.path.isdir(raw_cwd):
            sys.exit(0)
        caller_root = os.path.realpath(raw_cwd)

        if caller_root == primary_root:
            # Subagent is not worktree-isolated - no isolation boundary to
            # defeat.
            sys.exit(0)

        rel_caller = _relpath_or_none(caller_root, primary_root)
        if rel_caller is None or rel_caller == os.curdir:
            # caller_root is not (or is trivially) inside primary_root -
            # the "worktrees live inside the primary root" assumption this
            # hook relies on does not hold here. Fail open.
            sys.exit(0)

        # caller_root being a proper subdirectory of primary_root is NOT
        # by itself proof of worktree isolation - an ordinary repo
        # subdirectory, a submodule, or an independent nested clone are
        # all proper subdirectories too. Require the genuine-linked-
        # worktree shape before treating caller_root as isolated.
        if not _load_is_git_worktree()(caller_root):
            sys.exit(0)

        # Resolve the read target. Any failure here is caught by the outer
        # except -> fail-open.
        target = _resolve_target(file_path, raw_cwd)

        rel_target = _relpath_or_none(target, primary_root)
        if rel_target is None:
            # Target is outside the primary root entirely - not this
            # hook's concern.
            sys.exit(0)

        rel_of_target_in_caller = _relpath_or_none(target, caller_root)
        if rel_of_target_in_caller is not None:
            # Target is inside the agent's own worktree - exactly what
            # isolation intends.
            sys.exit(0)

        exemptions = _load_exemptions(primary_root)
        if _is_exempt(rel_target, exemptions):
            sys.exit(0)

        for root in _install_methodology_roots(primary_root, caller_root):
            if _relpath_or_none(target, root) is not None:
                sys.exit(0)

        if _in_reserved_checkout(data, target):
            sys.exit(0)

        # Violation: target is inside primary_root, outside caller_root,
        # and caller_root is a genuine worktree-isolated subdirectory of
        # primary_root.
        deny_reason = DENY_MESSAGE_TEMPLATE.format(
            agent_id=agent_id,
            agent_type_suffix=agent_type_suffix,
            path=target,
            primary_root=primary_root,
            caller_root=caller_root,
            exempt_entry=rel_target,
        )
        # Decision print comes FIRST, unconditionally. Telemetry is loaded
        # and called only after the decision has reached stdout, and is
        # wrapped in its own try/except so a raising log_fire (e.g. a
        # signature mismatch from a half-applied lib snapshot) can never
        # suppress or follow this deny - see hooks/lib/enforcement_log.py
        # manifest "Failure modes".
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": deny_reason,
                    }
                }
            )
        )
        try:
            _load_log_fire()(data, "enforce-worktree-read", "deny", deny_reason)
        except Exception:
            pass
        sys.exit(0)

    except Exception:
        # Defense-in-depth: any unexpected error exits 0 (fail-open). This
        # is the same discipline enforce-shippable-edit.py's predecessor
        # got wrong.
        sys.exit(0)


if __name__ == "__main__":
    main()
