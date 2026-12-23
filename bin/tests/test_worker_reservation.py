"""Exercise ds-worker and the real Claude hooks: a chat in repository A, a worker in repository B."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ROLE = "cross-repo-engineer"
SPELLINGS = ("Cross Repo Engineer", "CROSS_REPO_ENGINEER", "crossRepoEngineer")
ISOLATION, WRITE, READ = (f"enforce-worktree-{name}.py" for name in ("isolation-spawn", "write", "read"))


def git(cwd, *args):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()


def overlong_link(folder, end):
    """Return a short path that opens end, although the real folder of its last link has a path over the system limit."""
    folder.mkdir()
    script = 'for i in 1 2 3 4 5 6 7; do mkdir -p "$1"; ln -s "$1" e; cd e; done; ln -s "$2" out'
    subprocess.run(["sh", "-ec", script, "sh", "/".join(["n" * 250] * 3), str(end)], cwd=folder, check=True)
    return folder / "e/e/e/e/e/e/e/out"


def hide_reservation(world):
    """Move the checkout's reservation to a folder that exists but cannot be read, and return its parent."""
    hidden = world.home / "hidden"
    (hidden / "in/tree").mkdir(parents=True)
    world.store("UPDATE reservations SET checkout=? WHERE checkout=?", str(hidden / "in/tree"), str(world.checkout))
    hidden.chmod(0)
    return hidden


