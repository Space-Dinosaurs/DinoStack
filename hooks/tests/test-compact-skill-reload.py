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
    "claude": "invoke the `dinostack` skill again with the Skill tool",
    "codex": "read " + SKILLS["codex"],
    "pi": "read " + SKILLS["pi"],
}
FAILURES = []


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
        event = {"hook_event_name": "SessionStart", "source": "compact", "cwd": repo, "session_id": "s1"}
    event.update(extra)
    return json.dumps(event)


def expected(adapter):
    text = (
        "DINOSTACK COMPACT RELOAD: the conversation was just compacted. If the DinoStack methodology "
        "was guiding this session before compaction, its full text is no longer in context: "
        + INSTRUCTIONS[adapter] + " before your next action, then continue the task."
    )
    if adapter == "pi":
        return text + "\n"
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}) + "\n"


def silent(name, adapter, stdin, env_extra=None):
    rc, out = run(adapter, stdin, env_extra)
    check(name + " (exit 0, no output)", rc == 0 and out == "")


try:
    for path in SKILLS.values():
        write(path, "# skill\n")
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
