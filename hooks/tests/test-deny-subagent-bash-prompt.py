# Run with: python3 hooks/tests/test-deny-subagent-bash-prompt.py
"""
Tests for hooks/deny-subagent-bash-prompt.py. Each case pipes a
PermissionRequest payload, shaped like one captured live on Claude Code
2.1.354, into the hook as a subprocess. Most commands in REFUSED and PROMPTS
were sent live from the main session in bypass mode; the others combine parts
that were sent separately. main() runs every test_* function and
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

REFUSED = [
    'x=$(cat list.txt); for f in ${(f)x}; do echo "line: $f"; done',
    'echo "${(f)$(cat list.txt)}"',
    'x=/a/b.txt; echo ${${x%.txt}##*/}',
    'echo "${$(echo abcdef)#abc}"',
    'v=(a b); echo ${v[(I)b]}',
    'v=(a b); echo ${v:#a}',
    'x=abc; echo "it\'s ${(U)x}"',
    'cat <<EOF\nuse ${(f)x} here\nEOF',
    COMMAND,
    'W=$PWD/work; d=d1; if true; then /bin/rmdir "${W}/${d}"; fi',
    'W=$PWD/work; rmdir "$W"/*',
    'W=$PWD/work; rmdir "$W"/{d1,d2}',
    'W=$PWD/work; rmdir "$W/"',
    '(cd work && rm -f *)',
    'rmdir work/*/',
]
# From the fourth on, each also names a form that is only quoted text. The last
# two have a heredoc the hook does not parse.
PROMPTS = [
    'rmdir /Users',
    'rmdir ..',
    'rmdir "$PWD"',
    "rmdir ..; echo 'use ${(f)x} here'",
    'rmdir ..; echo "literal \\${(f)x}; rmdir $W/$d"',
    'rmdir .. # ${(f)x}',
    'cat <<\'EOF\'\nfor d in a b; do rmdir "$W/$d"; done; ${(f)x}\nEOF\nrmdir ..',
    "cat <<'END-X'\n${(f)x}\nEND-X\nrmdir ..",
    "cat <<'A' <<'B'\none\nA\n${(f)x}\nB\nrmdir ..",
]


def _repo_dir():
    d = tempfile.mkdtemp(prefix="test-subagent-prompt-")
    for name in (".git", ".agentic", ".claude", "home"):
        os.makedirs(os.path.join(d, name))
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


def _main(repo, command, **overrides):
    return _payload(repo, drop=["agent_id", "agent_type"],
                    tool_input={"command": command}, **overrides)


def _run(payload, repo, kill="", hook=HOOK_PATH, entrypoint="cli"):
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    home = os.path.join(repo, "home")
    env = dict(os.environ, **{KILL_SWITCH: kill, "HOME": home,
                              "CLAUDE_CONFIG_DIR": home,
                              "CLAUDE_PROJECT_DIR": repo,
                              "CLAUDE_CODE_ENTRYPOINT": entrypoint})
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
    for rule in ("operator's own rule", "rewrite that part and resend it once",
                 "neither what the command does", "bash and zsh both read",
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


def test_subagent_monitor_command_is_denied():
    repo = _repo_dir()
    r = _run(_payload(repo, tool_name="Monitor"), repo)
    assert r.stdout, r
    assert _decision(r.stdout)["behavior"] == "deny", r


def test_main_session_syntax_is_refused_and_logged_as_a_deny():
    for command in REFUSED:
        repo = _repo_dir()
        r = _run(_main(repo, command), repo)
        assert r.stdout, command
        decision = _decision(r.stdout)
        assert decision["behavior"] == "deny", (command, decision)
        for rule in ("only that syntax changed", "Keep every program it runs"):
            assert rule in decision["message"], (rule, decision)
        assert "return blocked" not in decision["message"], decision
        log = _fire_log(repo)
        rows = [json.loads(line) for line in log.splitlines()]
        assert [row["decision"] for row in rows] == ["deny"], rows
        assert rows[0]["detail"] == {"agent_self_corrects": True}, rows
        assert "agent_id" not in rows[0], rows


def _assert_one_prompt_row(repo, payload, suggestions, reason):
    r = _run(payload, repo)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (payload, r)
    rows = [json.loads(line) for line in _fire_log(repo).splitlines()]
    assert len(rows) == 1, (payload, rows)
    assert rows[0].pop("ts"), rows
    assert rows[0] == {
        "hook": "deny-subagent-bash-prompt", "decision": "prompt",
        "reason": reason, "session_id": "test-session",
        **({"agent_id": payload["agent_id"]} if payload.get("agent_id") else {}),
        "detail": {"tool": payload["tool_name"],
                   "permission_mode": payload["permission_mode"],
                   "permission_suggestions": suggestions},
    }, rows


def test_main_session_plain_command_prompts_and_leaves_one_row():
    for command in PROMPTS:
        repo = _repo_dir()
        _assert_one_prompt_row(
            repo, _main(repo, command), "empty",
            "Claude Code safety check or operator ask rule")


def test_ask_rule_command_prompts_and_leaves_one_row():
    for command in ("git status --short",
                    "git status --short; x=ab; echo ${(U)x}"):
        repo = _repo_dir()
        payload = _main(repo, command)
        del payload["permission_suggestions"]
        _assert_one_prompt_row(repo, payload, "absent", "operator ask rule")


def _refused_with_rules(rules, command=REFUSED[0], where=".claude/settings.json",
                        text=None):
    repo = _repo_dir()
    with open(os.path.join(repo, where), "w", encoding="utf-8") as f:
        f.write(text or json.dumps({"permissions": {"ask": rules}}))
    r = _run(_main(repo, command), repo)
    assert (r.returncode, r.stderr) == (0, ""), r
    rows = [json.loads(line) for line in _fire_log(repo).splitlines()]
    assert [row["decision"] for row in rows] == ["deny" if r.stdout else "prompt"], rows
    return bool(r.stdout)


def test_ask_rule_that_may_apply_keeps_the_prompt():
    shuf = "x=LIST.TXT; shuf -n 1 ${(L)x}"
    for rule in ("Bash(shuf:*)", "Bash(shuf *)", "Bash", "Bash(*)", "Bash(sh*)",
                 "Monitor(shuf:*)"):
        assert not _refused_with_rules([rule], shuf), rule
    for where in ("home/settings.json", ".claude/settings.local.json"):
        assert not _refused_with_rules(["Bash(shuf:*)"], shuf, where), where
    assert not _refused_with_rules([], text="not json {")
    for rule in ("Bash(git status *)", "Bash(shu:*)", "Read(./x)"):
        assert _refused_with_rules([rule], shuf), rule


def test_ask_rule_in_the_primary_checkout_applies_in_a_worktree():
    primary, worktree = _repo_dir(), _repo_dir()
    os.makedirs(os.path.join(primary, ".git", "worktrees", "w"))
    os.rmdir(os.path.join(worktree, ".git"))
    with open(os.path.join(worktree, ".git"), "w") as f:
        f.write(f"gitdir: {primary}/.git/worktrees/w\n")
    with open(os.path.join(primary, ".claude", "settings.local.json"), "w") as f:
        json.dump({"permissions": {"ask": ["Bash(rmdir *)"]}}, f)
    r = _run(_main(worktree, COMMAND), worktree)
    assert (r.returncode, r.stdout) == (0, ""), r


def test_prompt_row_goes_to_the_home_log_when_the_project_has_none():
    repo = _repo_dir()
    os.rmdir(os.path.join(repo, ".agentic"))
    r = _run(_main(repo, "rmdir .."), repo)
    assert (r.returncode, r.stdout) == (0, ""), r
    assert not os.path.exists(os.path.join(repo, ".agentic"))
    rows = _fire_log(os.path.join(repo, "home")).splitlines()
    assert [json.loads(row)["decision"] for row in rows] == ["prompt"], rows


def test_refusal_row_goes_to_the_home_log_when_the_project_has_none():
    repo = _repo_dir()
    os.rmdir(os.path.join(repo, ".agentic"))
    for payload in (_payload(repo), _main(repo, COMMAND)):
        r = _run(payload, repo)
        assert _decision(r.stdout)["behavior"] == "deny", r
    assert not os.path.exists(os.path.join(repo, ".agentic"))
    rows = _fire_log(os.path.join(repo, "home")).splitlines()
    assert [json.loads(row)["decision"] for row in rows] == ["deny"] * 2, rows


def test_other_modes_and_tools_prompt_and_leave_one_row():
    offered = [{"type": "addRules", "rules": [{"ruleContent": "secret"}]}]
    for overrides in ({"permission_mode": "default"},
                      {"permission_mode": "plan"},
                      {"tool_name": "WebFetch"}):
        repo = _repo_dir()
        _assert_one_prompt_row(
            repo, _payload(repo, permission_suggestions=offered, **overrides),
            "offered", "not stated by Claude Code")


def test_headless_session_logs_no_prompt():
    repo = _repo_dir()
    r = _run(_main(repo, "rmdir .."), repo, entrypoint="sdk-cli")
    assert (r.returncode, r.stdout) == (0, ""), r
    assert _fire_log(repo) == ""


def test_unusual_payloads_leave_the_prompt_in_place():
    repo = _repo_dir()
    cases = [
        _payload(repo, agent_id=""),
        _payload(repo, agent_id=None),
        _payload(repo, drop=["permission_mode"]),
        _payload(repo, drop=["tool_name"]),
        _payload(repo, drop=["agent_id"], tool_input=None),
        _payload(repo, drop=["agent_id"], tool_input={"command": 7}),
        "not json {",
        "[1, 2]",
        "",
    ]
    for case in cases:
        r = _run(case, repo)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (case, r)


def test_kill_switch_turns_off_the_refusal_and_the_log():
    repo = _repo_dir()
    for payload in (_payload(repo), _main(repo, COMMAND), _main(repo, "rmdir ..")):
        r = _run(payload, repo, kill="1")
        assert (r.returncode, r.stdout) == (0, ""), r
    assert _fire_log(repo) == ""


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
