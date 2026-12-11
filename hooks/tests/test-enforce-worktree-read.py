# Run with: python3 hooks/tests/test-enforce-worktree-read.py
"""
Unit tests for hooks/enforce-worktree-read.py.

Each case pipes a JSON payload (or malformed string) into the hook via
stdin, with CLAUDE_PROJECT_DIR set as an env var (never a payload field),
and asserts ALLOW (exit 0, no deny in stdout) or DENY (exit 0,
permissionDecision "deny" in stdout, reason mentions the guard + path).

The fail-open matrix is the primary invariant under test: this hook must
NEVER crash-to-block. Every case in the fail-open sections asserts
is_allow() - none of them may deny, and none may exit non-zero.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fire_log_test_helper import run_hook_with_raising_log_fire

HOOK_PATH = os.path.join(
    os.path.dirname(__file__), "..", "enforce-worktree-read.py"
)


def make_primary_and_worktree():
    """Build a fake primary checkout with a nested isolation worktree,
    mirroring the real .claude/worktrees/agent-<id> layout (worktrees live
    INSIDE the primary root). The worktree carries a `.git` FILE (not a
    directory) containing a gitdir pointer, matching real `git worktree`
    layout - this is what makes it a genuine worktree rather than an
    ordinary subdirectory. Mirrors
    hooks/tests/test-enforce-worktree-write.py's fixture of the same
    name."""
    primary = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-primary-"))
    os.makedirs(os.path.join(primary, "content"), exist_ok=True)
    with open(os.path.join(primary, "content", "foo.md"), "w", encoding="utf-8") as f:
        f.write("primary content\n")

    worktree = os.path.join(primary, ".claude", "worktrees", "agent-1")
    os.makedirs(os.path.join(worktree, "content"), exist_ok=True)
    with open(os.path.join(worktree, "content", "own.md"), "w", encoding="utf-8") as f:
        f.write("worktree content\n")
    with open(os.path.join(worktree, ".git"), "w", encoding="utf-8") as f:
        f.write("gitdir: " + os.path.join(primary, ".git", "worktrees", "agent-1") + "\n")

    return primary, worktree


def make_primary_and_ordinary_subdir():
    """Build a fake primary checkout with an ORDINARY subdirectory (no
    `.git` entry) at the same depth/shape as a real worktree, to exercise
    the false-positive path: a subagent whose cwd happens to be a plain
    repo subdirectory, never worktree-isolated."""
    primary = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-primary-"))
    os.makedirs(os.path.join(primary, "content"), exist_ok=True)
    with open(os.path.join(primary, "content", "foo.md"), "w", encoding="utf-8") as f:
        f.write("primary content\n")

    subdir = os.path.join(primary, "content", "subdir")
    os.makedirs(subdir, exist_ok=True)

    return primary, subdir


def make_primary_and_submodule():
    """Build a fake primary checkout with a SUBMODULE-shaped subdirectory:
    a `.git` FILE whose gitdir pointer contains a `/modules/` segment
    (not `/worktrees/`) - the real shape git writes for a submodule
    checkout. Must ALLOW: a submodule is not a worktree of this repo."""
    primary = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-primary-"))
    os.makedirs(os.path.join(primary, "content"), exist_ok=True)
    with open(os.path.join(primary, "content", "foo.md"), "w", encoding="utf-8") as f:
        f.write("primary content\n")

    submodule = os.path.join(primary, "vendor", "some-submodule")
    os.makedirs(submodule, exist_ok=True)
    with open(os.path.join(submodule, ".git"), "w", encoding="utf-8") as f:
        f.write(
            "gitdir: "
            + os.path.join(primary, ".git", "modules", "vendor", "some-submodule")
            + "\n"
        )

    return primary, submodule


def make_primary_and_nested_clone():
    """Build a fake primary checkout with a NESTED, fully-independent
    `git clone`/`git init`-shaped subdirectory: `.git` is a real
    DIRECTORY (not a file with a gitdir pointer). Must ALLOW: this is not
    a worktree of the primary repo at all."""
    primary = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-primary-"))
    os.makedirs(os.path.join(primary, "content"), exist_ok=True)
    with open(os.path.join(primary, "content", "foo.md"), "w", encoding="utf-8") as f:
        f.write("primary content\n")

    nested_clone = os.path.join(primary, "vendor", "nested-clone")
    os.makedirs(os.path.join(nested_clone, ".git"), exist_ok=True)

    return primary, nested_clone


def make_primary_and_unparseable_git(content: str):
    """Build a fake primary checkout with a subdirectory whose `.git` is a
    FILE, but its content does not contain a parseable `gitdir:` line (or
    is otherwise malformed). Must ALLOW: fail-open on anything
    unparseable, matching this hook's stated discipline."""
    primary = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-primary-"))
    os.makedirs(os.path.join(primary, "content"), exist_ok=True)
    with open(os.path.join(primary, "content", "foo.md"), "w", encoding="utf-8") as f:
        f.write("primary content\n")

    weird = os.path.join(primary, "weird-subdir")
    os.makedirs(weird, exist_ok=True)
    with open(os.path.join(weird, ".git"), "w", encoding="utf-8") as f:
        f.write(content)

    return primary, weird


