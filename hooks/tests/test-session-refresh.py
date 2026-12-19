#!/usr/bin/env python3
"""Exercise manual refresh through the installed hook entrypoints."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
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
        (snapshot, ("hooks/skill-auto-load-check.sh", "hooks/session_refresh.py", "hooks/memory_discovery.py",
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

    def cli(*args):
        return json.loads(run([ROOT / "bin/ds-continuation", *args]))

    def stop(turn, active=False):
        return hook("codex", turn=turn, action="stop", last_assistant_message="I'll export it now.",
                    stop_hook_active=active)

    (project / ".agentic").mkdir()
    (project / ".agentic/config.json").write_text('{"abdication_guard_enabled": true}')
    assert hook("codex", "yes, update the vision doc then update the app", turn="main")
    cli("set", "--runnable", "2", "--blocked", "1")
    assert hook("codex", "Please export the latest mix.", turn="export")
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
