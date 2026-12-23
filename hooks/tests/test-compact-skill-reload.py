# Run with: python3 hooks/tests/test-compact-skill-reload.py
"""
Tests for hooks/compact-skill-reload.py. Every case runs the hook as a
subprocess against a scratch HOME and a scratch git repo.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "compact-skill-reload.py")
TOKEN = "DINOSTACK COMPACT RELOAD"
SCRATCH = tempfile.mkdtemp(prefix="csr-test-")
HOME = os.path.join(SCRATCH, "home")
SKILLS = {
    "claude": os.path.join(HOME, ".claude", "skills", "dinostack", "SKILL.md"),
    "codex": os.path.join(HOME, ".agents", "skills", "dinostack-codex", "SKILL.md"),
    "pi": os.path.join(HOME, ".pi", "agent", "skills", "dinostack", "SKILL.md"),
}
INSTRUCTIONS = {
    "claude": "invoke the `dinostack` skill with the Skill tool",
    "codex": "read " + SKILLS["codex"],
    "pi": "read " + SKILLS["pi"],
}
FAILURES = []
SID = "session-0001"
MARKERS = os.path.join(HOME, ".agentic", "compact-reload")


def check(name, condition):
    print(("PASS: " if condition else "FAIL: ") + name)
    if not condition:
        FAILURES.append(name)


def make_repo(name, agents_md=None):
    root = os.path.join(SCRATCH, name)
    os.makedirs(root)
    subprocess.run(["git", "init", "-q", root], check=True)
    if agents_md is not None:
        with open(os.path.join(root, "AGENTS.md"), "w", encoding="utf-8") as f:
            f.write(agents_md)
    return os.path.realpath(root)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def run(adapter, stdin, env_extra=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("AGENTIC_CONFIG_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR")}
    env["HOME"] = HOME
    env.update(env_extra or {})
    args = [sys.executable, HOOK] + ([adapter] if adapter is not None else [])
    result = subprocess.run(args, input=stdin, env=env, capture_output=True, text=True, timeout=20)
    return result.returncode, result.stdout


def payload(adapter, repo, **extra):
    if adapter == "pi":
        event = {"hook_event_name": "PostCompact", "cwd": repo}
    else:
        event = {"hook_event_name": "SessionStart", "source": "compact", "cwd": repo, "session_id": SID}
    event.update(extra)
    return json.dumps(event)


def base(adapter):
    return ("DINOSTACK COMPACT RELOAD: the conversation was just compacted. "
            "Make your next tool call " + INSTRUCTIONS[adapter]
            + ", on its own, then continue the task.")


RETEST = (" Re-test every unanswered question the summary carries against the stop "
          "conditions: decide and report any that none admits; never act on the rest.")


def expected(adapter):
    text = base(adapter) + RETEST
    if adapter == "pi":
        return text + "\n"
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}) + "\n"


def silent(name, adapter, stdin, env_extra=None):
    rc, out = run(adapter, stdin, env_extra)
    check(name + " (exit 0, no output)", rc == 0 and out == "")


def marker(sid=SID):
    return os.path.join(MARKERS, sid)


def clear_markers():
    shutil.rmtree(MARKERS, ignore_errors=True)


def tool(adapter, repo, name, tool_input, **extra):
    event = {"hook_event_name": "PreToolUse", "cwd": repo, "session_id": SID,
             "tool_name": name, "tool_input": tool_input}
    event.update(extra)
    return json.dumps(event)


def deny_output(adapter):
    reason = "This tool call was blocked and did not run. " + base(adapter)
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}}) + "\n"


def arm(adapter, repo):
    clear_markers()
    rc, out = run(adapter, payload(adapter, repo))
    return rc == 0 and TOKEN in out and os.path.isfile(marker())


def gated(name, adapter, repo, tool_name, tool_input, **extra):
    """Armed session: the call is denied once and the marker is consumed."""
    armed = arm(adapter, repo)
    rc, out = run(adapter, tool(adapter, repo, tool_name, tool_input, **extra))
    check(name + " (denied, marker consumed)",
          armed and rc == 0 and out == deny_output(adapter) and not os.path.exists(marker()))


def released(name, adapter, repo, tool_name, tool_input, **extra):
    """Armed session: the call is a skill load, so it runs and the marker is consumed."""
    armed = arm(adapter, repo)
    rc, out = run(adapter, tool(adapter, repo, tool_name, tool_input, **extra))
    check(name + " (allowed, marker consumed)", armed and rc == 0 and out == "" and not os.path.exists(marker()))


def kept(name, adapter, repo, tool_name, tool_input, **extra):
    """Armed session: the call is ignored and the marker stays for the next call."""
    armed = arm(adapter, repo)
    rc, out = run(adapter, tool(adapter, repo, tool_name, tool_input, **extra))
    check(name + " (allowed, marker kept)", armed and rc == 0 and out == "" and os.path.isfile(marker()))


try:
    for path in SKILLS.values():
        write(path, "# skill\n")
    os.symlink(os.path.dirname(SKILLS["claude"]), os.path.join(HOME, "skill-link"))
    active = make_repo("active")
    opt_out = make_repo("opt-out", "- agentic-engineering: opt-out\n")
    unmarked = make_repo("unmarked")

    for adapter in ("claude", "codex", "pi"):
        rc, out = run(adapter, payload(adapter, active))
        check(adapter + ": compact emits the exact reload output", rc == 0 and out == expected(adapter))
        check(adapter + ": output carries no em dash", "\u2014" not in out)

        silent(adapter + ": opt-out marker", adapter, payload(adapter, opt_out))
        write(os.path.join(HOME, ".claude", "agentic-engineering.json"), '{"mode": "opt-in"}')
        silent(adapter + ": opt-in mode, no marker", adapter, payload(adapter, unmarked))
        os.remove(os.path.join(HOME, ".claude", "agentic-engineering.json"))

        os.rename(SKILLS[adapter], SKILLS[adapter] + ".off")
        silent(adapter + ": missing skill file", adapter, payload(adapter, active))
        os.rename(SKILLS[adapter] + ".off", SKILLS[adapter])

        silent(adapter + ": malformed stdin", adapter, "{not json")
        silent(adapter + ": empty stdin", adapter, "")
        for key in ("agent_id", "parent_session_id", "parent_id", "subagent_id"):
            silent(adapter + ": subagent key " + key, adapter, payload(adapter, active, **{key: "x"}))

    for source in ("startup", "resume", "clear"):
        for adapter in ("claude", "codex"):
            silent(adapter + ": source " + source, adapter, payload(adapter, active, source=source))
    silent("pi: non-PostCompact event", "pi", payload("pi", active, hook_event_name="SessionStart"))
    silent("claude: a PostCompact payload without source compact", "claude",
           json.dumps({"hook_event_name": "PostCompact", "cwd": active}))

    silent("unknown adapter", "gemini", payload("claude", active))
    silent("no adapter argument", None, payload("claude", active))

    alt = os.path.join(SCRATCH, "claude-alt")
    os.rename(SKILLS["claude"], SKILLS["claude"] + ".off")
    write(os.path.join(alt, "skills", "dinostack", "SKILL.md"), "# skill\n")
    rc, out = run("claude", payload("claude", active), {"CLAUDE_CONFIG_DIR": alt})
    check("claude: CLAUDE_CONFIG_DIR redirects the skill gate", rc == 0 and TOKEN in out)
    os.rename(SKILLS["claude"] + ".off", SKILLS["claude"])

    for adapter in ("claude", "codex", "pi"):
        clear_markers()
        rc, out = run(adapter, payload(adapter, active, session_id=SID))
        check(adapter + ": compact output never promises a block", rc == 0 and TOKEN in out and "blocked" not in out)
        check(adapter + ": compact marker written only for claude and codex",
              os.path.isfile(marker()) == (adapter != "pi"))

    clear_markers()
    os.makedirs(os.path.dirname(MARKERS), exist_ok=True)
    write(MARKERS, "not a directory")
    rc, out = run("claude", payload("claude", active))
    check("claude: a failed marker write still prints the reload text", rc == 0 and out == expected("claude"))
    os.remove(MARKERS)

    clear_markers()
    rc, out = run("claude", payload("claude", active, session_id="short"))
    check("claude: an invalid session id prints the text and writes no marker",
          rc == 0 and out == expected("claude") and not os.path.exists(MARKERS))

    clear_markers()
    rc, out = run("claude", payload("claude", active, agent_id="child"))
    check("claude: a subagent compaction writes no marker", rc == 0 and out == "" and not os.path.exists(marker()))

    clear_markers()
    os.makedirs(MARKERS)
    stale, fresh = marker("stale-session-0001"), marker("fresh-session-0001")
    for path in (stale, fresh, marker()):
        write(path, "")
    old = time.time() - 8 * 24 * 3600
    for path in (stale, marker()):
        os.utime(path, (old, old))
    run("claude", payload("claude", active))
    check("compact prunes markers older than 7 days but keeps this session's and recent ones",
          not os.path.exists(stale) and os.path.isfile(fresh) and os.path.isfile(marker())
          and os.path.getmtime(marker()) > old + 3600)

    for adapter in ("claude", "codex"):
        gated(adapter + ": first non-load call after compaction", adapter, active, "Bash", {"command": "ls"})
        rc, out = run(adapter, tool(adapter, active, "Bash", {"command": "ls"}))
        check(adapter + ": second call runs (one deny per compaction)", rc == 0 and out == "")
        gated(adapter + ": payload over 70 KB", adapter, active, "Bash", {"command": "echo " + "x" * 72000})
        for key in ("agent_id", "parent_session_id", "parent_id", "subagent_id"):
            kept(adapter + ": subagent key " + key, adapter, active, "Bash", {"command": "ls"}, **{key: "x"})
        armed = arm(adapter, active)
        rc, out = run(adapter, tool(adapter, active, "Bash", {"command": "ls"}, session_id="other-session-01"))
        check(adapter + ": another session's call is silent and leaves the marker",
              armed and rc == 0 and out == "" and os.path.isfile(marker()))
        armed = arm(adapter, active)
        rc, out = run(adapter, tool(adapter, active, "Bash", {"command": "ls"}),
                      {"AE_COMPACT_RELOAD_DISABLE": "1"})
        check(adapter + ": AE_COMPACT_RELOAD_DISABLE silences the gate",
              armed and rc == 0 and out == "" and os.path.isfile(marker()))
        clear_markers()
        rc, out = run(adapter, payload(adapter, active), {"AE_COMPACT_RELOAD_DISABLE": "1"})
        check(adapter + ": AE_COMPACT_RELOAD_DISABLE silences the compact branch",
              rc == 0 and out == "" and not os.path.exists(marker()))

    for adapter in ("claude", "codex"):
        armed = arm(adapter, active)
        hour_ago = time.time() - 3700
        os.utime(marker(), (hour_ago, hour_ago))
        rc, out = run(adapter, tool(adapter, active, "Bash", {"command": "ls"}))
        check(adapter + ": a marker older than an hour is ignored and removed",
              armed and rc == 0 and out == "" and not os.path.exists(marker()))

    fires = os.path.join(active, ".agentic", ".enforcement-fires.jsonl")
    rows = []
    if os.path.isfile(fires):
        with open(fires, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    check("each deny is logged to the fire log",
          len(rows) == 4 and all(r["hook"] == "compact-skill-reload" and r["decision"] == "deny"
                                 and r["session_id"] == SID for r in rows))

    released("claude: Skill(dinostack)", "claude", active, "Skill", {"skill": "dinostack"})
    released("claude: Read of the exact skill path", "claude", active, "Read", {"file_path": SKILLS["claude"]})
    released("claude: Read of the skill path through a symlink", "claude", active, "Read",
             {"file_path": os.path.join(HOME, "skill-link", "SKILL.md")})
    gated("claude: Grep of SKILL.md", "claude", active, "Grep",
          {"pattern": "x", "path": SKILLS["claude"]})
    gated("claude: Read of another file", "claude", active, "Read", {"file_path": SKILLS["codex"]})
    gated("claude: another skill", "claude", active, "Skill", {"skill": "ds-wrap"})
    kept("claude: Skill call with no skill field", "claude", active, "Skill", {})
    kept("claude: Skill call with unparseable input", "claude", active, "Skill", "dinostack")
    for name in ("Agent", "Task"):
        kept("claude: agent launch " + name, "claude", active, name, {"prompt": "x"})

    core = os.path.dirname(SKILLS["codex"])
    released("codex: cat of the core skill path", "codex", active, "exec_command",
             {"cmd": "cat " + SKILLS["codex"]})
    released("codex: cd into the core skill dir then cat SKILL.md", "codex", active, "exec_command",
             {"cmd": "cd " + core + " && cat SKILL.md"})
    for sibling in ("brief", "wrap", "implement-ticket"):
        other = core + "-" + sibling
        gated("codex: dinostack-codex-" + sibling + " path form", "codex", active, "exec_command",
              {"cmd": "cat " + other + "/SKILL.md"})
        gated("codex: dinostack-codex-" + sibling + " cd form", "codex", active, "exec_command",
              {"cmd": "cd " + other + " && cat SKILL.md"})
    kept("codex: agent_type set", "codex", active, "exec_command", {"cmd": "ls"}, agent_type="engineer")
    kept("codex: agent_type present as null", "codex", active, "exec_command", {"cmd": "ls"}, agent_type=None)
    kept("codex: review_only true", "codex", active, "exec_command", {"cmd": "ls"}, review_only=True)
    for name in ("spawn_agent", "collaborationspawn_agent"):
        kept("codex: agent launch " + name, "codex", active, name, {"message": "x"})

    alone = os.path.join(SCRATCH, "alone")
    os.makedirs(alone)
    shutil.copy(HOOK, alone)
    result = subprocess.run([sys.executable, os.path.join(alone, os.path.basename(HOOK)), "claude"],
                            input=payload("claude", active), env=dict(os.environ, HOME=HOME),
                            capture_output=True, text=True, timeout=20)
    check("missing memory_discovery: exit 0, no stdout, no stderr",
          result.returncode == 0 and result.stdout == "" and result.stderr == "")
finally:
    shutil.rmtree(SCRATCH, ignore_errors=True)

print("")
print("%d failed" % len(FAILURES))
sys.exit(1 if FAILURES else 0)