def run_hook(
    payload: str,
    primary_root: str | None = None,
    extra_env: dict | None = None,
    cwd: str | None = None,
) -> tuple[int, str, str]:
    env = os.environ.copy()
    env.pop("AE_WORKTREE_READ_GUARD_DISABLE", None)  # clean slate per test
    if primary_root is not None:
        env["CLAUDE_PROJECT_DIR"] = primary_root
    else:
        env.pop("CLAUDE_PROJECT_DIR", None)
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(
        [sys.executable, HOOK_PATH],
        input=payload,
        env=env,
        capture_output=True,
        text=True,
        cwd=cwd or tempfile.mkdtemp(prefix="test-enforce-worktree-read-cwd-"),
    )
    return result.returncode, result.stdout, result.stderr


def is_allow(returncode: int, stdout: str) -> bool:
    if returncode != 0:
        return False
    if not stdout.strip():
        return True
    try:
        obj = json.loads(stdout)
        decision = obj.get("hookSpecificOutput", {}).get("permissionDecision", "")
        return decision != "deny"
    except Exception:
        return True  # unparseable output -> not a deny


def is_deny(returncode: int, stdout: str) -> tuple[bool, str]:
    if returncode != 0:
        return False, ""
    try:
        obj = json.loads(stdout)
        hso = obj.get("hookSpecificOutput", {})
        decision = hso.get("permissionDecision", "")
        reason = hso.get("permissionDecisionReason", "")
        return decision == "deny", reason
    except Exception:
        return False, ""


def make_payload(
    tool_name: str,
    file_path: str,
    agent_id: str | None = None,
    agent_type: str | None = None,
    cwd: str = "",
) -> str:
    obj: dict = {"tool_name": tool_name, "tool_input": {"file_path": file_path}, "cwd": cwd}
    if agent_id is not None:
        obj["agent_id"] = agent_id
    if agent_type is not None:
        obj["agent_type"] = agent_type
    return json.dumps(obj)


failed = 0
total = 0


def check_allow(label: str, payload: str, primary_root=None, extra_env=None, cwd=None) -> None:
    global failed, total
    total += 1
    rc, stdout, stderr = run_hook(payload, primary_root=primary_root, extra_env=extra_env, cwd=cwd)
    ok = is_allow(rc, stdout)
    status = "PASS" if ok else "FAIL"
    if not ok:
        failed += 1
    print(f"  [{status}] {label}")
    if not ok:
        print(f"         payload:  {payload!r}")
        print(f"         rc:       {rc}")
        print(f"         stdout:   {stdout!r}")
        print(f"         stderr:   {stderr!r}")


def check_deny(
    label: str,
    payload: str,
    primary_root=None,
    extra_env=None,
    cwd=None,
    must_contain: tuple[str, ...] = (),
) -> None:
    global failed, total
    total += 1
    rc, stdout, stderr = run_hook(payload, primary_root=primary_root, extra_env=extra_env, cwd=cwd)
    ok, reason = is_deny(rc, stdout)
    if ok:
        for token in must_contain:
            if token not in reason:
                ok = False
    status = "PASS" if ok else "FAIL"
    if not ok:
        failed += 1
    print(f"  [{status}] {label}")
    if not ok:
        print(f"         payload:  {payload!r}")
        print(f"         rc:       {rc}")
        print(f"         stdout:   {stdout!r}")
        print(f"         stderr:   {stderr!r}")
        print(f"         reason:   {reason!r}")
        print(f"         must_contain: {must_contain!r}")


