"""Run the Codex guard as separate processes with disposable private profiles."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks/codex_continuation.py"
CLI = ROOT / "bin/ds-continuation"


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith(("CODEX_", "GIT_")) or name in ("AGENTIC_CONFIG_DIR", "AE_ABDICATION_GUARD_DISABLE"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_THREAD_ID", "test-session")
    (tmp_path / ".codex").mkdir(mode=0o700)
    repo = tmp_path / "project"
    repo.mkdir()
    monkeypatch.chdir(repo)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".agentic").mkdir()
    Path(".agentic/config.json").write_text('{"abdication_guard_enabled":true}')
    return tmp_path / ".codex" / "dinostack-continuation"


def event(action, **kwargs):
    data = dict(
        session_id="test-session",
        turn_id="test-turn",
        cwd=os.getcwd(),
        hook_event_name="Stop" if action == "stop" else "UserPromptSubmit",
    )
    data.update(kwargs)
    proc = subprocess.run(
        [sys.executable, str(HOOK), action],
        text=True,
        capture_output=True,
        timeout=8,
        input=json.dumps(data),
        check=True,
    )
    assert proc.stderr == ""
    return json.loads(proc.stdout)


def submit(prompt="Commit locally, then run private-checks and open a PR.", **kwargs):
    return event("submit", prompt=prompt, **kwargs)


def stop(message="Committed locally.", active=False, **kwargs):
    return event("stop", last_assistant_message=message, stop_hook_active=active, **kwargs)


def cli(*args):
    proc = subprocess.run([str(CLI), *args], text=True, capture_output=True, timeout=8, check=True)
    return json.loads(proc.stdout)


def track(runnable=1, blocked=0):
    return cli("set", "--runnable", str(runnable), "--blocked", str(blocked))


NOTE = dict(status="active", goal="Audit", progress="Draft ready", decisions="Use local data",
            constraints="No upload", remaining="Run QA")


def checkpoint_slot(profile, adapter):
    scope = b"\0".join((adapter.encode(), os.fsencode(profile.resolve()), os.fsencode(os.getcwd()), b"test-session"))
    return Path("/tmp") / f"dinostack-checkpoint-{os.getuid()}" / (hashlib.sha256(scope).hexdigest() + ".json")


@pytest.fixture
def recovery(project, monkeypatch):
    for key in ("CLAUDE_CONFIG_DIR", "AE_COMPACT_RELOAD_DISABLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "test-session")
    for skill in (".agents/skills/dinostack-codex", ".claude/skills/dinostack"):
        directory = Path.home() / skill
        directory.mkdir(parents=True)
        (directory / "SKILL.md").touch()
    slots = [checkpoint_slot(project.parent, "codex"), checkpoint_slot(Path.home() / ".claude", "claude"),
             checkpoint_slot(Path.home() / "redirected", "claude")]
    yield project
    for slot in slots:
        slot.unlink(missing_ok=True)


def checkpoint(adapter="codex", note=NOTE, ok=True):
    raw = note if isinstance(note, str) else json.dumps(note)
    result = subprocess.run([CLI, "checkpoint", adapter], input=raw, text=True, capture_output=True, timeout=5)
    assert result.returncode == (0 if ok else 1), result
    assert result.stderr == "" and "Audit" not in result.stdout
    assert json.loads(result.stdout)["status"] == ("saved" if ok else "unavailable")


def compact(adapter="codex", **changes):
    payload = dict(session_id="test-session", hook_event_name="SessionStart", source="compact", cwd=os.getcwd())
    payload.update(changes)
    result = subprocess.run([sys.executable, ROOT / "hooks/compact-skill-reload.py", adapter],
                            input=json.dumps(payload), text=True, capture_output=True, check=True, timeout=5)
    assert result.stderr == ""
    if not result.stdout:
        return ""
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("adapter", ["codex", "claude"])
def test_checkpoint_repeated_compact_and_scope(recovery, adapter, monkeypatch):
    Path(".agentic/config.json").unlink()
    baseline = compact(adapter)
    assert baseline.startswith("DINOSTACK COMPACT RELOAD")
    checkpoint(adapter)
    for _ in range(2):
        text = compact(adapter)
        assert text.startswith(baseline) and all(value in text for value in NOTE.values())
        assert "prior" in text.lower() and len(json.dumps(text[len(baseline):])) <= 2048
    assert "Audit" not in compact("claude" if adapter == "codex" else "codex")
    assert compact(adapter, session_id="other-session") == baseline
    assert compact(adapter, parent_session_id="parent") == ""
    assert compact(adapter, source="startup") == ""
    other = Path.home() / "other"
    subprocess.run(["git", "init", "-q", other], check=True)
    assert compact(adapter, cwd=str(other)) == baseline
    with monkeypatch.context() as env:
        env.setenv("AGENTIC_CONFIG_DIR", str(other))
        assert "Audit" not in compact(adapter)
    checkpoint(adapter, dict(NOTE, status="paused", goal="Replacement"))
    text = compact(adapter)
    assert "paused" in text and "Replacement" in text and "Audit" not in text
    cli("clear-checkpoint", adapter)
    assert compact(adapter) == baseline


def test_guarded_checkpoint(recovery):
    baseline = compact()
    checkpoint(ok=False)
    submit()
    track(1, 1)
    checkpoint()
    assert "Audit" in compact()
    assert compact(turn_id="wrong-turn") == baseline
    Path(".agentic/config.json").write_text("{}")
    assert compact() == baseline
    Path(".agentic/config.json").write_text('{"abdication_guard_enabled":true}')
    cli("done")
    assert compact() == baseline
    checkpoint(ok=False)
    assert stop() == {}
    assert compact() == baseline


@pytest.mark.parametrize("prompt", ["Pause.", "Cancel that.", "Before continuing, update the tool.",
                                    "Instead, fix the install."])
def test_checkpoint_turn_change(recovery, prompt):
    submit()
    track(2, 1)
    checkpoint()
    assert "Audit" in compact()
    submit(prompt, turn_id="changed")
    assert "Audit" not in compact()
    if prompt.startswith("Before"):
        checkpoint(note=dict(NOTE, remaining="Side work then QA"))
        assert "Side work then QA" in compact()
    if prompt in ("Pause.", "Cancel that."):
        checkpoint(ok=False)


def test_checkpoint_input_and_disabled(recovery, monkeypatch):
    submit()
    baseline = compact()
    for value in [dict(NOTE, progress="Z"*5000), dict(NOTE, decisions="🦕"*250),
                  dict(NOTE, status="approved"), dict(NOTE, execute=True), dict(NOTE, goal=None),
                  '{"status":"active",' + json.dumps(NOTE)[1:]]:
        checkpoint()
        checkpoint(note=value, ok=False)
        assert compact() == baseline
    monkeypatch.setenv("AE_COMPACT_RELOAD_DISABLE", "1")
    checkpoint(ok=False)
    assert compact() == ""


def test_checkpoint_missing_helper_and_guard_preserved(recovery):
    submit()
    baseline = compact()
    checkpoint()
    dest = Path.home() / "old"
    dest.mkdir()
    for name in ("compact-skill-reload.py", "memory_discovery.py"):
        shutil.copy(ROOT / "hooks" / name, dest)
    event = dict(session_id="test-session", hook_event_name="SessionStart", source="compact", cwd=os.getcwd())
    marker = Path.home() / ".agentic/compact-reload/test-session"
    marker.unlink()
    out = subprocess.check_output([sys.executable, dest / "compact-skill-reload.py", "codex"],
                                  input=json.dumps(event), text=True)
    assert json.loads(out)["hookSpecificOutput"]["additionalContext"] == baseline
    assert marker.is_file()
    assert "Audit" in compact()
    event.update(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": "date"})
    cmd = [sys.executable, ROOT / "hooks/compact-skill-reload.py", "codex"]
    out = subprocess.check_output(cmd, input=json.dumps(event), text=True)
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "Audit" not in out
    assert not subprocess.check_output(cmd, input=json.dumps(event), text=True)


def test_checkpoint_missing_session_and_guard(recovery, monkeypatch):
    submit()
    baseline = compact()
    checkpoint()
    assert compact(review_only=True) == baseline
    assert compact(agent_type="worker") == baseline
    monkeypatch.delenv("CODEX_THREAD_ID")
    checkpoint(ok=False)
    next(recovery.glob("*.json")).unlink()
    assert compact() == baseline


def test_checkpoint_redirected_claude(recovery, monkeypatch):
    profile = Path.home() / "redirected"
    (profile / "skills/dinostack").mkdir(parents=True)
    (profile / "skills/dinostack/SKILL.md").touch()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile))
    (profile / "agentic-engineering.json").write_text('{"mode":"opt-in"}')
    checkpoint("claude", ok=False)
    Path("AGENTS.md").write_text("agentic-engineering: opt-in")
    checkpoint("claude")
    assert "Audit" in compact("claude")
    Path("AGENTS.md").unlink()
    assert "Audit" not in compact("claude")


def test_checkpoint_private_state(recovery):
    submit()
    baseline = compact()
    checkpoint()
    slot = checkpoint_slot(recovery.parent, "codex")
    assert slot.stat().st_mode & 0o777 == 0o600
    assert slot.parent.stat().st_mode & 0o777 == 0o700
    raw = slot.read_text()
    assert "test-session" not in raw and "private-checks" not in raw
    data = json.loads(raw)
    for corrupt in [dict(data, saved=int(time.time())-86401), dict(data, saved=int(time.time())+500),
                    dict(data, version=2), dict(data, key="wrong"), dict(data, extra=True)]:
        slot.write_text(json.dumps(corrupt))
        assert compact() == baseline
    slot.write_text(raw)
    slot.chmod(0o644)
    assert compact() == baseline
    target = Path("saved").resolve()
    target.write_text(raw)
    target.chmod(0o600)
    slot.unlink()
    slot.symlink_to(target)
    try:
        assert compact() == baseline
        checkpoint(ok=False)
    finally:
        slot.unlink()


@pytest.mark.parametrize(
    "message",
    [
        "Committed locally.",
        "Committed `abcdef123`.",
        "Tests pending.",
        "I’m working on it.",
        "I can continue if you want.",
        "Side task complete.",
        "Tooling updated.",
        "Status: committed locally.",
        "Still working.",
        "I'll run the tests next.",
    ],
)
def test_evidence_without_cli(project, message):
    assert submit()["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert stop(message)["decision"] == "block"
    assert cli("status")["observation"] == "block_requested"
    assert stop() == {}
    assert submit() == {}
    assert stop() == {}


@pytest.mark.parametrize(
    "prompt,message",
    [
        ("What's the status?", "Committed locally."),
        ("Please commit locally.", "Committed locally."),
        ("Fix the issue and commit locally.", "Committed locally."),
        ("Please update the tooling and stop after that.", "Tooling updated."),
        ("Pause and wait for me.", "Working on it."),
        ("Please review and test.", "I'm blocked on credentials. Tests pending."),
        ("Run tests and push.", "Tests passed. Pushed the commit."),
        ("Run tests and push.", "All steps complete. I'll check optional extras later."),
        ("Run tests and push.", "I need your approval. I'll push next."),
        ("Run tests and push.", None),
    ],
)
def test_no_false_block(project, prompt, message):
    submit(prompt)
    assert stop(message) == {}


def test_independent_work_and_side_task(project):
    submit()
    track(1, 1)
    assert stop("Release blocked on approval.")["decision"] == "block"
    submit("Before continuing, update the tool.", turn_id="side")
    assert cli("status")["runnable"] == 1
    assert stop("Tooling update finished.", turn_id="side")["decision"] == "block"
    track(0, 1)
    submit("Approved, proceed.", turn_id="approved")
    assert cli("status")["blocked"] == 1
    track(1, 0)
    assert stop("Approval received.", turn_id="approved")["decision"] == "block"
    cli("done")
    submit("Continue.", turn_id="last")
    assert stop(turn_id="last") == {}


def test_pause_status_and_cancel(project):
    submit()
    track()
    for text in ["Pause.", "Just tell me the status.", "What is the status?"]:
        assert submit(text, turn_id=text) == {}
        assert stop(turn_id=text) == {}
    submit("Resume.", turn_id="resumed")
    assert cli("status")["runnable"] == 1
    assert submit("Cancel that.", turn_id="cancel") == {}
    submit("Go ahead.", turn_id="other")
    assert cli("status")["runnable"] == 0
    assert stop(turn_id="other") == {}


@pytest.mark.parametrize(
    "message",
    [
        "Quota exhausted.",
        "Out of credits.",
        "Please approve additional spend.",
        "Budget reached. Tests pending.",
        "It would cost $5.",
        "Paused as requested.",
    ],
)
def test_cost_or_pause_overrides_counts(project, message):
    submit()
    track(1, 1)
    assert stop(message) == {}


def test_scope_and_privacy(project, tmp_path, monkeypatch):
    assert stop() == {}
    assert submit(agent_id="child") == {}
    assert submit(turn_id=None) == {}
    assert submit()
    for kwargs in (dict(session_id="other"), dict(turn_id="other"), dict(agent_id="child"), dict(cwd="/")):
        assert stop(**kwargs) == {}
    sibling = tmp_path / "sibling"
    subprocess.run(["git", "init", "-q", str(sibling)], check=True)
    (sibling / ".agentic").mkdir()
    (sibling / ".agentic/config.json").write_text(Path(".agentic/config.json").read_text())
    assert stop(cwd=str(sibling)) == {}
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", str(tmp_path))
    assert stop() == {}
    monkeypatch.delenv("AGENTIC_CONFIG_DIR")
    assert stop("private-output, tests pending.")["decision"] == "block"
    [state] = project.glob("*.json")
    for secret in ["test-turn", "test-session", "private-checks", "private-output", str(tmp_path)]:
        assert secret not in state.name + state.read_text()
    assert state.stat().st_mode & 0o077 == 0


def test_concurrent_and_retry_limits(project):
    submit()
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: stop(), range(4)))
    assert sum(reply.get("decision") == "block" for reply in replies) == 1
    submit(turn_id="retry")
    assert stop(active=True, turn_id="retry") == {}
    assert stop(turn_id="retry") == {}


def test_invalid_state_and_expiry(project):
    submit()
    [state] = project.glob("*.json")
    data = json.loads(state.read_text())
    data["started"] -= 86500
    state.write_text(json.dumps(data))
    assert stop() == {}
    state.write_text("{")
    assert stop() == {}
    state.unlink()
    state.symlink_to(Path.cwd() / ".agentic/config.json")
    assert submit() == {}
    assert stop() == {}


def test_activation(project, tmp_path, monkeypatch):
    config = Path(".agentic/config.json")
    for raw in ("{}", "null", "{", '{"abdication_guard_enabled":1}', '{"abdication_guard_enabled":"true"}'):
        config.write_text(raw)
        assert submit() == {}
    config.write_text('{"abdication_guard_enabled":true}')
    monkeypatch.setenv("AE_ABDICATION_GUARD_DISABLE", "1")
    assert submit() == {}
    monkeypatch.delenv("AE_ABDICATION_GUARD_DISABLE")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    (tmp_path / ".codex/agentic-engineering.json").write_text('{"mode":"opt-in"}')
    assert submit() == {}
    assert not project.exists()
    Path("AGENTS.md").write_text("agentic-engineering: opt-in\n")
    assert submit()
    Path("AGENTS.md").write_text("agentic-engineering: opt-out\n")
    assert stop() == {}


def test_explicit_completion_or_missing_approval_overrules_stale_counts(project):
    submit()
    track()
    assert stop("Done.") == {}
    submit(turn_id="second")
    track()
    assert stop("Please approve before I can continue.", turn_id="second") == {}


def test_only_blocked_steps_and_done(project):
    submit()
    track(0, 2)
    assert stop("Still working.") == {}
    submit(turn_id="second")
    cli("done")
    assert stop("Tests pending.", turn_id="second") == {}


@pytest.mark.parametrize("prior_counts", [False, True])
@pytest.mark.parametrize(
    "prompt",
    [
        "Create a report, then wait for approval before continuing.",
        "Fix it and then stop.",
        "Fix it and wait for permission.",
        "Please update the tool, then stop here.",
    ],
)
def test_explicit_wait_or_stop_trumps_prior_counts(project, prompt, prior_counts):
    if prior_counts:
        submit()
        track(1, 1)
    assert submit(prompt, turn_id="new") == {}
    assert stop("First step done.", turn_id="new") == {}


@pytest.mark.parametrize("counts", [None, (1, 0), (1, 1)])
@pytest.mark.parametrize(
    "reply",
    [
        "I’ll run the tests when you approve.",
        "I'll run the tests once I have your approval.",
        "No tests pending.",
        "No work left.",
        "There are no remaining tasks.",
        "No tests are still pending.",
    ],
)
def test_explicit_gate_or_negative_progress(project, counts, reply):
    submit()
    if counts:
        track(*counts)
    assert stop(reply) == {}


def test_remaining_positive_evidence(project):
    submit()
    assert stop("No tests pending. Verification pending.")["decision"] == "block"
    submit(turn_id="independent")
    track(1, 1)
    assert stop("Release blocked on approval. Independent tests pending.", turn_id="independent")["decision"] == "block"


def test_fresh_submit_recovers_only_regular_state(project):
    submit()
    [state] = project.glob("*.json")
    state.write_text("{")
    assert stop() == {}
    assert state.read_text() == "{"
    assert submit(turn_id="fresh")
    assert stop(turn_id="fresh")["decision"] == "block"
    state.unlink()
    target = project / "target"
    target.write_text("{")
    state.symlink_to(target)
    assert submit(turn_id="other") == {}
    assert state.is_symlink() and target.read_text() == "{"


@pytest.mark.parametrize("negative", ["Do not stop.", "Don’t stop.", "Don't stop here.", "Never pause."])
def test_negated_pause_continues(project, negative):
    assert submit("Create a report then verify it. " + negative)
    assert stop("First step done.")["decision"] == "block"


def slot_for(profile):
    [path] = profile.glob("*.json")
    state = json.loads(path.read_text())
    key = hashlib.sha256(
        os.fsencode(path.resolve()) + b"\0" + state["turn"].encode() + str(state["started"]).encode()
    ).hexdigest()
    return Path("/tmp") / f"dinostack-continuation-{os.getuid()}" / (key + ".json")


def test_sandbox_handoff_never_changes_profile(project):
    submit()
    [path] = project.glob("*.json")
    before = path.read_bytes()
    slot = slot_for(project)
    track(2, 1)
    assert path.read_bytes() == before
    assert slot.stat().st_mode & 0o077 == 0
    assert slot.parent.stat().st_mode & 0o077 == 0
    assert json.loads(slot.read_text()) == {"key": slot.stem, "runnable": 2, "blocked": 1}
    assert cli("status")["blocked"] == 1
    assert stop("Release blocked.")["decision"] == "block"
    assert not slot.exists()
    assert cli("status")["runnable"] == 2
    latched = path.read_bytes()
    cli("done")
    assert path.read_bytes() == latched
    assert cli("status")["runnable"] == 0
    assert stop() == {}
    submit("Continue.", turn_id="continued")
    assert cli("status")["runnable"] == 0
    assert not slot.exists()


def test_cross_turn_handoff_and_cancel(project):
    submit()
    track()
    old = slot_for(project)
    data = old.read_bytes()
    submit("Cancel.", turn_id="cancel")
    assert not old.exists()
    assert cli("status")["runnable"] == 0
    submit("Continue.", turn_id="other")
    track(0, 1)
    new = slot_for(project)
    assert old != new
    try:
        new.write_bytes(data)
        assert stop("Waiting for approval.", turn_id="other") == {}
    finally:
        new.unlink(missing_ok=True)


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "permissions", "partial", "invalid", "expired"])
def test_untrusted_count_handoff(project, damage):
    submit()
    track(1, 1)
    slot = slot_for(project)
    target = Path.cwd() / "other"
    try:
        if damage == "symlink":
            slot.rename(target)
            slot.symlink_to(target)
        elif damage == "hardlink":
            os.link(slot, target)
        elif damage == "permissions":
            slot.chmod(0o644)
        elif damage == "partial":
            slot.write_text("{")
        elif damage == "invalid":
            slot.write_text(json.dumps({"key": slot.stem, "runnable": True, "blocked": 1}))
        else:
            [path] = project.glob("*.json")
            state = json.loads(path.read_text())
            state["started"] -= 86500
            path.write_text(json.dumps(state))
        assert stop("Waiting for approval.") == {}
        if damage in ("symlink", "hardlink", "permissions", "expired"):
            before = slot.read_bytes()
            result = subprocess.run([str(CLI), "done"], capture_output=True, timeout=8)
            assert result.returncode == 1 and slot.read_bytes() == before
    finally:
        slot.unlink(missing_ok=True)


@pytest.mark.parametrize("prompt", [
    "very cool! please proceed. don’t stop unless you hit a real blocker that only I can unblock",
    "yes, update the vision doc then update the app",
    "go with your recs",
    "Please remove both controls.",
])
def test_conversational_directives_can_track_and_retry_once(project, prompt):
    assert submit(prompt)
    assert cli("status")["active"]
    assert stop("Vision updated. I’ll update the app next.")["decision"] == "block"
    assert stop("I'll update the app next.") == {}
    assert track()["runnable"] == 1
    cli("done")


@pytest.mark.parametrize("retry", [False, True])
def test_side_export_restores_counts_across_retry(project, retry):
    submit("yes, update the vision doc then update the app")
    track(2, 1)
    assert submit("Please export the latest mix.", turn_id="export")
    track(1, 0)
    temporary = cli("status")
    assert (temporary["runnable"], temporary["blocked"]) == (1, 0)
    if retry:
        assert stop("I'll export it now.", turn_id="export")["decision"] == "block"
        progress = cli("status")
        assert (progress["runnable"], progress["blocked"]) == (1, 0)
    done = cli("done")
    final = stop("Done.", active=retry, turn_id="export")
    if retry:
        assert final == {}
    else:
        assert final["decision"] == "block"
    assert submit("Please resume.", turn_id="resume")
    resumed = cli("status")
    assert resumed["observation"] == "submitted"
    assert [(s["runnable"], s["blocked"]) for s in (done, resumed)] == [(2, 1), (2, 1)]


@pytest.mark.parametrize("retry", [False, True])
def test_explicit_zero_during_export_closes_whole_goal(project, retry):
    submit()
    track(2, 1)
    assert submit("Please export the latest mix.", turn_id="export")
    track(1, 0)
    if retry:
        assert stop("I'll export it now.", turn_id="export")["decision"] == "block"
    track(0, 0)
    assert stop("Done.", active=retry, turn_id="export") == {}
    assert submit("Please resume.", turn_id="resume")
    resumed = cli("status")
    assert (resumed["runnable"], resumed["blocked"]) == (0, 0)


@pytest.mark.parametrize("inherited", [None, [2], [2, 1, 0], [True, 1], [2, -1], [1001, 0]])
def test_invalid_inherited_counts_are_rejected(project, inherited):
    submit()
    track(2, 1)
    assert submit("Please export a draft.", turn_id="export")
    [path] = project.glob("*.json")
    state = json.loads(path.read_text())
    state["inherited"] = inherited
    path.write_text(json.dumps(state))
    result = subprocess.run([str(CLI), "done"], capture_output=True, timeout=8)
    assert result.returncode == 1 and json.loads(result.stdout)["reason"] == "state-unavailable"


def test_legacy_side_turn_without_snapshot_uses_profile_counts(project):
    submit()
    track(2, 1)
    assert submit("Please export a draft.", turn_id="export")
    assert stop("I'll export it now.", turn_id="export")["decision"] == "block"
    [path] = project.glob("*.json")
    state = json.loads(path.read_text())
    del state["inherited"]
    path.write_text(json.dumps(state))
    track(1, 0)
    done = cli("done")
    assert (done["runnable"], done["blocked"]) == (2, 1)
    assert submit("Resume.", turn_id="resume")


def test_side_export_done_retains_main_goal_until_main_completion(project):
    submit("yes, update the vision doc then update the app")
    track(2, 1)
    assert submit("I've made more adjustments to the mix btw. Please export the latest mix", turn_id="export")
    assert cli("status")["runnable"] == 2
    track(1, 0)
    done = cli("done")
    assert (done["runnable"], done["blocked"]) == (2, 1)
    assert stop("Done.", turn_id="export")["decision"] == "block"
    assert submit("great. are you still working?", turn_id="check") == {}
    reply = "I’d paused after completing the Mix 02 export and motion guide integration. I’ll resume from there."
    assert "authorized work" in stop(reply, turn_id="check")["reason"]
    submit("Please resume.", turn_id="resume")
    assert cli("status")["runnable"] == 2
    cli("done")
    assert stop("Done.", turn_id="resume") == {}
    submit("Continue.", turn_id="after")
    assert cli("status")["runnable"] == 0
    assert stop("Committed locally.", turn_id="after") == {}


@pytest.mark.parametrize("prompt", [
    "No, I didn't ask for this checkbox or shared context thing. Why did you add this checkbox?",
    "Could this also use a different renderer?",
    "For example, I could also export a different version.",
    "Do you think we should export this?",
])
def test_questions_cannot_turn_promises_into_scope(project, prompt):
    submit()
    track()
    assert stop("All requested work complete.") == {}
    assert submit(prompt, turn_id="question") == {}
    assert cli("status")["active"] is False
    assert cli("status")["runnable"] == 0
    response = stop("I’ll remove both controls and keep context management automatic.", turn_id="question")
    assert response["decision"] == "block"
    assert "authorizes no changes" in response["reason"]
    assert stop("I’ll remove both controls.", turn_id="question") == {}


@pytest.mark.parametrize("prompt", ["Please pause.", "Cancel.", "Status only.", "Hold off.", "Do not proceed."])
def test_explicit_boundaries_precede_promises(project, prompt):
    submit()
    track()
    assert submit(prompt, turn_id="boundary") == {}
    assert stop("I’ll resume from there.", turn_id="boundary") == {}


@pytest.mark.parametrize("message", [
    "I’ll remove both controls when you approve.",
    "I’ll update the app tomorrow.",
    "I’ll check optional extras later.",
    "I will not remove the controls.",
    "The example says “I’ll remove both controls.”",
    "I’ll run it once I have your permission.",
    "I need your approval. I’ll update the app next.",
    "I’ll wait for your decision.",
    "I’m paused. I’ll resume from there.",
    "Quota exhausted. I’ll update the app next.",
])
def test_commitment_false_positives(project, message):
    submit("Please update the vision doc then update the app")
    assert stop(message) == {}


def test_replacement_never_revives_prior_counts(project):
    submit()
    track(3, 1)
    submit("Please export a draft instead.", turn_id="replace")
    assert cli("status")["runnable"] == 0
    assert stop("Done.", turn_id="replace") == {}
    submit("Please proceed.", turn_id="later")
    assert cli("status")["runnable"] == 0
    assert stop("First step done.", turn_id="later") == {}


def test_bounded_unavailable_diagnostics(project, monkeypatch):
    def unavailable(*args):
        result = subprocess.run([str(CLI), *args], text=True, capture_output=True, timeout=8)
        assert result.returncode == 1 and not result.stderr
        payload = json.loads(result.stdout)
        assert set(payload) == {"status", "reason"} and payload["status"] == "unavailable"
        return payload["reason"]

    assert unavailable("status") == "no-turn"
    monkeypatch.delenv("CODEX_THREAD_ID")
    assert unavailable("status") == "no-session"
    monkeypatch.setenv("CODEX_THREAD_ID", "test-session")
    submit("Hold off.")
    assert unavailable("done") == "inactive-turn"
    [path] = project.glob("*.json")
    state = json.loads(path.read_text())
    state["started"] -= 86401
    path.write_text(json.dumps(state))
    assert unavailable("status") == "expired"
    path.write_text("{")
    assert unavailable("status") == "state-unavailable"
    Path("AGENTS.md").write_text("agentic-engineering: opt-out")
    assert unavailable("status") == "inactive-project"
    monkeypatch.setenv("AE_ABDICATION_GUARD_DISABLE", "1")
    assert unavailable("status") == "guard-disabled"


def test_resume_then_side_milestone_without_counts(project):
    assert submit("very cool! please proceed. don’t stop unless you hit a real blocker that only I can unblock")
    assert stop("Side task complete.")["decision"] == "block"
    assert stop("Side task complete.") == {}


def test_retry_completion_is_not_reopened(project):
    submit()
    track()
    assert stop()["decision"] == "block"
    assert stop("Done.", active=True) == {}
    submit("Resume.", turn_id="again")
    assert cli("status")["runnable"] == 0
    assert stop("Side task complete.", turn_id="again") == {}


@pytest.mark.parametrize("prompt", [
    "Also update the dashboard.",
    "Please export the latest mix.",
    "go with your recs",
    "very cool! please proceed. don’t stop unless you hit a real blocker that only I can unblock",
])
def test_fresh_commitment_after_completion(project, prompt):
    submit()
    track(3, 1)
    assert stop("All steps complete.") == {}
    assert submit(prompt, turn_id="new")
    assert cli("status")["runnable"] == 0
    assert stop("I’ll update the app next.", turn_id="new")["decision"] == "block"


def test_fresh_commitment_after_replacement_done(project):
    submit()
    track(3, 1)
    submit("Please export a draft instead.", turn_id="replace")
    cli("done")
    submit("Please proceed.", turn_id="new")
    assert not cli("status")["tracked"]
    assert stop("I’ll run the tests.", turn_id="new")["decision"] == "block"


def test_independent_side_commitment_with_blocked_parent(project):
    submit()
    track(0, 1)
    assert stop("Waiting for approval.") == {}
    submit("Also export the report.", turn_id="side")
    assert stop("I'll export it now.", turn_id="side")["decision"] == "block"
    cli("done")
    submit("Continue.", turn_id="later")
    status = cli("status")
    assert status["blocked"] == 1 and status["runnable"] == 0
    assert stop("Waiting for approval.", turn_id="later") == {}


@pytest.mark.parametrize("prompt", [
    "Why not try another renderer instead?",
    "For example, I could also export a different format instead.",
    "Should we start over?",
    "What if we replace the goal?",
])
def test_replacement_question_preserves_runnable_goal(project, prompt):
    submit()
    track(2, 0)
    assert submit(prompt, turn_id="question") == {}
    assert stop("That approach has trade-offs.", turn_id="question") == {}
    submit("Resume.", turn_id="after")
    assert cli("status")["runnable"] == 2
    assert stop("Committed locally.", turn_id="after")["decision"] == "block"


@pytest.mark.parametrize("release", [True, False])
def test_bounded_private_lock_contention(tmp_path, monkeypatch, release):
    import fcntl
    import runpy
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(HOOK.parent))
    guard = runpy.run_path(str(HOOK))
    slot = tmp_path / "slots" / "turn.json"
    slot.parent.mkdir(mode=0o700)
    fd = os.open(slot.parent, os.O_RDONLY | os.O_DIRECTORY)
    delays = []

    def backoff(seconds):
        delays.append(seconds)
        assert sum(delays) < 0.5
        if release:
            fcntl.flock(fd, fcntl.LOCK_UN)

    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        clock = SimpleNamespace(monotonic=lambda: sum(delays), sleep=backoff)
        monkeypatch.setitem(guard["_counts"].__globals__, "time", clock)
        monkeypatch.setitem(guard["_counts"].__globals__, "_handoff", lambda *_: slot)
        state = {"runnable": 1, "blocked": 0}
        if release:
            guard["_counts"](None, state, write=True)
            assert json.loads(slot.read_text())["runnable"] == 1
            assert len(delays) == 1
        else:
            with pytest.raises(BlockingIOError):
                guard["_counts"](None, state, write=True)
            assert delays and not slot.exists()
    finally:
        os.close(fd)