class World:
    def __init__(self, home, b):
        self.home, self.a, self.b, self.hooks = home, home / "a", b, REPO / "hooks"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "AE_", "AGENTIC_", "CLAUDE", "CODEX_"))}
        self.env.update(HOME=str(home), CLAUDE_CODE_SESSION_ID="chat", GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.com")
        self.profile = home / ".claude"
        self.profile.mkdir()
        self.configure("default")
        for repo in (self.a, self.b):
            subprocess.run(["git", "init", "-qb", "main", str(repo)], env=self.env, check=True)
            (repo / "AGENTS.md").write_text("BASE_BRANCH: main\n")
            (repo / ".gitignore").write_text("/.agentic/\n/.claude/\n/b/\n")
            for args in (["add", "."], ["commit", "-qm", "base"], ["clone", "-q", "--bare", ".", f"{home}/{repo.name}.git"],
                         ["remote", "add", "origin", f"{home}/{repo.name}.git"]):
                subprocess.run(["git", *args], cwd=repo, env=self.env, check=True)
        self.checkout, self.sibling = (self.b / ".agentic/worktrees" / name for name in ("one", "two"))
        for tree in (self.checkout, self.sibling):
            git(self.b, "worktree", "add", "-qb", tree.name, str(tree))
        self.own, self.engineer = (self.a / ".claude/worktrees" / name for name in ("agent-w", "agent-e"))
        for tree in (self.own, self.engineer):
            git(self.a, "worktree", "add", "-qb", tree.name, str(tree))
        self.register(self.hooks.parent)

    def configure(self, profile):
        (self.profile / "agentic-engineering.json").write_text(json.dumps(dict(mode="opt-out", profile=profile)))

    def register(self, root, drop=None, **extra):
        hooks = {}
        for event, tool, script in (("PreToolUse", "Agent", ISOLATION), ("PostToolUse", "Agent", ISOLATION),
                                    *(("PreToolUse", tool, WRITE) for tool in ("Write", "Edit", "MultiEdit"))):
            if drop != (event, tool):
                command = f"test -f {root}/hooks/{script} && python3 {root}/hooks/{script} || exit 0"
                hooks.setdefault(event, []).append(dict(matcher=tool, hooks=[dict(type="command", command=command)]))
        (self.profile / "settings.json").write_text(json.dumps(dict(hooks=hooks, **extra)))

    def worker(self, *args, cwd=None, **env):
        merged = {k: v for k, v in {**self.env, **env}.items() if v is not None}
        return subprocess.run([REPO / "bin/ds-worker", *map(str, args)], cwd=cwd or self.a, env=merged,
                              capture_output=True, text=True)

    def prepare(self, *extra, checkout=None, target=None, approval="operator:msg-1", risk="Low", role=ROLE, **env):
        args = ["prepare", "--checkout", checkout or self.checkout, "--role", role, "--task", "t1", "--risk", risk,
                "--target-repo", target or self.b, *extra]
        return self.worker(*args, *(["--target-approval", approval] if approval else []), **env)

    def reserve(self, *extra, **options):
        result = self.prepare(*extra, **options)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def codex(self, checkout, *args, **env):
        command = args or ("prepare-worker", "--role", "engineer", "--task", "t1", "--risk", "Low", "--checkout", checkout)
        return subprocess.run([REPO / "bin/ds-codex-dispatch", *command], cwd=self.b,
                              env={**self.env, "CODEX_THREAD_ID": "codex", **env},
                              capture_output=True, text=True)

    def hook(self, script, tool, tool_input, event="PreToolUse", env=None, **fields):
        """Return "" for a pass, otherwise the refusal text."""
        payload = dict(session_id="chat", cwd=str(self.a), hook_event_name=event, tool_name=tool,
                       tool_input=tool_input, tool_use_id="call")
        payload.update(fields)
        result = subprocess.run([sys.executable, self.hooks / script], input=json.dumps(payload), text=True,
                                env={**self.env, "CLAUDE_PROJECT_DIR": str(self.a), **(env or {})},
                                cwd=self.a, capture_output=True, timeout=5)
        assert result.returncode == 0 and not result.stderr, result
        if not result.stdout:
            return ""
        out = json.loads(result.stdout)
        return out["reason"] if "reason" in out else out["hookSpecificOutput"]["permissionDecisionReason"]

    def launch(self, reservation, role=ROLE, prompt=None, isolation="worktree", **fields):
        tool = dict(description="x", subagent_type=role, prompt=prompt or reservation["message_prefix"] + "\nBrief")
        if isolation:
            tool["isolation"] = isolation
        return self.hook(ISOLATION, "Agent", tool, **fields)

    def link(self, reservation, agent="w", **fields):
        return self.launch(reservation, event="PostToolUse",
                           tool_response=dict(isAsync=True, status="async_launched", agentId=agent), **fields)

    def write(self, target, agent="w", role=ROLE, cwd=None, tool="Write", script=WRITE, **fields):
        identity = dict(agent_id=agent, agent_type=role) if agent else {}
        return self.hook(script, tool, dict(file_path=str(target)), cwd=str(cwd or self.own), **identity, **fields)

    def outside(self):
        nested = self.checkout / "nested"
        if not nested.exists():
            git(self.b, "worktree", "add", "-qb", "nested", str(nested))
            plain = self.home / "plain"
            plain.mkdir()
            (plain / "file").touch()
            (self.checkout / "link").symlink_to(plain)
            (self.checkout / "alias").symlink_to(plain / "file")
            os.link(self.b / "AGENTS.md", self.checkout / "hard")
        return (self.a / "x", self.own / "x", self.b / "AGENTS.md", self.sibling / "x", nested / "x",
                self.checkout / ".git", self.checkout / ".GIT", self.b / ".git/worktrees/one/HEAD",
                self.checkout / "link/x", self.checkout / "alias", self.checkout / "hard",
                f"{self.checkout}/../two/x", "x", self.home / "scratch")

    def store(self, sql, *values):
        with sqlite3.connect(self.home / ".agentic/workers/reservations.sqlite3") as db:
            return db.execute(sql, values).fetchall()


@pytest.fixture
def world(tmp_path):
    home = tmp_path.resolve() / "home"
    home.mkdir()
    return World(home, home / "b")


@pytest.fixture
def linked(world):
    reservation = world.reserve()
    assert world.launch(reservation) == "" and world.link(reservation) == ""
    return world, reservation


def test_whole_life_from_an_installed_snapshot(world):
    snapshot = subprocess.check_output(
        ["bash", "-ec", 'source scripts/lib/hooks-snapshot.sh; sync_hooks_snapshot "$PWD" >/dev/null; '
                        'hooks_snapshot_dir "$PWD"'], cwd=REPO, env=world.env, text=True).strip()
    world.hooks = Path(snapshot) / "hooks"
    world.register(snapshot)
    reservation = world.reserve()
    assert reservation["enforced"] is True and reservation["checkout"] == str(world.checkout)
    assert reservation["task_name"] == "ds_" + reservation["dispatch_id"]
    store = world.home / ".agentic/workers/reservations.sqlite3"
    assert store.stat().st_mode & 0o777 == 0o600 and store.parent.stat().st_mode & 0o777 == 0o700
    assert world.launch(reservation) == "" and world.link(reservation) == ""
    for tool in ("Write", "Edit", "MultiEdit"):
        assert world.write(world.checkout / "new/file.py", tool=tool) == ""
    git(world.checkout, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "--allow-empty", "-qm", "work")
    assert world.write(world.checkout / "AGENTS.md") == ""
    assert world.worker("release", reservation["dispatch_id"], cwd=world.home).returncode == 0
    assert "no live reservation" in world.write(world.checkout / "AGENTS.md")


def test_worker_writes_nothing_else_first_run_or_resumed(linked):
    world, _ = linked
    for cwd in (world.own, world.a):
        assert world.write(world.checkout / "AGENTS.md", cwd=cwd) == ""
        for target in world.outside():
            assert ROLE in world.write(target, cwd=cwd), target
    for fields in (dict(session_id="other"), dict(env=dict(CLAUDE_CONFIG_DIR=str(world.home))), dict(agent="other")):
        assert world.write(world.checkout / "x", **fields), fields
    git(world.checkout, "switch", "-qc", "moved")
    assert "branch changed" in world.write(world.checkout / "x")


def test_unlinked_and_released_workers_write_nothing(world):
    def refused_everywhere():
        for target in (world.checkout / "x", world.own / "x", world.a / "x", world.b / "x", world.home / "scratch"):
            for role in (ROLE, *SPELLINGS):
                assert "no live reservation" in world.write(target, role=role)

    refused_everywhere()
    reservation = world.reserve()
    refused_everywhere()
    assert "has not been claimed" in world.link(reservation)
    assert world.launch(reservation) == ""
    assert "not claimed by this launch" in world.link(reservation, tool_use_id="other")
    refused_everywhere()
    assert world.worker("release", reservation["dispatch_id"]).returncode == 0
    late = world.link(reservation)
    assert "Stop the worker" in late and reservation["dispatch_id"] not in late
    refused_everywhere()


def test_refused_launches_leave_the_reservation_usable(world):
    reservation = world.reserve()
    forged = reservation["message_prefix"].replace(str(world.checkout), str(world.sibling))
    for reason, fields in (
        ("another harness, session", dict(session_id="other")),
        ("another harness, session", dict(env=dict(CLAUDE_CONFIG_DIR=str(world.home)))),
        ("only the conductor", dict(agent_id="child", agent_type="engineer")),
        ('isolation: "worktree"', dict(isolation=None)),
        ("message_prefix", dict(prompt="Write code")),
        ("message_prefix", dict(prompt=forged + "\nBrief")),
        ("unknown worker reservation", dict(prompt=forged.replace(reservation["dispatch_id"], "0" * 32) + "\nBrief")),
        *(("exact name", dict(role=role)) for role in SPELLINGS),
        *(("exact name", dict(role=role, prompt="Write code", isolation=None)) for role in SPELLINGS),
        ("carries a worker reservation", dict(role="engineer")),
        ("carries a worker reservation", dict(role="general-purpose")),
    ):
        text = world.launch(reservation, **fields)
        assert reason in text and reservation["dispatch_id"] not in text, (fields, text)
    (world.checkout / "dirty").touch()
    assert "clean dedicated" in world.launch(reservation)
    (world.checkout / "dirty").unlink()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(world.launch, [reservation, reservation]))
    assert sorted(map(bool, results)) == [False, True], results
    assert "already claimed" in world.launch(reservation)
    log = (world.a / ".agentic/.enforcement-fires.jsonl").read_text()
    assert "launch refused" in log and reservation["dispatch_id"] not in log


