"""Exercise actual dispatch and Git with a private local origin."""

import hashlib
import json
import re
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

DISPATCH = Path(__file__).resolve().parents[1] / "ds-codex-dispatch"


def git(cwd, *args):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("CODEX_THREAD_ID", "fixture")
    for key in ("AGENTIC_CONFIG_DIR", "CODEX_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    repo = tmp_path / "conductor"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "AGENTS.md").write_text("BASE_BRANCH: main\n")
    (repo / ".gitignore").write_text("/.agentic/\n")
    return repo


def commit(project):
    git(project, "add", "AGENTS.md", ".gitignore")
    git(project, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org", "commit", "-qm", "base")


@pytest.fixture
def ready(project):
    commit(project)
    origin = project.parent / "origin"
    git(project, "clone", "-q", "--bare", str(project), str(origin))
    git(project, "remote", "add", "origin", str(origin))
    for name in ("one", "two"):
        git(project, "worktree", "add", "-qb", name, f".agentic/worktrees/{name}")
    return project


def run(project, *args, event=None):
    return subprocess.run([DISPATCH, *args], cwd=project, text=True, capture_output=True,
                          input=json.dumps(event) if event else "")


def prepare(project, checkout="one", risk="Low", evidence=()):
    return run(project, "prepare-worker", "--role", "engineer", "--task", "t1",
               "--checkout", project / ".agentic/worktrees" / checkout, "--risk", risk, *evidence)


def prepare_documents(project, *files, cwd=None):
    flags = [value for name in files for value in ("--document", name)]
    return run(cwd or project, "prepare-worker", "--checkout", project, "--role", "worker", "--task", "note",
               "--risk", "Elevated", *flags)


def event(project, reservation, role="engineer"):
    return dict(cwd=str(project), session_id="fixture", tool_use_id="call1", hook_event_name="PreToolUse", tool_name="collaborationspawn_agent",
                tool_input=dict(agent_type=role, message=reservation["message_prefix"] + "\nImplement"))


def store(project):
    return project.parent / ".agentic/workers/reservations.sqlite3"


def denied(result, reason):
    assert result.returncode == 2 and reason in result.stderr, result


def test_baselines(project):
    denied(prepare(project), "unborn")
    commit(project)
    git(project, "remote", "add", "upstream", "/none")
    denied(prepare(project), "missing origin")
    git(project, "remote", "add", "origin", str(project.parent / "missing"))
    denied(prepare(project), "fetch failed")
    assert not store(project).exists()


def test_deleted_remote_base_even_with_cached_ref(ready):
    git(ready, "fetch", "origin")
    git(ready.parent / "origin", "update-ref", "-d", "refs/heads/main")
    denied(prepare(ready), "missing remote base origin/main")


@pytest.mark.parametrize("refusal", ["missing remote base origin/main", "no base branch found on origin"])
def test_refusal_commands_repair_an_unfetched_rename(ready, refusal):
    (ready / "AGENTS.md").write_text("# Fixture\n")
    git(ready, "fetch", "-q", "origin")
    git(ready, "remote", "set-head", "origin", "main")
    origin = ready.parent / "origin"
    git(origin, "branch", "develop")
    git(origin, "branch", "-m", "main", "trunk")
    git(origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
    if refusal.startswith("missing"):
        git(ready, "branch", "develop")
        result = prepare(ready)
    else:
        git(ready, "update-ref", "-d", "refs/remotes/origin/main")
        result = run(ready, "base-branch", ready)
    denied(result, refusal)
    commands = re.findall(r"`git ([^`]+)`", result.stderr)
    assert len(commands) == 2
    for command in commands:
        git(ready, *command.split())
    assert run(ready, "base-branch", ready).stdout.strip() == "trunk"
    assert prepare(ready).returncode == 0


def test_documents_are_bound_to_the_project_root(project):
    commit(project)
    (project / "sub").mkdir()
    denied(prepare_documents(project / "sub", "x.md"), "project root")
    result = prepare_documents(project.parent, "elsewhere/x.md", cwd=project)
    assert result.returncode == 0, result.stderr
    denied(run(project, "claim-worker", event=event(project, json.loads(result.stdout), "worker")), "given as --checkout")


def test_documents_and_reserved_worktree_exclude_each_other(project):
    commit(project)
    worktree = project / ".agentic/worktrees/one"
    git(project, "worktree", "add", "-qb", "one", worktree)
    reservation = json.loads(prepare(project).stdout)
    denied(prepare_documents(worktree, "notes.md"), "another worker holds")
    assert run(project, "release-worker", reservation["dispatch_id"]).returncode == 0
    assert prepare_documents(worktree, "notes.md").returncode == 0
    denied(prepare(project), "already reserved")


def test_local_base_without_remotes(project):
    agents = project / "AGENTS.md"
    agents.write_text("# Fixture\n")
    denied(run(project, "base-branch", project), "no local base")
    commit(project)
    git(project, "branch", "develop")
    git(project, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
        "commit", "-q", "--allow-empty", "-m", "newer")
    worktree = project / ".agentic/worktrees/one"
    git(project, "worktree", "add", "-qb", "one", worktree)

    def base():
        found = [run(project, "base-branch", path) for path in (project, worktree)]
        assert (found[0].returncode, found[0].stdout, found[0].stderr) == (
            found[1].returncode, found[1].stdout, found[1].stderr)
        return found[0]

    assert base().stdout.strip() == "main"
    agents.write_text("BASE_BRANCH: develop\n")
    assert base().stdout.strip() == "develop"
    agents.write_text("BASE_BRANCH: gone\n")
    denied(base(), "missing local base gone")
    agents.write_text("Uncommitted edit\n")
    reservation = json.loads(prepare(project).stdout)
    assert stored_base(project, reservation) == "main"
    assert run(project, "claim-worker", event=event(project, reservation)).returncode == 0
    assert agents.read_text() == "Uncommitted edit\n"
    git(project, "checkout", "-q", "--detach")
    denied(base(), "no local base")


def stored_base(project, reservation):
    with sqlite3.connect(store(project)) as db:
        return json.loads(db.execute("SELECT record FROM reservations WHERE token=?",
                                     (reservation["dispatch_id"],)).fetchone()[0])["base"]


def test_local_review_and_fix_pass_without_remotes(project):
    commit(project)
    worktree = project / ".agentic/worktrees/one"
    git(project, "worktree", "add", "-qb", "one", worktree)
    plan, review = project.parent / "plan", project.parent / "review"
    plan.write_text("Build the feature")
    approval = signed_review(project, plan)
    evidence = ["--plan", plan, "--review", review]
    review.write_text(json.dumps(dict(approval, base_commit="obsolete")))
    denied(prepare(project, risk="Elevated", evidence=evidence), "stale review")
    git(worktree, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
        "commit", "-q", "--allow-empty", "-m", "first pass")
    denied(prepare(project), "clean dedicated worker branch at main")
    review.write_text(json.dumps(dict(approval, base_commit=git(worktree, "rev-parse", "HEAD"))))
    result = prepare(project, risk="Elevated", evidence=[*evidence, "--ticket-branch", "one"])
    assert result.returncode == 0, result.stderr


def signed_review(ready, plan):
    return dict(task="t1", reviewer="skeptic", verdict="approved", open_questions=[],
                base_commit=git(ready, "rev-parse", "HEAD"),
                plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
                scope=dict(source_ref="ticket:accepted-work", outcome="Private target outcome",
                           acceptance=["Private criterion"], architecture="preserved",
                           correction_check="none-applicable"))


def test_plan_review_and_revision(ready):
    plan = ready.parent / "plan"
    review = ready.parent / "review"
    evidence = ["--plan", plan, "--review", review]
    denied(prepare(ready, risk="Elevated"), "Architect plan")
    plan.write_text("Build the feature")
    denied(prepare(ready, risk="Elevated", evidence=evidence), "Skeptic sign-off")
    approval = signed_review(ready, plan)
    for key, value in (("task", "wrong"), ("open_questions", ["why?"]), ("verdict", "rejected")):
        review.write_text(json.dumps({**approval, key: value}))
        denied(prepare(ready, risk="Elevated", evidence=evidence), "approval")
    assert not (ready / ".git/refs/remotes/origin/main").exists()
    review.write_text(json.dumps({**approval, "base_commit": "obsolete"}))
    denied(prepare(ready, risk="Elevated", evidence=evidence), "stale review")
    assert not git(ready, "for-each-ref", "refs/remotes/origin")
    review.write_text(json.dumps(approval))
    approved = json.loads(prepare(ready, risk="Elevated", evidence=evidence).stdout)
    plan.write_text("Different scope")
    denied(run(ready, "claim-worker", event=event(ready, approved)), "approval")


def test_missing_scope_and_architecture_approval_before_mutation(ready):
    plan, review = ready.parent / "plan", ready.parent / "review"
    plan.write_text("Keep the accepted architecture")
    evidence = ["--plan", plan, "--review", review]
    approval = signed_review(ready, plan)
    scope = approval.pop("scope")
    review.write_text(json.dumps(approval))
    denied(prepare(ready, risk="Elevated", evidence=evidence), "scope")
    for field, values in (
        ("source_ref", (None, " ", "plan:42", "agent:engineer", "ticket:")), ("outcome", (False, "\n")),
        ("acceptance", ([], "ok", [False], ["one", "  "])),
        ("correction_check", (None, "unchecked")), ("architecture", (None, "changed")),
    ):
        for value in values:
            review.write_text(json.dumps(dict(approval, scope={**scope, field: value})))
            denied(prepare(ready, risk="Elevated", evidence=evidence), field)
    changed = dict(scope, architecture="approved-change")
    for reference in (None, True, "operator:", "operator: ", "plan:42", "agent:approved"):
        review.write_text(json.dumps(dict(approval, scope=dict(changed, approval_ref=reference))))
        denied(prepare(ready, risk="Elevated", evidence=evidence), "approval_ref")
    denied(prepare(ready, risk="Elevated", evidence=[*evidence, "--single-review"]), "full Elevated")
    assert not git(ready, "for-each-ref", "refs/remotes/origin")
    assert not store(ready).exists()


@pytest.mark.parametrize("correction", ["none-applicable", "memory-verified", "inbox-verified"])
def test_reviewed_scope_bound_without_storing_text(ready, correction):
    plan, review = ready.parent / "plan", ready.parent / "review"
    plan.write_text("Implement the accepted request")
    approval = signed_review(ready, plan)
    scope = approval["scope"]
    scope["correction_check"] = correction
    if correction != "none-applicable":
        scope.update(architecture="approved-change", approval_ref="operator:private-decision")
    review.write_text(json.dumps(approval))
    result = prepare(ready, risk="Elevated", evidence=["--plan", plan, "--review", review])
    assert result.returncode == 0, result.stderr
    payload = event(ready, json.loads(result.stdout))
    if scope["architecture"] == "approved-change":
        review.write_text(json.dumps(dict(approval, scope=dict(scope, approval_ref="plan:42"))))
        denied(run(ready, "claim-worker", event=payload), "approval_ref")
    for field, value in (("outcome", "A different outcome"), ("acceptance", ["A different check"]),
                         ("approval_ref", "operator:replacement"), ("base_commit", "changed")):
        altered = dict(approval, scope={**scope, field: value})
        if field == "base_commit":
            altered = dict(approval, base_commit=value)
        review.write_text(json.dumps(altered))
        denied(run(ready, "claim-worker", event=payload), "review evidence changed")
    review.write_text(json.dumps(approval, sort_keys=True, indent=2))
    assert run(ready, "claim-worker", event=payload).returncode == 0
    db = store(ready).read_bytes()
    for secret in (b"Private target outcome", b"Private criterion", b"ticket:accepted-work", b"operator:private-decision"):
        assert secret not in db


def test_exclusive_claim_and_release(ready):
    initial = git(ready, "status", "--porcelain")
    with ThreadPoolExecutor(2) as pool:
        ok, conflict = sorted(pool.map(prepare, [ready, ready]), key=lambda r: r.returncode)
    denied(conflict, "already reserved")
    first = json.loads(ok.stdout)
    second = json.loads(prepare(ready, "two").stdout)
    assert first["checkout"] != second["checkout"]
    denied(run(ready, "claim-worker", event=event(ready, first, "worker")), "role")
    bad = event(ready, first)
    bad["tool_input"]["message"] = bad["tool_input"]["message"].replace(first["checkout"], str(ready))
    denied(run(ready, "claim-worker", event=bad), "prefix")
    for reservation in (first, second):
        payload = event(ready, reservation)
        assert run(ready, "claim-worker", event=payload).returncode == 0
        denied(run(ready, "claim-worker", event=payload), "already claimed")
    denied(prepare(ready), "already reserved")
    denied(run(ready, "release-worker", "wrong"), "unknown")
    assert run(ready, "release-worker", first["dispatch_id"]).returncode == 0
    assert prepare(ready).returncode == 0
    assert git(ready, "status", "--porcelain") == initial == ""


def test_launch_denials_are_distinct_safe_and_do_not_consume(ready):
    reservation = json.loads(prepare(ready).stdout)
    good = event(ready, reservation)
    token, message = reservation["dispatch_id"], good["tool_input"]["message"]

    def tool(**fields):
        return dict(good, tool_input=dict(good["tool_input"], **fields))

    no_message = dict(good, tool_input=dict(agent_type="engineer"))
    no_session = {key: value for key, value in good.items() if key != "session_id"}
    cases = (
        (dict(good, tool_input="opaque"), "not a JSON object"),
        (dict(good, hook_event_name="PostToolUse"), "expected PreToolUse"),
        (dict(good, tool_name="shell"), "unrecognized launch tool"),
        (dict(good, agent_id="child"), "nested launch"),
        (no_session, "missing Codex launch identity (session_id)"),
        (dict(good, tool_use_id=""), "missing Codex launch identity (tool_use_id)"),
        (dict(good, cwd=None), "cwd is missing or not a string"),
        (dict(good, cwd=str(ready / "missing")), "cwd cannot be resolved"),
        (dict(good, cwd=str(ready / ".agentic")), "cwd does not match"),
        (tool(items=[]), "items (list) alongside"),
        (no_message, "message is missing or not a string"),
        (tool(message=message.replace("\n", "\\n")), "literal backslash-n"),
        (tool(message="gAAAA" + "X" * 1607), "no dispatch prefix; run ds-codex-dispatch prepare-worker"),
        (tool(message=message.replace(token, token.upper())), "malformed dispatch ID"),
        (tool(message=message.replace(token, "0" * 32)), "unknown worker reservation; run ds-codex-dispatch prepare-worker"),
        (tool(agent_type="worker"), "role does not match"),
        (tool(message=message.replace(reservation["checkout"], str(ready))), "message prefix does not match"),
    )
    reasons = set()
    for payload, reason in cases:
        result = run(ready, "claim-worker", event=payload)
        denied(result, reason)
        for private in (token, str(ready), "Implement", "XXXX"):
            assert private not in result.stderr, (reason, result.stderr)
        reasons.add(result.stderr)
    for result, reason in ((run(ready, "bind-worker", event=good), "expected PostToolUse"),
                           (run(ready, "claim-worker"), "not valid JSON")):
        denied(result, reason)
        reasons.add(result.stderr)
    assert len(reasons) == len(cases) + 2
    denied(run(ready, "bind-worker", event=dict(good, hook_event_name="PostToolUse")), "not been claimed")
    assert run(ready, "claim-worker", event=dict(good, cwd=".")).returncode == 0
    denied(run(ready, "claim-worker", event=good), "already claimed")
    assert run(ready, "release-worker", token).returncode == 0
    denied(run(ready, "claim-worker", event=good), "unknown worker reservation")


def test_bind_exception_reports_type_without_path(ready):
    reservation = json.loads(prepare(ready).stdout)
    pre = event(ready, reservation)
    assert run(ready, "claim-worker", event=pre).returncode == 0
    missing = ready.parent / "private-transcript.jsonl"
    post = dict(pre, hook_event_name="PostToolUse", transcript_path=str(missing),
                tool_response=json.dumps({"task_name": "/root/a"}))
    result = run(ready, "bind-worker", event=post)
    denied(result, "invalid worker dispatch (FileNotFoundError)")
    assert str(missing) not in result.stderr and "private-transcript" not in result.stderr


def test_primary_alias_unrelated_clone_and_dirty_worker(ready):
    trees = ready / ".agentic/worktrees"
    (trees / "alias").symlink_to(ready)
    git(ready, "clone", "-q", str(ready), str(trees / "clone"))
    for checkout in (ready, "alias", "clone"):
        denied(prepare(ready, checkout), "distinct registered")
    reservation = json.loads(prepare(ready).stdout)
    (trees / "one/dirty").touch()
    denied(run(ready, "claim-worker", event=event(ready, reservation)), "clean dedicated")


def test_shared_branch_and_claim_from_subdirectory(ready):
    subdir = ready / ".agentic"
    reservation = json.loads(prepare(ready).stdout)
    git(ready, "worktree", "add", "--force", ".agentic/worktrees/other", "one")
    denied(prepare(ready, "other"), "dedicated")
    denied(run(subdir, "claim-worker", event=event(subdir, reservation)), "dedicated")
    other = json.loads(prepare(ready, "two").stdout)
    assert run(subdir, "claim-worker", event=event(subdir, other)).returncode == 0


def test_ticket_requires_exact_local_and_remote_branch(ready):
    worker = ready / ".agentic/worktrees/one"
    args = ["--ticket-branch", "one"]
    denied(prepare(ready, evidence=args), "missing remote ticket branch")
    git(worker, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
        "commit", "--allow-empty", "-qm", "seed plan")
    git(worker, "push", "origin", "one")
    denied(prepare(ready), "dedicated")
    denied(prepare(ready, "two", evidence=args), "must match")
    result = prepare(ready, evidence=args)
    assert result.returncode == 0, result.stderr
    assert run(ready, "claim-worker", event=event(ready, json.loads(result.stdout))).returncode == 0


def test_ticket_must_contain_current_base(ready):
    git(ready, "push", "origin", "one")
    git(ready, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
        "commit", "--allow-empty", "-qm", "advance main")
    git(ready, "push", "origin", "main")
    denied(prepare(ready, evidence=["--ticket-branch", "one"]), "must descend")


OPAQUE = "gAAAA" + "X" * 1607


def named_event(project, reservation, role="engineer", **fields):
    tool = dict(agent_type=role, task_name=reservation["task_name"], message=OPAQUE)
    return dict(event(project, reservation, role), tool_input=dict(tool, **fields))


def stored(project, token):
    with sqlite3.connect(store(project)) as db:
        return db.execute("SELECT state, agent FROM reservations WHERE token=?", (token,)).fetchone()


def test_named_launch_claims_and_binds_without_reading_message(ready):
    reservation = json.loads(prepare(ready).stdout)
    assert reservation["task_name"] == "ds_" + reservation["dispatch_id"]
    pre = named_event(ready, reservation)
    result = run(ready, "claim-worker", event=pre)
    assert result.returncode == 0, result.stderr
    path = "/root/" + reservation["task_name"]
    transcript = ready.parent / "transcript.jsonl"
    item = dict(type="SubAgentActivity", kind="started", id="call1", agent_path=path, agent_thread_id="child")
    transcript.write_text(json.dumps(dict(type="event_msg", payload=dict(thread_id="fixture", item=item))) + "\n")
    post = dict(pre, hook_event_name="PostToolUse", transcript_path=str(transcript),
                tool_response=json.dumps({"task_name": path}))
    result = run(ready, "bind-worker", event=post)
    assert result.returncode == 0, result.stderr
    assert stored(ready, reservation["dispatch_id"]) == ("bound", "child")


def test_named_launch_has_no_message_fallback(ready):
    reservation = json.loads(prepare(ready).stdout)
    for value in (None, ""):
        payload = named_event(ready, reservation, task_name=value,
                              message=reservation["message_prefix"] + "\nImplement")
        denied(run(ready, "claim-worker", event=payload), "task_name is empty or not a string")
    assert run(ready, "claim-worker", event=event(ready, reservation)).returncode == 0


def test_named_carrier_selects_only_its_reservation(ready):
    first = json.loads(prepare(ready).stdout)
    second = json.loads(prepare(ready, "two").stdout)
    mixed = named_event(ready, first, message=second["message_prefix"] + "\nImplement")
    assert run(ready, "claim-worker", event=mixed).returncode == 0
    assert stored(ready, first["dispatch_id"]) == ("claimed", None)
    assert stored(ready, second["dispatch_id"]) == ("prepared", None)
    assert run(ready, "claim-worker", event=event(ready, second)).returncode == 0


def test_named_denials_are_distinct_safe_and_do_not_consume(ready):
    reservation = json.loads(prepare(ready).stdout)
    other = json.loads(prepare(ready, "two").stdout)
    token, name = reservation["dispatch_id"], reservation["task_name"]
    claimed = named_event(ready, other)
    assert run(ready, "claim-worker", event=claimed).returncode == 0
    groups = (
        ((dict(task_name=None), dict(task_name=""), dict(task_name=7)), "task_name is empty or not a string"),
        ((dict(task_name=name.upper()), dict(task_name="ds_" + token.upper()),
          dict(task_name="ds_" + token[:31]), dict(task_name="tester"), dict(task_name=token),
          dict(task_name="x" + name + "y")), "task_name is not a prepared dispatch name"),
        ((dict(task_name="ds_" + "0" * 32),), "unknown worker reservation; run ds-codex-dispatch prepare-worker"),
        ((dict(agent_type="worker"),), "role does not match"),
        ((dict(items=[]),), "send the brief in message only and omit items"),
        ((dict(message=None),), "message is missing or not a string"),
    )
    reasons = set()
    for variants, reason in groups:
        for fields in variants:
            result = run(ready, "claim-worker", event=named_event(ready, reservation, **fields))
            denied(result, reason)
            reasons.add(result.stderr)
    result = run(ready, "claim-worker", event=claimed)
    denied(result, "already claimed")
    reasons.add(result.stderr)
    for text in reasons:
        for private in (token, other["dispatch_id"], str(ready), "XXXX"):
            assert private not in text, text
    assert len(reasons) == len(groups) + 1
    assert run(ready, "claim-worker", event=named_event(ready, reservation)).returncode == 0


def test_unprefixed_v1_reason_names_task_name(ready):
    reservation = json.loads(prepare(ready).stdout)
    payload = event(ready, reservation)
    payload["tool_input"]["message"] = OPAQUE
    denied(run(ready, "claim-worker", event=payload), "on Codex multi-agent v2 pass its task_name instead")
