#!/usr/bin/env bash
# Verify all lifecycle commands against isolated checkout and snapshot fixtures.
set -eu
python3 - "$(cd "$(dirname "$0")/../.." && pwd -P)" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

repo = Path(sys.argv[1])
config = repo / ".codex/config/hooks.json"
events = json.loads(config.read_text())["hooks"]
scripts = {
    "PreToolUse": {"worker-guard.sh", "compact-skill-reload.sh"},
    "PostToolUse": {"worker-guard.sh"},
    "SessionStart": {"memory-discovery.sh", "compact-skill-reload.sh"},
    "UserPromptSubmit": {"risk-reminder.sh", "continuation-submit.sh"},
    "Stop": {"stop-context-codex.js", "continuation-stop.sh"},
}

matchers = {group.get("matcher"): [hook["command"] for hook in group["hooks"]] for group in events["SessionStart"]}
assert len(matchers) == len(events["SessionStart"]) == 2, matchers
assert [c for c in matchers["startup"] if "memory-discovery.sh" in c] == matchers["startup"], matchers
assert [c for c in matchers["compact"] if "compact-skill-reload.sh" in c] == matchers["compact"], matchers

with tempfile.TemporaryDirectory(prefix="codex compact ") as temp:
    home = Path(temp).resolve()
    skill = home / ".agents/skills/dinostack-codex/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# skill\n")
    project = home / "project"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    env = {k: v for k, v in os.environ.items() if k not in ("AGENTIC_CONFIG_DIR", "CODEX_HOME")}
    env["HOME"] = str(home)

    def hook(event):
        result = subprocess.run(["bash", str(repo / ".codex/hooks/compact-skill-reload.sh")], env=env,
                                input=json.dumps(event), text=True, capture_output=True)
        assert result.returncode == 0, result
        return result.stdout

    def reload(**extra):
        return hook({"hook_event_name": "SessionStart", "source": "compact", "cwd": str(project), **extra})

    def tool(**extra):
        return hook({"hook_event_name": "PreToolUse", "session_id": sid, "cwd": str(project),
                     "tool_name": "exec_command", "tool_input": {"cmd": "ls"}, **extra})

    out = json.loads(reload())["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart", out
    assert "DINOSTACK COMPACT RELOAD" in out["additionalContext"] and str(skill) in out["additionalContext"], out
    assert reload(agent_id="child") == "", "a subagent compact payload emitted the reload"
    assert reload(source="startup") == "", "a startup payload emitted the reload"

    sid = "codex-session-0001"
    marker = home / ".agentic/compact-reload" / sid
    assert tool() == "", "the gate fired with no marker"
    reload(session_id=sid)
    assert marker.is_file(), "the compact payload wrote no marker"
    assert tool(agent_type="engineer") == "" and marker.is_file(), "a subagent call used up the marker"
    assert tool(session_id="codex-session-0002") == "" and marker.is_file(), "another session used up the marker"
    deny = json.loads(tool())["hookSpecificOutput"]
    assert deny["permissionDecision"] == "deny" and str(skill) in deny["permissionDecisionReason"], deny
    assert not marker.exists() and tool() == "", "the gate denied more than once"

with tempfile.TemporaryDirectory(prefix="codex path's ") as temp:
    home = Path(temp).resolve()
    profile = home / ".codex"
    profile.mkdir()
    (profile / "agents").symlink_to(repo / ".codex/agents")
    link = profile / "hooks.json"
    tools = home / "bin"
    tools.mkdir()
    for interpreter in ("bash", "node"):
        stub = tools / interpreter
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
        stub.chmod(0o755)
    env = dict(os.environ, HOME=str(home), AGENTIC_CONFIG_DIR="", CODEX_HOME="",
               PATH=str(tools) + os.pathsep + os.environ["PATH"])

    def probe(expected):
        guards = set()
        seen = {key: set() for key in scripts}
        for event, groups in events.items():
            for group in groups:
                for hook in group["hooks"]:
                    result = subprocess.run(["/bin/sh", "-c", hook["command"]], env=env, cwd=home,
                                            text=True, capture_output=True)
                    blocking = "exit 2" in hook["command"]
                    assert result.returncode == (2 if blocking and not expected else 0), result
                    if expected:
                        script = Path(result.stdout.rstrip("\n"))
                        assert not result.stderr, result.stderr
                        assert script.parent == expected and script.is_file() and os.access(script, os.X_OK), script
                        assert script.name not in seen[event]
                        seen[event].add(script.name)
                        interpreter = "node" if script.suffix == ".js" else "bash"
                        command = hook["command"]
                        if blocking:
                            command = command.replace('{ bash "$s" && exit 0; exit 2; }', 'exec bash "$s"').removesuffix('; exit 2')
                        guards.add(command.replace(script.name, "SCRIPT").replace(f"exec {interpreter}", "exec RUN"))
                    else:
                        assert not result.stdout and ".codex/install.sh" in result.stderr, result
        if expected:
            assert seen == scripts, seen
            assert len(guards) == 1, "Codex hook resolution guards diverged"

    link.symlink_to(config)
    probe(repo / ".codex/hooks")
    link.unlink()
    shutil.copyfile(config, link)
    (home / "hooks").symlink_to(repo / ".codex/hooks")
    probe(None)
    link.unlink()
    link.symlink_to(home / "unrelated/.codex/config/hooks.json")
    probe(None)
    link.resolve().parent.mkdir(parents=True)
    shutil.copyfile(config, link.resolve())
    (home / "unrelated/.codex/hooks").symlink_to(repo / ".codex/hooks")
    probe(None)
    link.unlink()
    probe(None)
    base = home / ".agentic/hooks-snapshot"
    key = f"{repo.name}-{hashlib.sha256(str(repo).encode()).hexdigest()[:12]}"
    snapshot = base / ".versions" / (key + ".test")
    (snapshot / ".codex/config").mkdir(parents=True)
    shutil.copyfile(config, snapshot / ".codex/config/hooks.json")
    shutil.copytree(repo / ".codex/hooks", snapshot / ".codex/hooks")
    (base / key).symlink_to(snapshot)
    link.symlink_to(base / key / ".codex/config/hooks.json")
    meta = snapshot / ".snapshot-meta.json"
    meta.write_text(json.dumps({"source_repo_dir": str(home)}))
    probe(None)
    meta.write_text(json.dumps({"source_repo_dir": str(repo)}))
    probe(snapshot / ".codex/hooks")
    wrong = snapshot.with_name("another-key.test")
    snapshot.rename(wrong)
    link.unlink()
    link.symlink_to(wrong / ".codex/config/hooks.json")
    probe(None)
    print("PASS: compact matcher emits for the root session only; the PreToolUse gate denies the marked root session once; nine registrations, checkout, snapshot, flattened copy, broken and unrelated links, wrong source and key")
PY