def test_changed_review_is_refused_at_launch(world):
    plan, review = world.home / "plan", world.home / "review"
    plan.write_text("Build it")
    approval = dict(task="t1", reviewer="skeptic", verdict="approved", open_questions=[],
                    base_commit=git(world.b, "rev-parse", "HEAD"),
                    plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
                    scope=dict(source_ref="operator:msg-1", outcome="Feature", acceptance=["Works"],
                               architecture="preserved", correction_check="none-applicable"))
    assert "Architect plan" in world.prepare(risk="Elevated").stderr
    review.write_text(json.dumps(approval))
    reservation = world.reserve("--plan", plan, "--review", review, risk="Elevated")
    approval["scope"]["outcome"] = "Something else"
    review.write_text(json.dumps(approval))
    assert "review evidence changed" in world.launch(reservation)


def test_prepare_refusals(world):
    def refused(reason, *extra, **options):
        result = world.prepare(*extra, **options)
        assert result.returncode == 2 and reason in result.stderr, result

    refused("only the cross-repo-engineer role", role="engineer")
    refused("not the main worktree", target=world.a)
    refused("--target-approval", approval=None)
    refused("--target-approval", approval="agent:ok")
    refused("distinct registered linked", checkout=world.b)
    refused("pass --harness", CLAUDE_CODE_SESSION_ID=None)
    refused("pass --harness", CODEX_THREAD_ID="codex")
    refused("do not enforce cross-repository workers", CLAUDE_CODE_SESSION_ID=None, CODEX_THREAD_ID="codex")
    for switch in ("AE_WORKTREE_WRITE_GUARD_DISABLE", "AE_WORKTREE_ISOLATION_GUARD_DISABLE"):
        refused(switch, **{switch: "1"})
    for drop in (("PostToolUse", "Agent"), ("PreToolUse", "MultiEdit")):
        world.register(REPO, drop=drop)
        refused(f"for {drop[0]}({drop[1]}); run")
    old = world.home / "old"
    shutil.copytree(REPO / "hooks", old / "hooks")
    library = old / "hooks/lib/worker_reservation.py"
    library.write_text(library.read_text().replace('GUARDED = {"claude", "codex"}', "GUARDED = set()"))
    world.register(old)
    refused("install.sh")
    world.register(REPO, disableAllHooks=True)
    refused("disableAllHooks")
    world.register(REPO)
    (world.a / ".claude/settings.json").write_text('{"disableAllHooks": true}')
    refused("disableAllHooks")
    (world.a / ".claude/settings.json").unlink()
    agents = world.b / "AGENTS.md"
    agents.write_text(agents.read_text() + "agentic-engineering: opt-out\n")
    refused("not active")
    agents.write_text("BASE_BRANCH: main\n")
    assert not (world.home / ".agentic/workers").exists()
    assert world.prepare("--harness", "claude", CODEX_THREAD_ID="codex",
                         AGENTIC_CONFIG_DIR=str(world.profile)).returncode == 0


