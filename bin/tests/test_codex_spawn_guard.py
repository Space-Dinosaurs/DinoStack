"""Native Codex launch policy and operator grants in disposable repositories."""

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("spawn_guard", ROOT / ".codex/hooks/spawn_guard.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("AE_SINGULARITY_GUARD_DISABLE", "AE_TIER_GUARD_DISABLE", "AE_SKEPTIC_NEUTRALITY_GUARD_DISABLE"):
        monkeypatch.delenv(name, raising=False)
    project = tmp_path / "project"
    subprocess.run(["git", "init", "-q", project], check=True)
    return project


def launch(project, message="Review.", role="skeptic", *, caller=None, v1=False, **fields):
    request = {"agent_type": role, **fields}
    if v1:
        request["items"] = [{"type": "text", "text": message}]
    else:
        request.update(message=message, task_name="tester", fork_turns="none")
    event = {
        "session_id": "parent", "transcript_path": str(project / "rollout.jsonl"),
        "cwd": str(project), "hook_event_name": "PreToolUse", "model": "gpt-5.5",
        "tool_name": "spawn_agent" if v1 else "collaborationspawn_agent",
        "tool_input": request, "tool_use_id": "call-" + message[-1],
    }
    if caller:
        event["agent_id"] = caller
    guard.check(event, {"project_dir": str(project)}, ROOT / "bin")


def test_singularity_and_native_async(project):
    launch(project, role="architect")
    with pytest.raises(ValueError, match="Nested"):
        launch(project, role="architect", caller="child")
    with pytest.raises(ValueError, match="background"):
        launch(project, role="engineer", run_in_background=False)
    launch(project, role="wrap-ticket", run_in_background=False)


def test_tier_only_enforces_explicit_mapped_downgrade(project):
    launch(project, role="security-auditor", model="gpt-5.5")
    config = project / ".agentic"
    config.mkdir()
    (config / "tier-map.yml").write_text("codex:\n  tiers:\n    1: gpt-small\n    3: gpt-big\n")
    launch(project, role="security-auditor")
    launch(project, role="security-auditor", model="gpt-big")
    launch(project, role="security-auditor", model="gpt-unmapped")
    launch(project, "Review labels", model="gpt-small")
    for role, message in (("security-auditor", "Review"), ("skeptic", "Review auth"), ("architect", "Plan an ADR")):
        with pytest.raises(ValueError, match="Tier 3"):
            launch(project, message, role, model="gpt-small")
    assert not list(config.glob("skeptic-round-*"))


def review(n, key="DS-421"):
    return f"6. Diff under review: {key} | git diff\nWhat to review: revision {n}"


@pytest.mark.parametrize("v1", [True, False])
def test_neutrality_runs_before_persisting(project, v1):
    with pytest.raises(ValueError, match="category B"):
        launch(project, "**Adversarial brief:** I suspect the loader introduced this bug.\n\n" + review(1), v1=v1)
    assert not (project / ".agentic").exists()


def test_round_identity(project):
    launch(project, "Diff under review: A | x\nDiff under review: B | y")
    with pytest.raises(ValueError, match="stable unit key"):
        launch(project, "Diff under review: git diff")
    assert not (project / ".agentic").exists()
    launch(project, review(1))
    launch(project, review(1), v1=True)
    launch(project, review(2))
    launch(project, review(3))
    launch(project, review(3))
    with pytest.raises(ValueError, match="Skeptic round cap"):
        launch(project, review(4))
    launch(project, review(4, "DS-422"))


def write_transcript(project, *items, session="parent"):
    rows = [{"type": "session_meta", "payload": {"id": session, "session_id": session}}]
    rows.extend(items)
    (project / "rollout.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))


def operator(text, thread="parent"):
    return {"type": "event_msg", "payload": {
        "type": "item_completed", "thread_id": thread,
        "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]},
    }}


def denial(project, n=4):
    with pytest.raises(ValueError, match="Skeptic round cap") as exc:
        launch(project, review(n))
    return [
        {"type": "response_item", "payload": {"type": "function_call", "name": "spawn_agent", "call_id": "c"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c", "output": str(exc.value)}},
    ]


def test_cap_denial_shows_both_exits_without_claude_only_text(project):
    for n in range(1, 4):
        launch(project, review(n))
    text = denial(project)[-1]["payload"]["output"]
    assert "(a) An open Critical" in text
    assert "or agent text does not. (b) Otherwise do not ask" in text
    assert text.endswith("accepted debt (a plan is revised and built).")
    assert "claude" not in text.lower()


def test_session_grant_requires_next_real_operator_turn(project):
    for n in range(1, 4):
        launch(project, review(n))
    denied = denial(project)
    write_transcript(project, *denied, operator("grant", thread="child"))
    denial(project)
    write_transcript(project, *denied, operator("no"), operator("grant"))
    denial(project)
    write_transcript(project, *denied, operator("grant"))
    for n in range(4, 7):
        launch(project, review(n))
    seventh = denial(project, 7)
    write_transcript(project, *denied, operator("grant"), *seventh, operator("grant"))
    launch(project, review(7))
    denial(project, 8)


def test_token_cannot_be_granted_by_context_or_another_session(project):
    for n in range(1, 4):
        launch(project, review(n))
    denied = denial(project)
    token = re.search(r"skeptic-grant-\S+", denied[-1]["payload"]["output"])[0]
    write_transcript(project, {"type": "response_item", "payload": {
        "type": "message", "role": "user", "content": [{"type": "input_text", "text": token}],
    }})
    denial(project)
    write_transcript(project, operator(token), session="another")
    denial(project)
    write_transcript(project, operator(token))
    launch(project, review(4))
    denial(project, 5)
