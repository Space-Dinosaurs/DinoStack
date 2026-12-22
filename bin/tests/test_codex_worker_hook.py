"""Exercise commands from a staged, trusted Codex hook snapshot."""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DISPATCH = REPO / "bin/ds-codex-dispatch"
SESSION = "01a27553-71c5-7df0-99aa-8f9518657eec"


@pytest.fixture
def staged(tmp_path):
    home = tmp_path.resolve()
    profile = home / "profile one's"
    profile.mkdir(mode=0o700)
    env = dict(HOME=str(home), PATH=os.environ["PATH"], CODEX_HOME=str(profile), CODEX_THREAD_ID=SESSION)
    config = profile / "agentic-engineering.json"
    config.write_text(json.dumps(dict(mode="opt-out", profile="strict", skill_auto_load=True)))
    (home / ".claude").mkdir()
    (home / ".claude/agentic-engineering.json").write_text('{"mode":"opt-in"}')
    for name in ("AGENTS.md", "agents"):
        (profile / name).symlink_to(REPO / ".codex" / name)
    snapshot = subprocess.check_output(
        ["bash", "-ec", 'source scripts/lib/hooks-snapshot.sh; sync_hooks_snapshot "$PWD" >/dev/null; '
                        'hooks_snapshot_dir "$PWD"'], cwd=REPO, env=env, text=True,
    ).strip()
    link = profile / "hooks.json"
    link.symlink_to(Path(snapshot) / ".codex/config/hooks.json")
    hooks = json.loads(link.read_text())["hooks"]
    (home / "transcript.jsonl").touch()
    project = home / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=project, env=env, check=True)

    def invoke(event="PreToolUse", name="collaborationspawn_agent", metadata=None, **tool):
        payload = dict(cwd=str(project), hook_event_name=event, prompt="fix the bug",
                       tool_name=name, tool_input=tool, session_id=SESSION,
                       transcript_path=str(home / "transcript.jsonl"), tool_use_id="c1")
        payload.update(metadata or {})
        groups = [group for group in hooks[event] if re.search(group.get("matcher", ""), name)]
        command, = [hook["command"] for group in groups for hook in group["hooks"]
                    if "continuation-submit.sh" not in hook["command"]
                    and "compact-skill-reload.sh" not in hook["command"]]
        return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), cwd=home,
                              capture_output=True, text=True, timeout=15, env=env)

    return invoke, project, env, config


def test_prompt_and_launch_follow_payload_activation(staged):
    invoke, project, _, config = staged
    marker = project / "AGENTS.md"
    for text in ("", "<!-- agentic-engineering: opt-out -->"):
        marker.write_text(text)
        result = invoke("UserPromptSubmit")
        assert result.returncode == 0 and not result.stderr
        assert f"config={config} mode=opt-out marker=none active=yes profile=strict" in result.stdout
        assert "prepare-worker" in result.stdout and "SKILL CHECK" in result.stdout
        assert "Examples and questions do not authorize changes" in result.stdout
        assert "evidence or a specific blocker for each outcome" in result.stdout
    for role in ("engineer", "worker", "qa-engineer", "other"):
        for spelling in ("collaborationspawn_agent", "spawn_agent", "Agent"):
            result = invoke(name=spelling, agent_type=role, message="write code")
            assert result.returncode == 2 and "prepare-worker" in result.stderr
    assert invoke(items=[{"type": "text", "text": "write"}]).returncode == 2
    for role in ("architect", "learnings-agent", "learning-extractor", "wrap-ticket"):
        assert invoke(agent_type=role, message="follow role contract").returncode == 0
    assert invoke(agent_type="worker", message="act as learnings-agent").returncode == 2
    marker.write_text("agentic-engineering: opt-out\n")
    result = invoke("UserPromptSubmit")
    assert result.returncode == 0 and not result.stdout and not result.stderr
    assert invoke(agent_type="engineer", message="write").returncode == 0
    config.chmod(0o666)
    assert invoke(agent_type="engineer").returncode == 2
    assert not invoke("UserPromptSubmit").stdout


def setup_checkout(staged):
    _, project, env, _ = staged
    env.update(GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
               GIT_AUTHOR_EMAIL="test@example.com", GIT_COMMITTER_EMAIL="test@example.com")
    (project / "AGENTS.md").write_text("BASE_BRANCH: main\n")
    checkout = project / ".agentic/worktrees/writer"
    for args in (["add", "AGENTS.md"], ["commit", "-m", "fixture"],
                 ["remote", "add", "origin", str(project)],
                 ["worktree", "add", "-b", "writer", str(checkout), "main"]):
        subprocess.run(["git", *args], cwd=project, env=env, check=True)
    return checkout