def test_single_review_follows_the_profile(world):
    world.configure("strict")
    assert "default or relaxed" in world.prepare("--single-review", risk="Elevated").stderr
    for profile in ("default", "relaxed"):
        world.configure(profile)
        reservation = world.reserve("--single-review", risk="Elevated")
        world.configure("strict")
        assert "default or relaxed" in world.launch(reservation)
        assert world.worker("release", reservation["dispatch_id"]).returncode == 0


def test_everyone_else_is_kept_out_of_the_checkout_only(world):
    reservation = world.reserve()
    token = reservation["dispatch_id"]
    assert world.launch(reservation) == ""
    link = world.home / "shortcut"
    link.symlink_to(world.checkout)
    aliases = [world.checkout / "x", link / "new/x"]
    upper = world.checkout.with_name("ONE")
    if upper.exists():
        aliases.append(upper / "x")
    for target in aliases:
        child = world.write(target, "e", "engineer", world.engineer)
        assert "Report to the conductor" in child and token not in child and "release" not in child
        assert f"release {token}" in world.write(target, None, cwd=world.a)
    for target in (world.engineer / "x", world.home / "scratch", world.b / "x", world.sibling / "x"):
        assert world.write(target, "e", "engineer", world.engineer) == ""
        assert world.write(target, None, cwd=world.a) == ""
    assert "PRIMARY" in world.write(world.a / "x", "e", "engineer", world.engineer)
    assert token not in (world.a / ".agentic/.enforcement-fires.jsonl").read_text()


def test_one_unreadable_checkout_leaves_the_other_reservations_alone(world):
    world.reserve()
    world.reserve(checkout=world.sibling)
    hidden = hide_reservation(world)
    try:
        assert "reserved for another worker" in world.write(world.sibling / "x", agent="e", role="engineer")
        for target in (f"{world.a}/{'n' * 300}/../x", "/.vol/1/2/x", overlong_link(world.a / "long", world.sibling) / "x"):
            assert "cannot be checked" in world.write(target, agent="e", role="engineer"), target
        assert world.write(world.own / "x", agent="e", role="engineer") == ""
    finally:
        hidden.chmod(0o700)


