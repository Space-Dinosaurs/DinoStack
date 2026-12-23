"""Run registered Codex commands against a disposable profile and private origin."""

import hashlib
import json
import subprocess
import tomllib
from pathlib import Path

import pytest
import test_codex_worker_hook as worker
from harness_scope import non_claude

staged = worker.staged


def test_review_scope_checked_again_by_staged_launch(staged):
    invoke, project, env, _ = staged
    checkout = worker.setup_checkout(staged)
    plan = project.parent / "plan.md"
    review = project.parent / "review.json"
    plan.write_text("Keep the existing interface.")
    scope = dict(source_ref="ticket:feature-7", outcome="fixture-outcome-7859",
                 acceptance=["fixture-check-3691"], architecture="preserved",
                 correction_check="memory-verified")
    approval = dict(task="fixture", reviewer="skeptic", verdict="approved", open_questions=[],
                    plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(), scope=scope,
                    base_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project,
                                                        env=env, text=True).strip())
    review.write_text(json.dumps(approval))
    command = [worker.DISPATCH, "prepare-worker", "--role", "engineer", "--task", "fixture",
               "--checkout", checkout, "--risk", "Elevated", "--plan", plan, "--review", review]
    reservation = json.loads(subprocess.check_output(command, cwd=project, env=env))
    tool = dict(agent_type="engineer", message=reservation["message_prefix"] + "\nImplement the plan.")
    for change in (dict(correction_check="pending"), dict(architecture="approved-change"),
                   dict(outcome="Other feature")):
        review.write_text(json.dumps({**approval, "scope": {**scope, **change}}))
        assert invoke(**tool).returncode == 2
    review.write_text(json.dumps(approval))
    result = invoke(**tool)
    assert result.returncode == 0, result.stderr
    database = (Path(env["HOME"]) / ".agentic/workers/reservations.sqlite3").read_bytes()
    for token in (scope["outcome"], scope["acceptance"][0], scope["source_ref"]):
        assert token.encode() not in database
    subprocess.run([worker.DISPATCH, "release-worker", reservation["dispatch_id"]],
                   cwd=project, env=env, check=True)


@pytest.fixture
def guard(staged):
    _, project, env, _ = staged
    env["CODEX_THREAD_ID"] = "scope-session"
    (project / ".agentic").mkdir()
    (project / ".agentic/config.json").write_text('{"abdication_guard_enabled": true}')
    hooks = json.loads((Path(env["CODEX_HOME"]) / "hooks.json").read_bytes())["hooks"]

    def fire(turn, *, prompt=None, message=None, session="scope-session"):
        event = "UserPromptSubmit" if prompt is not None else "Stop"
        command, = [hook["command"] for group in hooks[event] for hook in group["hooks"]
                    if "continuation-" in hook["command"]]
        payload = dict(session_id=session, turn_id=turn, hook_event_name=event, cwd=str(project),
                       stop_hook_active=False, prompt=prompt, last_assistant_message=message)
        result = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), cwd=project,
                                env=env, text=True, capture_output=True, check=True, timeout=10)
        assert not result.stderr
        return json.loads(result.stdout)

    return fire


def test_staged_retry_does_not_cross_sessions_turns_or_holds(guard, staged):
    _, project, env, _ = staged
    request = "Why is there a second control?"
    reply = "I’ll remove both controls and keep context management automatic."
    guard("first", prompt=request)
    assert guard("first", message=reply, session="unrelated") == {}
    assert guard("older", message=reply) == {}
    retry = guard("first", message=reply)
    assert retry["decision"] == "block" and "authorizes no changes" in retry["reason"]
    assert guard("first", message=reply) == {}
    guard("hold", prompt="Pause for now.")
    assert guard("hold", message=reply) == {}
    records = list((Path(env["CODEX_HOME"]) / "dinostack-continuation").glob("*.json"))
    assert records
    for path in records:
        assert request not in path.read_text() and "both controls" not in path.read_text()
    env["AE_ABDICATION_GUARD_DISABLE"] = "1"
    assert guard("disabled", prompt=request) == {}
    assert guard("disabled", message=reply) == {}
    del env["AE_ABDICATION_GUARD_DISABLE"]
    (project / "AGENTS.md").write_text("agentic-engineering: opt-out\n")
    assert guard("inactive", prompt=request) == {}
    assert guard("inactive", message=reply) == {}


def test_staged_side_task_does_not_clear_authorized_counts(guard, staged):
    _, project, env, _ = staged

    def cli(*args):
        return json.loads(subprocess.check_output(
            [worker.REPO / "bin/ds-continuation", *args], cwd=project, env=env, text=True))

    guard("goal", prompt="Yes, update the vision doc then update the app.")
    cli("set", "--runnable", "1", "--blocked", "0")
    guard("side", prompt="Also export the report.")
    cli("done")
    assert cli("status")["runnable"] == 1
    assert guard("side", message="Export completed.")["decision"] == "block"
    guard("resume", prompt="Please proceed.")
    cli("set", "--runnable", "0", "--blocked", "0")
    assert guard("resume", message="All steps complete.") == {}
    guard("fresh", prompt="Please proceed.")
    assert guard("fresh", message="I’ll run the checks now.")["decision"] == "block"
    assert cli("status")["runnable"] == 0


@non_claude
def test_generated_roles_and_guidance_keep_scope_contract():
    root = worker.REPO / ".codex"
    for name in ("dinostack-codex", "dinostack-codex-brief", "dinostack-codex-implement-ticket", "dinostack-codex-wrap"):
        skill = (root / "skills" / name / "SKILL.md").read_text()
        for token in ("`correction_check`", "`approval_ref`", "ds-continuation status"):
            assert token in skill, (name, token)
    for role in ("engineer", "skeptic", "qa-engineer", "learnings-agent"):
        agent = tomllib.loads((root / "agents" / f"{role}.toml").read_text())
        body = " ".join(agent["developer_instructions"].split())
        if role == "learnings-agent":
            assert "standing-correction" in body
        else:
            assert "accepted source" in body and "missing outcomes" in body and "unrequested behavior" in body


@non_claude
def test_cross_repo_engineer_instructions_contain_the_engineer_rules():
    worker_text, rules = (
        tomllib.loads((worker.REPO / f".codex/agents/{role}.toml").read_text())["developer_instructions"]
        for role in ("cross-repo-engineer", "engineer"))
    definition = next(line for line in rules.splitlines() if line.startswith("**`<refs>`:**"))
    assert definition not in worker_text
    assert worker_text.endswith(rules.replace(definition + "\n\n", ""))
    for sentence in ("Follow all of the Engineer rules at the end of these instructions.",
                     "Where they differ from the sections before them, those sections win.",
                     "a brief that asks for a commit authorizes it, in the checkout only.",
                     "all mean the folder that `ds-codex-dispatch path references` prints."):
        assert sentence in worker_text
    assert "<agents>" not in worker_text and "ds-codex-dispatch agent" not in worker_text


@non_claude
def test_roles_that_use_refs_define_it_for_codex():
    users = [path for path in (worker.REPO / "content/agents").glob("*.md") if "<refs>" in path.read_text()]
    assert {"architect", "engineer", "skeptic"} <= {path.stem for path in users}
    for path in users:
        text = tomllib.loads((worker.REPO / f".codex/agents/{path.stem}.toml").read_text())["developer_instructions"]
        assert text.count("else `<f>` in the folder that `ds-codex-dispatch path references` prints.") == 1, path.stem
        assert "/skills/dinostack/references/<f>" not in text, path.stem
