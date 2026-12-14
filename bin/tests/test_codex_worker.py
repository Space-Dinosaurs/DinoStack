"""Exercise actual dispatch and Git with a private local origin."""

import hashlib
import json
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


def event(project, reservation, role="engineer"):
    return dict(cwd=str(project), session_id="fixture", tool_use_id="call1", hook_event_name="PreToolUse", tool_name="collaborationspawn_agent",
                tool_input=dict(agent_type=role, message=reservation["message_prefix"] + "\nImplement"))


def denied(result, reason):
    assert result.returncode == 2 and reason in result.stderr, result


def test_baselines(project):
    denied(prepare(project), "unborn")
    commit(project)
    denied(prepare(project), "missing origin")
    git(project, "remote", "add", "origin", str(project.parent / "missing"))
    denied(prepare(project), "fetch failed")
    assert not (project / ".git/dinostack-workers.sqlite3").exists()


def test_deleted_remote_base_even_with_cached_ref(ready):
    git(ready, "fetch", "origin")
    git(ready.parent / "origin", "update-ref", "-d", "refs/heads/main")
    denied(prepare(ready), "missing remote base origin/main")


def test_plan_review_and_revision(ready):
    plan = ready.parent / "plan"
    review = ready.parent / "review"
    evidence = ["--plan", plan, "--review", review]
    denied(prepare(ready, risk="Elevated"), "Architect plan")
    plan.write_text("Build the feature")
    denied(prepare(ready, risk="Elevated", evidence=evidence), "Skeptic sign-off")
    approval = dict(task="t1", reviewer="skeptic", verdict="approved", open_questions=[],
                    base_commit=git(ready, "rev-parse", "HEAD"),
                    plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest())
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