def test_unusable_store_or_library_refuses_only_the_worker(linked, tmp_path):
    world, reservation = linked
    store = world.home / ".agentic/workers/reservations.sqlite3"
    good = store.read_bytes()

    def only_worker_refused():
        assert ROLE in world.write(world.checkout / "x")
        assert ROLE in world.launch(reservation)
        assert world.write(world.engineer / "x", "e", "engineer", world.engineer) == ""
        assert world.write(world.checkout / "x", "e", "engineer", world.engineer) == ""

    store.write_bytes(b"not a database" * 100)
    only_worker_refused()
    store.write_bytes(good)
    world.store("PRAGMA user_version=2")
    only_worker_refused()
    before = store.read_bytes()
    assert "another version" in world.prepare(checkout=world.sibling).stderr and store.read_bytes() == before
    store.write_bytes(good)
    store.chmod(0o644)
    only_worker_refused()
    store.chmod(0o600)
    real = store.with_name("real")
    store.rename(real)
    only_worker_refused()
    store.symlink_to(real)
    only_worker_refused()
    store.unlink()
    real.rename(store)
    assert world.write(world.checkout / "x") == ""
    shutil.copytree(REPO / "hooks", tmp_path / "partial")
    (tmp_path / "partial/lib/worker_reservation.py").unlink()
    world.hooks = tmp_path / "partial"
    only_worker_refused()


def test_lock_and_slow_git_are_refused_within_the_hook_limit(linked, tmp_path):
    world, _ = linked
    store = world.home / ".agentic/workers/reservations.sqlite3"
    with sqlite3.connect(store) as db:
        db.execute("BEGIN EXCLUSIVE")
        start = time.monotonic()
        assert "locked" in world.write(world.checkout / "x")
        assert time.monotonic() - start < 4.5
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "git").write_text("#!/bin/sh\nexec sleep 10\n")
    (shim / "git").chmod(0o755)
    start = time.monotonic()
    assert "time limit" in world.write(world.checkout / "x", env=dict(PATH=f"{shim}:{world.env['PATH']}"))
    assert time.monotonic() - start < 4.5


def test_tampered_row_cannot_open_the_main_checkout(linked):
    world, _ = linked
    record = json.loads(world.store("SELECT record FROM reservations")[0][0])
    record["branch"] = "refs/heads/main"
    world.store("UPDATE reservations SET checkout=?, gitdir=?, record=?",
                str(world.b), str(world.b / ".git"), json.dumps(record))
    assert "changed" in world.write(world.b / "AGENTS.md")


def test_overlap_and_both_commands_exclude_each_other(world):
    # An ignored folder keeps the outer worktree clean.
    inner = world.checkout / ".claude/inner"
    git(world.b, "worktree", "add", "-qb", "inner", str(inner))
    for first, second in ((world.checkout, inner), (inner, world.checkout), (inner, inner)):
        token = world.reserve(checkout=first)["dispatch_id"]
        assert token in world.prepare(checkout=second).stderr
        assert "already reserved" in world.codex(second).stderr
        assert world.worker("release", token).returncode == 0
    held = world.codex(world.sibling)
    assert held.returncode == 0, held.stderr
    token = json.loads(held.stdout)["dispatch_id"]
    refused = world.prepare(checkout=world.sibling)
    assert refused.returncode == 2 and token in refused.stderr
    assert world.codex(None, "release-worker", token).returncode == 0
    assert world.store("SELECT * FROM reservations") == []


def test_row_from_the_earlier_codex_store_only_refuses_until_released(world):
    path = world.b / ".git/dinostack-workers.sqlite3"
    path.write_bytes(b"")
    assert world.worker("release", world.reserve()["dispatch_id"]).returncode == 0
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE workers (token TEXT PRIMARY KEY, checkout TEXT UNIQUE,"
                   "gitdir TEXT UNIQUE, record TEXT, claimed INTEGER DEFAULT 0)")
        db.execute("INSERT INTO workers VALUES ('old', ?, 'g', '{}', 1)", (str(world.checkout),))
    for result in (world.prepare(), world.codex(world.checkout)):
        assert result.returncode == 2 and "earlier Codex worker reservation" in result.stderr
    assert world.store("SELECT * FROM reservations") == []
    assert "unknown" in world.codex(None, "release-worker", "wrong").stderr
    assert world.codex(None, "release-worker", "old").returncode == 0
    assert world.prepare().returncode == 0


