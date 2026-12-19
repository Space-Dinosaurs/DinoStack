"""Replay Codex CLI launch, binding and child patch events against staged hooks."""

import json
import re
import subprocess
from pathlib import Path

import pytest
import test_codex_worker_hook as worker

staged = worker.staged


CHILD = "01a27553-7219-7bb2-a2dd-d3731915b0d1"


def patch(invoke, path, **actor):
    return invoke(name="apply_patch", metadata=dict(tool_use_id="c4", **actor),
                  command=f"*** Begin Patch\n*** Add File: {path}\n+test\n*** End Patch\n")


@pytest.mark.parametrize(("name", "role"), [
    ("spawn_agent", "engineer"), ("collaborationspawn_agent", "engineer"), ("spawn_agent", "qa-engineer"),
])
def test_host_worker_lifetime(staged, name, role):
    invoke, project, env, _ = staged
    reservation = worker.reserve(staged, role)
    tool = dict(agent_type=role, message=reservation["message_prefix"] + "\nUse assigned worktree")
    child = dict(agent_id=CHILD, agent_type=role)
    own = Path(reservation["checkout"]) / "new.txt"
    response = dict(agent_id=CHILD)
    if name == "collaborationspawn_agent":
        tool.update(task_name=reservation["task_name"], fork_turns="none")
        response = dict(task_name="/root/" + reservation["task_name"])
    launch = invoke(name=name, **tool)
    assert launch.returncode == 0, launch.stderr
    assert patch(invoke, own, **child).returncode == 2
    if name == "collaborationspawn_agent":
        item = dict(type="SubAgentActivity", kind="started", id="c1",
                    agent_path=response["task_name"], agent_thread_id=CHILD)
        payload = dict(thread_id="01a27553-71c5-7df0-99aa-8f9518657eec", item=item)
        (project.parent / "transcript.jsonl").write_text(
            json.dumps(dict(type="event_msg", payload=payload)) + "\n")
    bound = invoke("PostToolUse", name, metadata=dict(tool_response=json.dumps(response)), **tool)
    assert bound.returncode == 0, bound.stderr
    result = patch(invoke, own, **child)
    assert result.returncode == (2 if role == "qa-engineer" else 0), result.stderr
    assert patch(invoke, "new.txt", **child).returncode == 2
    assert patch(invoke, own.parent.parent / "other/new.txt", **child).returncode == 2
    subprocess.run([worker.DISPATCH, "release-worker", reservation["dispatch_id"]], cwd=project,
                   env=env, check=True)
    assert patch(invoke, own, **child).returncode == 2


def test_tool_scope_and_inactive_silence(staged):
    invoke, project, env, _ = staged
    hooks = json.loads((Path(env["CODEX_HOME"]) / "hooks.json").read_bytes())["hooks"]
    guards = [group for group in hooks["PreToolUse"]
              if not any("compact-skill-reload.sh" in hook["command"] for hook in group["hooks"])]
    assert not any(re.search(group["matcher"], "Bash") for group in guards)
    assert patch(invoke, "main.py").returncode == 2
    assert patch(invoke, ".agentic/plan.md").returncode == 0
    assert invoke(metadata=dict(agent_id=CHILD), agent_type="architect", message="plan").returncode == 2
    wrap = dict(agent_id=CHILD, agent_type="wrap-ticket")
    (project / "AGENTS.md").write_text("Decisions are recorded in `notes/decisions.md`.\n")
    assert patch(invoke, "notes/decisions.md", **wrap).returncode == 0
    assert patch(invoke, "decisions.md", **wrap).returncode == 2
    (project / "AGENTS.md").write_text("agentic-engineering: opt-out\n")
    for result in (patch(invoke, "main.py"), invoke("PostToolUse"), invoke(metadata=dict(agent_id=CHILD))):
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
