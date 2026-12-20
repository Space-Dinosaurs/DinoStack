#!/usr/bin/env python3
"""Exercise selective and manual refresh through the installed hook entrypoints."""

import hashlib
import json
import os
import runpy
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFRESH = "DinoStack refresh"


def exercise(home):
    project = home / "project"
    project.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "AE_", "AGENTIC_", "CODEX_", "CLAUDE_"))}
    claude, codex = home / "custom-claude", home / "custom-codex"
    env.update(HOME=str(home), CLAUDE_CONFIG_DIR=str(claude), CODEX_HOME=str(codex), CODEX_THREAD_ID="first")
    subprocess.run(["git", "init", "-q"], cwd=project, env=env, check=True)
    source, snapshot = home / "source", home / "snapshot"
    for target, files in (
        (source, ("bin/ds-status", "bin/ds-codex-dispatch", ".codex/AGENTS.md", "content/SKILL.md")),
        (snapshot, ("hooks/skill-auto-load-check.sh", "hooks/session_refresh.py", "hooks/lib/refresh_probe.py",
                    "hooks/lib/cache_keepalive.py", "hooks/lib/loop_guard.py", "hooks/memory_discovery.py",
                    "hooks/codex_continuation.py", ".codex/hooks/continuation-submit.sh", ".codex/hooks/continuation-stop.sh")),
    ):
        for file in files:
            (target / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / file, target / file)
    (snapshot / ".snapshot-meta.json").write_text(json.dumps({"source_repo_dir": str(source)}))
    codex.mkdir(mode=0o700)
    (codex / "AGENTS.md").symlink_to(source / ".codex/AGENTS.md")
    (home / ".claude").mkdir()
    skills = {"claude": claude / "skills/dinostack", "codex": home / ".agents/skills/dinostack-codex"}
    for adapter, link in skills.items():
        directory = source / ("." + adapter) / "skills" / link.name
        directory.mkdir(parents=True)
        link.parent.mkdir(parents=True)
        link.symlink_to(directory)

    def run(command, payload="", **settings):
        result = subprocess.run(command, cwd=project, env={**env, **settings}, text=True, input=payload,
                                capture_output=True, check=True, timeout=8)
        assert not result.stderr, result.stderr
        return result.stdout.strip()

    def hook(adapter, prompt=REFRESH, turn="refresh", action="submit", raw=None, **fields):
        event = dict(cwd=str(project), session_id="first", turn_id=turn, prompt=prompt,
                     hook_event_name="Stop" if action == "stop" else "UserPromptSubmit")
        event.update(fields)
        data = json.dumps(event) if raw is None else raw
        if adapter == "codex":
            return json.loads(run(["bash", snapshot / f".codex/hooks/continuation-{action}.sh"], data))
        out = run(["bash", snapshot / "hooks/skill-auto-load-check.sh"], data, AE_ADAPTER=adapter)
        return json.loads(out) if out.startswith("{") else out

    def check(adapter, **fields):
        result = hook(adapter, **fields)["hookSpecificOutput"]
        assert result["hookEventName"] == "UserPromptSubmit"
        text = result["additionalContext"]
        path = skills[adapter] / "SKILL.md"
        assert str(path) in text and "directly from disk" in text and "resume work" in text
        assert ("ds-codex-dispatch" in text) == (adapter == "codex")
        return path.read_text()

    configs = [path / "agentic-engineering.json" for path in (home / ".claude", codex)]
    for enabled in (False, True):
        for config in configs:
            config.write_text(json.dumps({"skill_auto_load": enabled}))
        for adapter, link in skills.items():
            skill = link / "SKILL.md"
            skill.write_text("first version")
            assert check(adapter, prompt="  DiNoStaCk REFRESH\n") == "first version"
            skill.write_text("second version")
            assert not hook(adapter, "hello", session_id="second")
            for session in ("first", "second"):
                assert check(adapter, session_id=session) == "second version"
            for prompt in ("Please DinoStack refresh", "DinoStack refresh!", "DinoStack  refresh", "/DinoStack refresh"):
                assert not hook(adapter, prompt)
            for field in ("agent_id", "parent_session_id", "parent_id", "subagent_id"):
                assert not hook(adapter, **{field: "worker"})
            assert not hook(adapter, hook_event_name="SessionStart")
            assert not hook(adapter, cwd=".")
            assert bool(hook(adapter, raw="{")) == (adapter == "claude" and enabled)
            (project / "CLAUDE.md").write_text("@POLICY.md\n")
            (project / "POLICY.md").write_text("- agentic-engineering: opt-out\n")
            assert not hook(adapter)
            (project / "CLAUDE.md").unlink()
            skill.unlink()
            assert not hook(adapter)
            skill.write_text("second version")
        assert not hook("gemini")
        assert not run(["bash", snapshot / "hooks/skill-auto-load-check.sh"],
                       json.dumps(dict(prompt=REFRESH, cwd=str(project), hook_event_name="UserPromptSubmit")),
                       AE_ADAPTER="codex")
    profile = codex / "dinostack-continuation"
    assert not profile.exists()
    print("PASS: explicit refresh in two sessions, adapter isolation, activation and malformed input")

    def context(result):
        return result["hookSpecificOutput"]["additionalContext"]

    for adapter, link in skills.items():
        skill = link / "SKILL.md"
        full = link / "METHODOLOGY.md"
        initial = "intro\n## Same\nkeep\n## Same\n~~~md\n## example\n~~~\nold\n## Last\nstable\n"
        skill.write_text(initial)
        full.write_text(initial)
        if adapter == "codex":
            rules = source / "content/rules"
            rules.mkdir()
            (link / "rules").symlink_to(rules)
            for name in ("code-standards.md", "conventions.md"):
                (rules / name).write_text("existing rule")
        for session in ("third", "fourth"):
            assert not hook(adapter, "hello", session_id=session)
        changed = initial.replace("old", "private replacement")
        skill.write_text(changed)
        full.write_text(changed)
        fourth_prompt = "hello"
        if adapter == "claude":
            guard = runpy.run_path(str(snapshot / "hooks/lib/loop_guard.py"))
            notifications = (*guard["PING_PROMPTS"], guard["MARKER"] + " unknown",
                             "  <task-notification>done</task-notification>", "<agent-message sender='worker'>",
                             "[SYSTEM NOTIFICATION]", "<system-reminder>", "<command-name>")
            for prompt in notifications:
                assert not isinstance(hook(adapter, prompt, session_id="third"), dict), prompt
                hook(adapter, prompt, session_id="background")
            assert not list((claude / "dinostack-refresh").glob(f"*-{b'background'.hex()}.json"))
            fourth_prompt = '[Question] Please explain "<task-notification>" and ' + guard["PING_PROMPT"]
        for field in ("agent_id", "parent_session_id", "parent_id", "subagent_id"):
            assert not hook(adapter, "hello", session_id="third", **{field: "worker"})
        (project / "AGENTS.md").write_text("agentic-engineering: opt-out\n")
        assert not hook(adapter, "hello", session_id="third")
        (project / "AGENTS.md").unlink()
        for session, prompt in (("third", "hello"), ("fourth", fourth_prompt)):
            update = context(hook(adapter, prompt, session_id=session))
            assert update.count("4-8") == 1 and str(skill) in update and str(full) not in update, update
            assert "private replacement" not in update and "workers" in update and "then stop" not in update
            assert not hook(adapter, "hello", session_id=session)
        skill.write_text(changed)
        assert not hook(adapter, "hello", session_id="third")
        skill.write_text(changed.split("## Last")[0])
        assert "retire" in context(hook(adapter, "hello", session_id="third")).lower()
        assert check(adapter, session_id="fourth") == skill.read_text()
        assert not hook(adapter, "hello", session_id="fourth")
        skill.write_text(initial)
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: hook(adapter, "hello", session_id="third"), range(2)))
        assert sum(map(bool, responses)) == 1, responses
        profile_dir = claude if adapter == "claude" else codex
        cache = profile_dir / "dinostack-refresh"
        [record] = cache.glob(f"*-{b'third'.hex()}.json")
        before = record.read_bytes()
        assert b"private replacement" not in before and b"hello" not in before
        assert record.stat().st_mode & 0o077 == cache.stat().st_mode & 0o077 == 0
        skill.write_text(changed)
        other = home / f"other-{adapter}"
        other.mkdir(mode=0o700)
        if adapter == "codex":
            (other / "AGENTS.md").symlink_to(source / ".codex/AGENTS.md")
            shutil.copy(configs[1], other)
        else:
            (other / "skills").symlink_to(claude / "skills")
        key = "CODEX_HOME" if adapter == "codex" else "CLAUDE_CONFIG_DIR"
        env[key] = str(other)
        assert not hook(adapter, "hello", session_id="third")
        assert list((other / "dinostack-refresh").glob("*.json"))
        env[key] = str(profile_dir)
        outside = home / f"external-{adapter}"
        record.rename(outside)
        record.symlink_to(outside)
        assert not hook(adapter, "hello", session_id="third")
        assert record.is_symlink() and outside.read_bytes() == before
        record.unlink()
        outside.rename(record)
        assert "4-8" in context(hook(adapter, "hello", session_id="third", cwd=str(home)))
        record.write_bytes(b'{"version":')
        assert not hook(adapter, "hello", session_id="third")
        assert json.loads(record.read_bytes())["version"] == 1
        skill.write_text(initial)
        assert "4-8" in context(hook(adapter, "hello", session_id="third"))
        if adapter == "claude":
            skill.write_text(changed)
            combined = context(hook(adapter, "review code", session_id="third"))
            assert "SKILL CHECK" in combined and "4-8" in combined
            configs[0].write_text('{"skill_auto_load":false}')
            skill.write_text(initial)
            assert "4-8" in context(hook(adapter, "hello", session_id="third"))
            configs[0].write_text('{"skill_auto_load":true}')
        else:
            rule = link / "rules/code-standards.md"
            rule.unlink()
            rule.symlink_to(project / "POLICY.md")
            assert not hook(adapter, "hello", session_id="third")
            rule.unlink()
            rule.write_text("new rule")
            assert str(rule) in context(hook(adapter, "hello", session_id="third"))
    print("PASS: selective automatic refresh, fencing, duplicates, deletions, isolation, concurrent prompts and manual sync")

    def cli(*args):
        return json.loads(run([ROOT / "bin/ds-continuation", *args]))

    def stop(turn, active=False):
        return hook("codex", turn=turn, action="stop", last_assistant_message="I'll export it now.",
                    stop_hook_active=active)

    (project / ".agentic").mkdir()
    (project / ".agentic/config.json").write_text('{"abdication_guard_enabled": true}')
    assert hook("codex", "yes, update the vision doc then update the app", turn="main")
    cli("set", "--runnable", "2", "--blocked", "1")
    (skills["codex"] / "SKILL.md").write_text("edited guidance")
    combined = context(hook("codex", "Please export the latest mix.", turn="export"))
    assert "ds-continuation" in combined and "Reread" in combined
    cli("set", "--runnable", "1", "--blocked", "0")
    [path] = profile.glob("*.json")
    state = json.loads(path.read_bytes())
    key = hashlib.sha256(os.fsencode(path.resolve()) + b"\0" + state["turn"].encode() + str(state["started"]).encode())
    slot = Path("/tmp") / f"dinostack-continuation-{os.getuid()}" / (key.hexdigest() + ".json")
    try:
        assert stop("export")["decision"] == "block"
        cli("set", "--runnable", "1", "--blocked", "0")
        before = path.read_bytes(), slot.read_bytes()
        check("codex")
        assert stop("refresh") == {}
        assert before == (path.read_bytes(), slot.read_bytes())
        done = cli("done")
        assert stop("export", True) == {}
        assert hook("codex", "Please resume.", turn="resume")
        for counts in (done, cli("status")):
            assert (counts["runnable"], counts["blocked"]) == (2, 1)
        assert not hook("codex", "Stop here.", turn="paused")
        paused = path.read_bytes()
        check("codex", turn="again")
        assert stop("again") == {} and path.read_bytes() == paused
    finally:
        slot.unlink(missing_ok=True)
    print("PASS: submit and Stop preserve retry, handoff, inherited counts and pause")

    exercise_interrupted = """
import json, os, sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from lib.refresh_probe import probe
event = dict(cwd=os.getcwd(), session_id='third', prompt='hello', hook_event_name='UserPromptSubmit')
with patch('os.replace', side_effect=OSError):
    try:
        probe('claude', event)
    except OSError:
        print('interrupted')
"""
    [record] = (claude / "dinostack-refresh").glob(f"*-{b'third'.hex()}.json")
    previous = record.read_bytes()
    (skills["claude"] / "SKILL.md").write_text("after interruption")
    assert run(["python3", "-I", "-B", "-c", exercise_interrupted, snapshot / "hooks"]) == "interrupted"
    assert record.read_bytes() == previous and "Reread" in context(hook("claude", "hello", session_id="third"))
    print("PASS: a failed cache replacement leaves the prior baseline intact for retry")

    (source / "bin/ds-status").write_text("#!/usr/bin/env python3\nopen('stale-resolver-ran', 'w').close()\n")
    for adapter, link in skills.items():
        link.unlink()
        link.mkdir()
        (link / "SKILL.md").write_text("replacement installation")
        assert not hook(adapter)
        assert not (project / "stale-resolver-ran").exists()
    print("PASS: a stale snapshot cannot execute the previous installation's resolver")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        exercise(Path(scratch).resolve())