@pytest.mark.parametrize("kind", ["group-writable", "symlink"])
def test_shared_folder_others_can_change_is_refused(world, kind):
    folder = world.home / ".agentic"
    real = folder if kind == "group-writable" else world.home / "dotfiles"
    real.mkdir(exist_ok=True)
    if kind == "symlink":
        folder.symlink_to(real)
    real.chmod(0o775)
    for result in (world.prepare(), world.codex(world.checkout)):
        assert result.returncode == 2 and "unsafe type, owner or permissions" in result.stderr


def test_prepare_refuses_a_repository_too_slow_to_launch(world, tmp_path):
    (tmp_path / "git").write_text(f"""#!/bin/sh
case " $* " in *" status "*) sleep 3;; esac
exec {shutil.which("git")} "$@"
""")
    (tmp_path / "git").chmod(0o755)
    result = world.prepare(PATH=f"{tmp_path}:{world.env['PATH']}")
    assert result.returncode == 2 and "too slow" in result.stderr
    assert not (world.home / ".agentic/workers").exists()


def test_git_overrides_do_not_redirect_the_checks(world):
    override = dict(GIT_DIR=str(world.a / ".git"), GIT_WORK_TREE=str(world.a))
    reservation = world.reserve(**override)
    assert world.launch(reservation, env=override) == "" and world.link(reservation, env=override) == ""
    assert world.write(world.checkout / "x", env=override) == ""
    assert world.write(world.b / "x", env=override)


def test_prepare_refuses_a_target_inside_the_launching_repository(tmp_path):
    home = tmp_path.resolve() / "home"
    home.mkdir()
    world = World(home, home / "a/b")
    (world.a / "sub").mkdir()
    link = home / "link"
    link.symlink_to(world.b)
    for cwd in (world.a, world.a / "sub", world.own):
        refused = world.prepare(cwd=cwd, target=link, checkout=link / ".agentic/worktrees/one")
        assert refused.returncode == 2 and "inside the repository this chat runs in" in refused.stderr, (cwd, refused)
    assert "inside the repository" in world.prepare(cwd=home, CLAUDE_PROJECT_DIR=str(world.own)).stderr
    assert not (home / ".agentic/workers").exists()
    assert world.reserve("--harness", "gemini")["enforced"] is False


def test_target_nested_inside_the_chat_repository(tmp_path):
    home = tmp_path.resolve() / "home"
    home.mkdir()
    world = World(home, home / "a/b")
    reservation = world.reserve(cwd=home)
    target = world.checkout / "AGENTS.md"

    def read(path, **fields):
        return world.write(path, tool="Read", script=READ, **fields)

    assert read(target)
    assert world.launch(reservation) == "" and world.link(reservation) == ""
    assert read(target) == "" and world.write(target, tool="Edit") == ""
    assert read(target, role=SPELLINGS[0]) == ""
    assert read(world.a / "AGENTS.md") and read(world.b / "AGENTS.md")
    assert read(world.own / "AGENTS.md") == ""
    (home / ".agentic/workers/reservations.sqlite3").write_bytes(b"damaged" * 100)
    assert read(target) and read(world.own / "AGENTS.md") == ""


def test_release_by_another_session_and_unenforced_harness(linked):
    world, reservation = linked
    token = reservation["dispatch_id"]
    other = dict(CLAUDE_CODE_SESSION_ID="other")
    assert "--force" in world.worker("release", token, **other).stderr
    assert world.worker("release", token, "--force", **other).returncode == 0
    both = world.reserve()
    assert world.launch(both) == ""
    assert world.worker("release", both["dispatch_id"], CODEX_THREAD_ID="codex").returncode == 0
    claimed = world.reserve()
    assert world.launch(claimed) == ""
    assert "--force" in world.worker("release", claimed["dispatch_id"], **other).stderr
    assert world.worker("release", claimed["dispatch_id"]).returncode == 0
    (world.profile / "settings.json").unlink()
    unenforced = world.reserve("--harness", "gemini")
    assert unenforced["enforced"] is False
    assert json.loads(world.store("SELECT record FROM reservations")[0][0])["launcher"] == {"harness": "gemini"}
    assert "another harness" in world.launch(unenforced)
    assert world.write(world.checkout / "x", None)
    assert world.worker("release", unenforced["dispatch_id"], **other).returncode == 0
