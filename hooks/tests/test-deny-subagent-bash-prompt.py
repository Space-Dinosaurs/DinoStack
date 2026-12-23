# Run with: python3 hooks/tests/test-deny-subagent-bash-prompt.py
"""
Tests for hooks/deny-subagent-bash-prompt.py. Each case pipes a
PermissionRequest payload, shaped like one captured live on Claude Code
2.1.354, into the hook as a subprocess. main() runs every test_* function and
exits 1 if any raises AssertionError.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

HOOK_BASENAME = "deny-subagent-bash-prompt.py"
HOOK_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), HOOK_BASENAME
)
KILL_SWITCH = "AE_SUBAGENT_PROMPT_GUARD_DISABLE"
COMMAND = 'W=$PWD/work; for d in d1 d2; do rmdir "$W/$d"; done'


def _repo_dir():
    d = tempfile.mkdtemp(prefix="test-subagent-prompt-")
    os.makedirs(os.path.join(d, ".git"))
    return d


def _payload(repo, drop=(), **overrides):
    p = {
        "session_id": "test-session",
        "cwd": repo,
        "permission_mode": "bypassPermissions",
        "agent_id": "a3b77cbdcd39f81f8",
        "agent_type": "general-purpose",
        "hook_event_name": "PermissionRequest",
        "tool_name": "Bash",
        "tool_input": {"command": COMMAND},
        "permission_suggestions": [],
    }
    p.update(overrides)
    for key in drop:
        del p[key]
    return p


def _run(payload, repo, kill="", hook=HOOK_PATH):
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    env = dict(os.environ, **{KILL_SWITCH: kill})
    return subprocess.run(
        [sys.executable, hook], input=stdin, capture_output=True,
        text=True, cwd=repo, env=env,
    )


def _fire_log(repo):
    path = os.path.join(repo, ".agentic", ".enforcement-fires.jsonl")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def _decision(stdout):
    out = json.loads(stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PermissionRequest", out
    return out["decision"]


def test_subagent_bypass_bash_is_denied_and_logged_without_the_command():
    repo = _repo_dir()
    r = _run(_payload(repo), repo)
    assert r.returncode == 0, r
    decision = _decision(r.stdout)
    assert decision["behavior"] == "deny", decision
    for rule in ("operator's own rule", "Resend it once, and only if",
                 "never what the command does", "bash and zsh both read",
                 "literal path, only what your task names or you created",
                 "already plain, or is refused again", "return blocked"):
        assert rule in decision["message"], (rule, decision)
    log = _fire_log(repo)
    rows = [json.loads(line) for line in log.splitlines()]
    assert len(rows) == 1, rows
    assert rows[0]["hook"] == "deny-subagent-bash-prompt", rows
    assert rows[0]["decision"] == "deny", rows
    assert rows[0]["detail"] == {"agent_self_corrects": True}, rows
    assert "$W/$d" not in log, log


def test_every_other_case_leaves_the_prompt_in_place():
    repo = _repo_dir()
    cases = [
        _payload(repo, drop=["agent_id"]),
        _payload(repo, agent_id=""),
        _payload(repo, agent_id=None),
        _payload(repo, drop=["permission_mode"]),
        _payload(repo, permission_mode="default"),
        _payload(repo, permission_mode="acceptEdits"),
        _payload(repo, permission_mode="auto"),
        _payload(repo, permission_mode="plan"),
        _payload(repo, drop=["tool_name"]),
        _payload(repo, tool_name="Write"),
        _payload(repo, tool_name="AskUserQuestion"),
        "not json {",
        "[1, 2]",
        "",
    ]
    for case in cases:
        r = _run(case, repo)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (case, r)
    assert _fire_log(repo) == ""


def test_kill_switch_leaves_the_prompt_in_place():
    repo = _repo_dir()
    r = _run(_payload(repo), repo, kill="1")
    assert (r.returncode, r.stdout) == (0, ""), r


def test_logging_failure_still_denies():
    repo = _repo_dir()
    hook = shutil.copy(HOOK_PATH, repo)
    os.makedirs(os.path.join(repo, "lib"))
    with open(os.path.join(repo, "lib", "enforcement_log.py"), "w") as f:
        f.write("def log_fire(*a, **k):\n    raise TypeError\n")
    r = _run(_payload(repo), repo, hook=hook)
    assert r.returncode == 0, r
    assert _decision(r.stdout)["behavior"] == "deny", r


def main():
    tests = [
        (name, fn) for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  [PASS] {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  [FAIL] {name}: {exc!r}")
    if failed:
        print(f"{failed} of {len(tests)} test(s) FAILED.")
        sys.exit(1)
    print(f"All {len(tests)} tests passed.")
    sys.exit(0)


if __name__ == "__main__":
    main()