def reserve(staged, role="engineer"):
    _, project, env, config = staged
    checkout = setup_checkout(staged)
    command = [DISPATCH, "prepare-worker", "--role", role, "--task", "fixture", "--checkout", checkout]
    if role == "engineer":
        command.extend(["--risk", "Elevated", "--single-review"])
        strict = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
        assert strict.returncode and "default or relaxed" in strict.stderr
        config.write_text('{"mode":"opt-out","profile":"default"}')
    else:
        command.extend(["--risk", "Low"])
    return json.loads(subprocess.check_output(command, cwd=project, env=env))


def test_staged_native_launch_claims_once(staged):
    invoke, project, env, _ = staged
    reservation = reserve(staged)
    tool = dict(agent_type="engineer", message=reservation["message_prefix"] + "\nEdit in isolation")
    assert invoke(**tool, items=[]).returncode == 2
    result = invoke(**tool)
    assert result.returncode == 0 and not result.stderr, result
    assert invoke(**tool).returncode == 2
    subprocess.run([DISPATCH, "release-worker", reservation["dispatch_id"]], cwd=project,
                   env=env, check=True)


def test_staged_named_launch_claims_once(staged):
    invoke, project, env, _ = staged
    reservation = reserve(staged)
    tool = dict(agent_type="engineer", task_name=reservation["task_name"], message="gAAAA" + "X" * 1607)
    result = invoke(**tool)
    assert result.returncode == 0 and not result.stderr, result
    assert invoke(**tool).returncode == 2
    subprocess.run([DISPATCH, "release-worker", reservation["dispatch_id"]], cwd=project,
                   env=env, check=True)


def test_staged_full_elevated_route_binds_patches_and_releases(staged):
    invoke, project, env, config = staged
    checkout = setup_checkout(staged)
    config.write_text('{"mode":"opt-out","profile":"default"}')
    plan, review = project.parent / "plan.md", project.parent / "review.json"
    plan.write_text("Add own.txt inside the worker checkout")
    review.write_text(json.dumps(dict(
        task="fixture", reviewer="skeptic", verdict="approved", open_questions=[],
        base_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip(),
        plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
        scope=dict(source_ref="ticket:fixture", outcome="Isolated patch", acceptance=["Only own.txt"],
                   architecture="preserved", correction_check="none-applicable"))))
    reservation = json.loads(subprocess.check_output(
        [DISPATCH, "prepare-worker", "--role", "engineer", "--task", "fixture", "--risk", "Elevated",
         "--plan", plan, "--review", review, "--checkout", checkout], cwd=project, env=env))
    tool = dict(agent_type="engineer", message=reservation["message_prefix"] + "\nPrivate brief")
    for fields, reason in ((dict(items=[]), "items (list) alongside"),
                           (dict(message=tool["message"].replace("\n", "\\n")), "literal backslash-n")):
        result = invoke(**dict(tool, **fields))
        assert result.returncode == 2 and reason in result.stderr, result
        for private in (reservation["dispatch_id"], "Private brief", str(project), str(REPO)):
            assert private not in result.stderr, result.stderr
    assert invoke(**tool).returncode == 0
    child = dict(agent_id="child", agent_type="engineer")
    bound = invoke("PostToolUse", metadata=dict(tool_response=json.dumps(dict(agent_id="child"))), **tool)
    assert bound.returncode == 0, bound

    def patch(target):
        body = f"*** Begin Patch\n*** Add File: {target}\n+hello\n*** End Patch\n"
        return invoke(name="apply_patch", metadata=child, command=body).returncode

    assert patch(checkout / "own.txt") == 0
    assert patch(project / "outside.txt") == 2
    subprocess.run([DISPATCH, "release-worker", reservation["dispatch_id"]], cwd=project, env=env, check=True)
    assert patch(checkout / "own.txt") == 2


def test_dispatcher_timeout_reports_no_path(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("activation", REPO / ".codex/hooks/activation.py")
    activation = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(activation)

    def hang(command, **_):
        raise subprocess.TimeoutExpired(command, 10)

    monkeypatch.setattr(activation.subprocess, "run", hang)
    event = dict(tool_name="spawn_agent", hook_event_name="PostToolUse", cwd=str(tmp_path),
                 tool_input=dict(agent_type="engineer"))
    with pytest.raises(ValueError) as denial:
        activation.check_launch(event, b"{}", {}, REPO / "bin")
    assert str(denial.value) == "ds-codex-dispatch bind-worker timed out"