PRIMARY, WORKTREE = make_primary_and_worktree()
PRIMARY_TARGET = os.path.join(PRIMARY, "content", "foo.md")
WORKTREE_OWN_TARGET = os.path.join(WORKTREE, "content", "own.md")

# ---------------------------------------------------------------------------
# 1. Main-session call (no agent_id/agent_type) reading anywhere -> ALLOW.
# ---------------------------------------------------------------------------
print("-- main-session (no agent_id/agent_type) --")
check_allow(
    "main session reading primary content -> ALLOW",
    make_payload("Read", PRIMARY_TARGET, cwd=PRIMARY),
    primary_root=PRIMARY,
)
check_allow(
    "main session reading arbitrary temp path -> ALLOW",
    make_payload("Read", os.path.join(tempfile.mkdtemp(), "x.md"), cwd=PRIMARY),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 2. Subagent whose cwd == primary root (non-isolated) -> ALLOW.
# ---------------------------------------------------------------------------
print("-- subagent not worktree-isolated (cwd == primary_root) --")
check_allow(
    "subagent cwd==primary_root reading primary content -> ALLOW",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=PRIMARY),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 3. Worktree-isolated subagent reading inside its OWN worktree -> ALLOW.
# ---------------------------------------------------------------------------
print("-- worktree-isolated subagent, own worktree -> ALLOW --")
check_allow(
    "subagent reading its own worktree file -> ALLOW",
    make_payload("Read", WORKTREE_OWN_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 4. Worktree-isolated subagent reading the PRIMARY checkout -> DENY
#    (the violation case).
# ---------------------------------------------------------------------------
print("-- worktree-isolated subagent, primary checkout -> DENY --")
check_deny(
    "subagent reading primary content while worktree-isolated -> DENY",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
    must_contain=("Worktree-read guard", PRIMARY_TARGET, "wk-1", "agent_type='engineer'"),
)

# An operator who copied the absolute path shown in the deny into the
# exemption list got an entry that never matches; the deny must name the
# relative entry instead.
check_deny(
    "deny names the relative exemption entry 'content/foo.md'",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
    must_contain=("'content/foo.md'",),
)

# agent_type must NOT appear in the deny reason when absent from the
# payload (the field is optional context, never a gate on its own).
check_deny(
    "subagent with no agent_type in payload -> DENY, reason omits agent_type=",
    json.dumps(
        {
            "tool_name": "Read",
            "agent_id": "wk-1",
            "cwd": WORKTREE,
            "tool_input": {"file_path": PRIMARY_TARGET},
        }
    ),
    primary_root=PRIMARY,
    must_contain=("Worktree-read guard", "wk-1"),
)
_rc_noat, _stdout_noat, _stderr_noat = run_hook(
    json.dumps(
        {
            "tool_name": "Read",
            "agent_id": "wk-1",
            "cwd": WORKTREE,
            "tool_input": {"file_path": PRIMARY_TARGET},
        }
    ),
    primary_root=PRIMARY,
)
total += 1
_, _reason_noat = is_deny(_rc_noat, _stdout_noat)
_ok_noat = "agent_type=" not in _reason_noat
status = "PASS" if _ok_noat else "FAIL"
if not _ok_noat:
    failed += 1
print(f"  [{status}] absent agent_type produces no agent_type= substring in deny reason")
if not _ok_noat:
    print(f"         reason: {_reason_noat!r}")

# ---------------------------------------------------------------------------
# 4b. False-positive gap: caller_root is a proper subdirectory of
#     primary_root but is NOT a genuine linked git worktree (ordinary
#     subdirectory, submodule, nested clone, or unparseable .git file) ->
#     ALLOW in every case. Mirrors
#     hooks/tests/test-enforce-worktree-write.py field-for-field.
# ---------------------------------------------------------------------------
print("-- caller_root is a subdirectory but NOT a genuine worktree -> ALLOW --")

_ORD_PRIMARY, _ORD_SUBDIR = make_primary_and_ordinary_subdir()
_ORD_TARGET = os.path.join(_ORD_PRIMARY, "content", "foo.md")
check_allow(
    "subagent cwd is an ordinary subdirectory (no .git) -> ALLOW",
    make_payload("Read", _ORD_TARGET, agent_id="wk-1", agent_type="engineer", cwd=_ORD_SUBDIR),
    primary_root=_ORD_PRIMARY,
)

_SUB_PRIMARY, _SUB_DIR = make_primary_and_submodule()
_SUB_TARGET = os.path.join(_SUB_PRIMARY, "content", "foo.md")
check_allow(
    "subagent cwd is a submodule-shaped .git file (/modules/) -> ALLOW",
    make_payload("Read", _SUB_TARGET, agent_id="wk-1", agent_type="engineer", cwd=_SUB_DIR),
    primary_root=_SUB_PRIMARY,
)

_NC_PRIMARY, _NC_DIR = make_primary_and_nested_clone()
_NC_TARGET = os.path.join(_NC_PRIMARY, "content", "foo.md")
check_allow(
    "subagent cwd is a nested independent clone (.git is a real dir) -> ALLOW",
    make_payload("Read", _NC_TARGET, agent_id="wk-1", agent_type="engineer", cwd=_NC_DIR),
    primary_root=_NC_PRIMARY,
)

_UP_PRIMARY, _UP_DIR = make_primary_and_unparseable_git("not a gitdir line at all\n")
_UP_TARGET = os.path.join(_UP_PRIMARY, "content", "foo.md")
check_allow(
    "subagent cwd has a .git file with no gitdir: line -> ALLOW",
    make_payload("Read", _UP_TARGET, agent_id="wk-1", agent_type="engineer", cwd=_UP_DIR),
    primary_root=_UP_PRIMARY,
)

_UP2_PRIMARY, _UP2_DIR = make_primary_and_unparseable_git("gitdir: /some/unrelated/path\n")
_UP2_TARGET = os.path.join(_UP2_PRIMARY, "content", "foo.md")
check_allow(
    "subagent cwd has a .git file with a gitdir: line lacking /worktrees/ or /modules/ -> ALLOW",
    make_payload("Read", _UP2_TARGET, agent_id="wk-1", agent_type="engineer", cwd=_UP2_DIR),
    primary_root=_UP2_PRIMARY,
)

# ---------------------------------------------------------------------------
# 5. Path outside the primary root entirely -> ALLOW.
# ---------------------------------------------------------------------------
print("-- outside primary root entirely -> ALLOW --")
_outside_dir = os.path.realpath(tempfile.mkdtemp())
check_allow(
    "subagent reading a path outside primary_root entirely -> ALLOW",
    make_payload(
        "Read",
        os.path.join(_outside_dir, "y.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=WORKTREE,
    ),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 6. Symlink / non-normalized path that resolves into the primary checkout
#    -> still caught (realpath normalization on all three operands).
# ---------------------------------------------------------------------------
print("-- symlink normalization -> still caught --")
_symlink_dir = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-symlink-"))
_symlink_path = os.path.join(_symlink_dir, "sneaky.md")
os.symlink(PRIMARY_TARGET, _symlink_path)
check_deny(
    "symlink pointing at primary content, read from worktree -> DENY",
    make_payload("Read", _symlink_path, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
    must_contain=("Worktree-read guard", PRIMARY_TARGET),
)

# A non-normalized path (../ segments) that resolves inside primary_root
# via the worktree itself must still be recognized as "own worktree" ->
# ALLOW. NOTE: os.path.abspath() already collapses ".." segments on its
# own, so this case does NOT by itself prove realpath() (vs. abspath())
# normalization of the TARGET operand - mutating _resolve_target's
# realpath() call to abspath() leaves this assertion green (only the
# symlink DENY case above and the null-byte fail-open case catch that
# mutation). This case exists to confirm the dotdot form resolves to the
# correct own-worktree file at all, not to pin realpath-vs-abspath
# behavior on the target operand.
_dotdot_path = os.path.join(WORKTREE, "content", "..", "content", "own.md")
check_allow(
    "dotdot-relative path resolving to own worktree file -> ALLOW",
    make_payload("Read", _dotdot_path, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 6b. Non-canonical (symlinked) primary_root and caller_root operands must
#     still be realpath-normalized before the containment test (MAJOR-3).
#     make_primary_and_worktree() derives both roots via
#     os.path.realpath(tempfile.mkdtemp(...)), so every case above hands
#     the hook already-canonical roots and cannot distinguish "the hook
#     normalizes primary_root/caller_root itself" from "the fixture
#     already did it" - stripping either os.path.realpath() call in the
#     hook (primary_root or caller_root) left all other tests green.
#     These cases pass a SYMLINK alias (lexically non-canonical) as
#     CLAUDE_PROJECT_DIR and/or the payload's cwd; the expected DENY only
#     survives if the hook re-normalizes that operand itself.
# ---------------------------------------------------------------------------
print("-- non-canonical symlink primary_root/caller_root still normalized --")
_symop_primary, _symop_worktree = make_primary_and_worktree()
_symop_target = os.path.join(_symop_primary, "content", "foo.md")

# primary_root operand is a symlink alias; caller_root operand is canonical.
_primary_alias_parent = tempfile.mkdtemp(prefix="test-wtread-primary-alias-")
_primary_alias = os.path.join(_primary_alias_parent, "primary-link")
os.symlink(_symop_primary, _primary_alias)
check_deny(
    "CLAUDE_PROJECT_DIR is a non-canonical symlink alias -> still DENY",
    make_payload("Read", _symop_target, agent_id="wk-1", agent_type="engineer", cwd=_symop_worktree),
    primary_root=_primary_alias,
    must_contain=("Worktree-read guard",),
)

# caller_root operand (payload cwd) is a symlink alias; primary_root operand
# is canonical.
_worktree_alias_parent = tempfile.mkdtemp(prefix="test-wtread-worktree-alias-")
_worktree_alias = os.path.join(_worktree_alias_parent, "worktree-link")
os.symlink(_symop_worktree, _worktree_alias)
check_deny(
    "payload cwd is a non-canonical symlink alias -> still DENY",
    make_payload("Read", _symop_target, agent_id="wk-1", agent_type="engineer", cwd=_worktree_alias),
    primary_root=_symop_primary,
    must_contain=("Worktree-read guard",),
)

# ---------------------------------------------------------------------------
# 7. Kill-switch set -> ALLOW unconditionally.
# ---------------------------------------------------------------------------
print("-- kill-switch --")
check_allow(
    "AE_WORKTREE_READ_GUARD_DISABLE=1 on an otherwise-violating read -> ALLOW",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
    extra_env={"AE_WORKTREE_READ_GUARD_DISABLE": "1"},
)

# ---------------------------------------------------------------------------
# 8. Fail-open matrix: absent/malformed tool_input, absent cwd, absent
#    CLAUDE_PROJECT_DIR, unparseable stdin.
# ---------------------------------------------------------------------------
print("-- fail-open matrix --")
check_allow("empty stdin", "", primary_root=PRIMARY)
check_allow("malformed JSON", "not-json-at-all{{{{", primary_root=PRIMARY)
check_allow("JSON but not an object", json.dumps([1, 2, 3]), primary_root=PRIMARY)
check_allow(
    "non-Read tool (Write)",
    make_payload("Write", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
)
check_allow(
    "missing tool_input",
    json.dumps({"tool_name": "Read", "agent_id": "wk-1", "agent_type": "engineer", "cwd": WORKTREE}),
    primary_root=PRIMARY,
)
check_allow(
    "missing file_path",
    json.dumps(
        {
            "tool_name": "Read",
            "agent_id": "wk-1",
            "agent_type": "engineer",
            "cwd": WORKTREE,
            "tool_input": {},
        }
    ),
    primary_root=PRIMARY,
)
check_allow(
    "blank file_path",
    json.dumps(
        {
            "tool_name": "Read",
            "agent_id": "wk-1",
            "agent_type": "engineer",
            "cwd": WORKTREE,
            "tool_input": {"file_path": "   "},
        }
    ),
    primary_root=PRIMARY,
)
check_allow(
    "absent cwd (blank string default from make_payload)",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=""),
    primary_root=PRIMARY,
)
check_allow(
    "cwd set but not a real directory",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd="/no/such/dir/at/all"),
    primary_root=PRIMARY,
)
check_allow(
    "CLAUDE_PROJECT_DIR absent from env entirely",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=None,
)
check_allow(
    "CLAUDE_PROJECT_DIR set but not a real directory",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root="/no/such/primary/dir",
)
check_allow(
    "agent_id present but blank string -> treated as absent (main session)",
    make_payload("Read", PRIMARY_TARGET, agent_id="", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
)
check_allow(
    "agent_id null -> treated as absent (main session)",
    json.dumps(
        {
            "tool_name": "Read",
            "agent_id": None,
            "agent_type": "engineer",
            "cwd": WORKTREE,
            "tool_input": {"file_path": PRIMARY_TARGET},
        }
    ),
    primary_root=PRIMARY,
)
check_allow(
    "file_path with embedded null byte -> realpath raises -> fail-open",
    make_payload(
        "Read",
        os.path.join(PRIMARY, "content", "\x00bad"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=WORKTREE,
    ),
    primary_root=PRIMARY,
)
check_allow(
    "caller_root not a subdirectory of primary_root (sibling temp dirs)",
    make_payload(
        "Read",
        PRIMARY_TARGET,
        agent_id="wk-1",
        agent_type="engineer",
        cwd=os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-sibling-")),
    ),
    primary_root=PRIMARY,
)

# ---------------------------------------------------------------------------
# 9. Config file absent -> guard still functions with an empty exemption
#    list (the primary DENY case above already ran with no config.json
#    present at all, proving this - re-assert explicitly here).
# ---------------------------------------------------------------------------
print("-- config absent -> empty exemption list, guard still functions --")
assert not os.path.exists(os.path.join(PRIMARY, ".agentic", "config.json"))
check_deny(
    "no config.json present at all -> guard still denies the violation",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    primary_root=PRIMARY,
    must_contain=("Worktree-read guard",),
)

# ---------------------------------------------------------------------------
# 10. A configured exemption suppresses an otherwise-violating read.
# ---------------------------------------------------------------------------
print("-- configured exemption suppresses an otherwise-violating read --")
_EXEMPT_PRIMARY, _EXEMPT_WORKTREE = make_primary_and_worktree()
os.makedirs(os.path.join(_EXEMPT_PRIMARY, ".agentic"), exist_ok=True)
with open(
    os.path.join(_EXEMPT_PRIMARY, ".agentic", "config.json"), "w", encoding="utf-8"
) as f:
    json.dump({"worktree_read_guard_exemptions": ["content"]}, f)
_exempt_target = os.path.join(_EXEMPT_PRIMARY, "content", "foo.md")
check_allow(
    "target under a configured exemption prefix -> ALLOW",
    make_payload("Read", _exempt_target, agent_id="wk-1", agent_type="engineer", cwd=_EXEMPT_WORKTREE),
    primary_root=_EXEMPT_PRIMARY,
)
# A sibling path that merely starts with the same characters as the exempt
# prefix but is not path-segment-aligned must NOT be exempted.
os.makedirs(os.path.join(_EXEMPT_PRIMARY, "content-internal"), exist_ok=True)
with open(
    os.path.join(_EXEMPT_PRIMARY, "content-internal", "bar.md"), "w", encoding="utf-8"
) as f:
    f.write("x")
check_deny(
    "sibling path sharing a string prefix with the exemption (not segment-aligned) -> DENY",
    make_payload(
        "Read",
        os.path.join(_EXEMPT_PRIMARY, "content-internal", "bar.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_EXEMPT_WORKTREE,
    ),
    primary_root=_EXEMPT_PRIMARY,
    must_contain=("Worktree-read guard",),
)
# Malformed config.json (not JSON) -> fail-open toward empty exemptions,
# guard still functions.
_MALFORMED_PRIMARY, _MALFORMED_WORKTREE = make_primary_and_worktree()
os.makedirs(os.path.join(_MALFORMED_PRIMARY, ".agentic"), exist_ok=True)
with open(
    os.path.join(_MALFORMED_PRIMARY, ".agentic", "config.json"), "w", encoding="utf-8"
) as f:
    f.write("not-json-at-all{{{{")
check_deny(
    "malformed config.json -> empty exemption list, guard still denies",
    make_payload(
        "Read",
        os.path.join(_MALFORMED_PRIMARY, "content", "foo.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_MALFORMED_WORKTREE,
    ),
    primary_root=_MALFORMED_PRIMARY,
    must_contain=("Worktree-read guard",),
)

# ---------------------------------------------------------------------------
# Installed DinoStack methodology tree nested inside the primary checkout
# (bootstrap.sh's default `$(pwd)/DinoStack`): a Read through the installed
# skill dir realpaths into primary_root and must ALLOW; every other
# primary-checkout read stays denied.
# ---------------------------------------------------------------------------
print("-- installed methodology tree nested in the primary checkout --")


def make_nested_install(primary: str, install: str) -> tuple[str, str]:
    """Fake HOME whose agentic config names `install` as repo_dir and whose
    ~/.claude/skills/dinostack/references symlinks into it."""
    os.makedirs(os.path.join(install, ".git"), exist_ok=True)
    refs = os.path.join(install, "content", "references")
    os.makedirs(refs, exist_ok=True)
    with open(os.path.join(refs, "ref.md"), "w", encoding="utf-8") as f:
        f.write("reference\n")
    with open(os.path.join(install, "README.md"), "w", encoding="utf-8") as f:
        f.write("readme\n")
    home = os.path.realpath(tempfile.mkdtemp(prefix="test-wtread-home-"))
    os.makedirs(os.path.join(home, ".agentic"), exist_ok=True)
    with open(
        os.path.join(home, ".agentic", "agentic-engineering-config.json"),
        "w",
        encoding="utf-8",
    ) as f:
        json.dump({"repo_dir": install}, f)
    skill = os.path.join(home, ".claude", "skills", "dinostack")
    os.makedirs(skill, exist_ok=True)
    os.symlink(refs, os.path.join(skill, "references"))
    return home, os.path.join(skill, "references", "ref.md")


_NI_PRIMARY, _NI_WORKTREE = make_primary_and_worktree()
_NI_INSTALL = os.path.join(_NI_PRIMARY, "DinoStack")
_NI_HOME, _NI_SKILL_REF = make_nested_install(_NI_PRIMARY, _NI_INSTALL)
check_allow(
    "Read via installed skill dir into nested install's content/ -> ALLOW",
    make_payload("Read", _NI_SKILL_REF, agent_id="wk-1", agent_type="engineer", cwd=_NI_WORKTREE),
    primary_root=_NI_PRIMARY,
    extra_env={"HOME": _NI_HOME},
)
check_deny(
    "nested install: non-install primary-checkout read still DENY",
    make_payload(
        "Read",
        os.path.join(_NI_PRIMARY, "content", "foo.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_NI_WORKTREE,
    ),
    primary_root=_NI_PRIMARY,
    extra_env={"HOME": _NI_HOME},
    must_contain=("Worktree-read guard",),
)
check_deny(
    "nested install: install file outside content/ and skill dir still DENY",
    make_payload(
        "Read",
        os.path.join(_NI_INSTALL, "README.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_NI_WORKTREE,
    ),
    primary_root=_NI_PRIMARY,
    extra_env={"HOME": _NI_HOME},
    must_contain=("Worktree-read guard",),
)
_NI_INNER_WORKTREE = os.path.join(_NI_INSTALL, ".claude", "worktrees", "agent-2")
os.makedirs(_NI_INNER_WORKTREE, exist_ok=True)
with open(os.path.join(_NI_INNER_WORKTREE, ".git"), "w", encoding="utf-8") as f:
    f.write("gitdir: " + os.path.join(_NI_PRIMARY, ".git", "worktrees", "agent-2") + "\n")
check_deny(
    "worktree under the nested install: install content/ read still DENY",
    make_payload(
        "Read",
        os.path.join(_NI_INSTALL, "content", "references", "ref.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_NI_INNER_WORKTREE,
    ),
    primary_root=_NI_PRIMARY,
    extra_env={"HOME": _NI_HOME},
    must_contain=("Worktree-read guard",),
)
_SELF_PRIMARY, _SELF_WORKTREE = make_primary_and_worktree()
_SELF_HOME, _ = make_nested_install(_SELF_PRIMARY, _SELF_PRIMARY)
check_deny(
    "install IS the primary checkout: primary content/ read still DENY",
    make_payload(
        "Read",
        os.path.join(_SELF_PRIMARY, "content", "foo.md"),
        agent_id="wk-1",
        agent_type="engineer",
        cwd=_SELF_WORKTREE,
    ),
    primary_root=_SELF_PRIMARY,
    extra_env={"HOME": _SELF_HOME},
    must_contain=("Worktree-read guard",),
)

# ---------------------------------------------------------------------------
# fire-log integration: a DENY action must append a well-formed line to
# <cwd>/.agentic/.enforcement-fires.jsonl; a main-session ALLOW (agent_id
# absent) must write nothing.
# ---------------------------------------------------------------------------
print("-- fire-log integration --")
total += 1
# The fire-log helper reads cwd from the PAYLOAD's cwd field, and the
# guard's own containment predicate ALSO requires that same cwd to be a
# genuine worktree-isolated subdirectory of primary_root - so the fire-log
# write necessarily lands under WORKTREE/.agentic/, not an arbitrary
# unrelated temp dir. Use a fresh isolated worktree fixture so this case
# does not share fire-log state with the earlier DENY assertions above.
_fire_primary, _fire_worktree = make_primary_and_worktree()
_fire_target = os.path.join(_fire_primary, "content", "foo.md")
_fire_log_path = os.path.join(_fire_worktree, ".agentic", ".enforcement-fires.jsonl")

_fire_payload = json.dumps(
    {
        "tool_name": "Read",
        "agent_id": "wk-1",
        "agent_type": "engineer",
        "cwd": _fire_worktree,
        "tool_input": {"file_path": _fire_target},
    }
)
rc, stdout, stderr = run_hook(_fire_payload, primary_root=_fire_primary, cwd=_fire_worktree)
ok = os.path.exists(_fire_log_path)
if ok:
    with open(_fire_log_path, "r", encoding="utf-8") as f:
        _fire_lines = [json.loads(ln) for ln in f if ln.strip()]
    ok = (
        len(_fire_lines) == 1
        and _fire_lines[0].get("hook") == "enforce-worktree-read"
        and _fire_lines[0].get("decision") == "deny"
    )
status = "PASS" if ok else "FAIL"
if not ok:
    failed += 1
print(f"  [{status}] deny writes a fire-log line")
if not ok:
    print(f"         rc={rc} stdout={stdout!r} stderr={stderr!r}")

# Main-session ALLOW (agent_id absent) -> no fire-log line written.
total += 1
_main_payload = json.dumps(
    {"tool_name": "Read", "cwd": _fire_worktree, "tool_input": {"file_path": _fire_target}}
)
run_hook(_main_payload, primary_root=_fire_primary, cwd=_fire_worktree)
try:
    with open(_fire_log_path, "r", encoding="utf-8") as f:
        _fire_lines_after = [json.loads(ln) for ln in f if ln.strip()]
    ok = len(_fire_lines_after) == 1  # unchanged
except Exception:
    ok = False
status = "PASS" if ok else "FAIL"
if not ok:
    failed += 1
print(f"  [{status}] main-session allow writes nothing additional")

# ---------------------------------------------------------------------------
# Raising log_fire() must NOT suppress the deny decision (same regression
# pattern as test-enforce-shippable-edit.py's Critical fix).
# ---------------------------------------------------------------------------
print("-- raising log_fire cannot suppress the deny decision --")
total += 1
_rc_rf, _stdout_rf, _stderr_rf = run_hook_with_raising_log_fire(
    "enforce-worktree-read.py",
    make_payload("Read", PRIMARY_TARGET, agent_id="wk-1", agent_type="engineer", cwd=WORKTREE),
    extra_env={"CLAUDE_PROJECT_DIR": PRIMARY},
)
ok = _rc_rf == 0 and not is_allow(_rc_rf, _stdout_rf)
status = "PASS" if ok else "FAIL"
if not ok:
    failed += 1
print(f"  [{status}] raising log_fire cannot suppress the deny decision")
if not ok:
    print(f"         stdout: {_stdout_rf!r}")
    print(f"         stderr: {_stderr_rf[-500:]!r}")

print()
if failed == 0:
    print(f"All {total} tests passed.")
    sys.exit(0)
else:
    print(f"{failed}/{total} tests FAILED.")
    sys.exit(1)
