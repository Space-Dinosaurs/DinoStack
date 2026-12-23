"""Run the registered Codex hooks from a snapshot: a chat in repository A, worktrees in repository B."""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from test_worker_reservation import REPO, ROLE, SPELLINGS, World, git, hide_reservation, overlong_link

CHAT = "01a29f4b-0000-7943-998d-000000000001"
CHILD = "01a29f4e-0000-7172-b9f5-000000000002"
CALL = "call_0000000000000000000000000000000a"
OPAQUE = "gAAAAAB" + "x" * 200
OFF = "BASE_BRANCH: main\nagentic-engineering: opt-out\n"


class CodexWorld(World):
    def __init__(self, home):
        super().__init__(home, home / "b")
        self.env.pop("CLAUDE_CODE_SESSION_ID")
        self.env["CODEX_THREAD_ID"] = CHAT
        self.codex_profile = home / ".codex"
        self.codex_profile.mkdir()
        for name in ("AGENTS.md", "agents"):
            (self.codex_profile / name).symlink_to(REPO / ".codex" / name)
        self.snapshot = Path(subprocess.check_output(
            ["bash", "-ec", 'source scripts/lib/hooks-snapshot.sh; sync_hooks_snapshot "$PWD" >/dev/null; '
                            'realpath "$(hooks_snapshot_dir "$PWD")"'], cwd=REPO, env=self.env, text=True).strip())
        (self.codex_profile / "hooks.json").symlink_to(self.snapshot / ".codex/config/hooks.json")
        self.off = home / "off"
        self.off.mkdir()
        subprocess.run(["git", "init", "-qb", "main", str(self.off)], env=self.env, check=True)
        (self.off / "AGENTS.md").write_text(OFF)
        self.transcript = home / "rollout.jsonl"
        self.transcript.touch()

    def fire(self, tool, tool_input, event="PreToolUse", env=None, **fields):
        """Return "" for a pass, otherwise the refusal text."""
        payload = dict(session_id=CHAT, turn_id="turn", transcript_path=str(self.transcript), cwd=str(self.a),
                       hook_event_name=event, model="m", permission_mode="bypassPermissions", tool_name=tool,
                       tool_input=tool_input, tool_use_id=CALL)
        payload.update(fields)
        groups = json.loads((self.snapshot / ".codex/config/hooks.json").read_text())["hooks"][event]
        command, = [hook["command"] for group in groups if re.search(group.get("matcher", "$^"), tool)
                    for hook in group["hooks"]]
        result = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), text=True, cwd=self.home,
                                env={**self.env, **(env or {})}, capture_output=True, timeout=20)
        assert result.returncode in (0, 2) and bool(result.returncode) == bool(result.stderr), result
        return result.stderr

    def reserve_own(self, checkout=None, role="engineer", cwd=None):
        result = subprocess.run(
            [REPO / "bin/ds-codex-dispatch", "prepare-worker", "--role", role, "--task", "t1", "--risk", "Low",
             "--checkout", checkout or self.checkout], cwd=cwd or self.b, env=self.env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def codex_launch(self, reservation, role=ROLE, **fields):
        tool = dict(agent_type=role, task_name=reservation["task_name"], fork_turns="none", message=OPAQUE)
        return self.fire("collaborationspawn_agent", tool, **fields)

    def codex_link(self, reservation, child=CHILD, **fields):
        path = "/root/" + reservation["task_name"]
        item = dict(type="SubAgentActivity", kind="started", id=CALL, agent_path=path, agent_thread_id=child)
        self.transcript.write_text(json.dumps(dict(type="event_msg", payload=dict(thread_id=CHAT, item=item))) + "\n")
        return self.codex_launch(reservation, event="PostToolUse", tool_response=json.dumps(dict(task_name=path)), **fields)

    def patch(self, target, child=CHILD, role=ROLE, body=None, **fields):
        identity = dict(agent_id=child, agent_type=role) if child else {}
        text = body or f"*** Add File: {target}\n+x"
        return self.fire("apply_patch", dict(command=f"*** Begin Patch\n{text}\n*** End Patch"),
                         tool_target_is_remote=False, **identity, **fields)

    def limit_hooks(self, seconds):
        hook = self.snapshot / ".codex/hooks/activation.py"
        text, count = re.subn(r"(?m)^(DEADLINE = time\.monotonic\(\) \+) \d+", rf"\1 {seconds}", hook.read_text())
        assert count == 1
        hook.write_text(text)

    def shell_patch(self, target, cwd=None, chat=None, **fields):
        """A patch run through the shell carries the folder the child chose, and the chat's folder."""
        return self.patch(target, cwd=str(cwd or self.off), workspace_cwd=str(chat or self.b),
                          parent_tool_use_id="exec-1", **fields)

    def release(self, token, *extra, **env):
        return subprocess.run([REPO / "bin/ds-codex-dispatch", "release-worker", token, *extra], cwd=self.home,
                              env={**self.env, **env}, capture_output=True, text=True)


@pytest.fixture
def world(tmp_path):
    home = tmp_path.resolve() / "home"
    home.mkdir()
    return CodexWorld(home)


@pytest.fixture
def linked(world):
    reservation = world.reserve()
    assert world.codex_launch(reservation) == "" and world.codex_link(reservation) == ""
    return world, reservation


def test_prepared_for_b_and_launched_from_a(linked):
    world, reservation = linked
    assert reservation["enforced"] is True
    assert world.patch(world.checkout / "new.py") == ""
    for cwd in (world.a, world.checkout, world.off):
        assert world.patch(world.checkout / "new.py", cwd=str(cwd)) == ""
        assert world.shell_patch("new.py", cwd=world.checkout) == ""
        for target in world.outside():
            if (target, cwd) == ("x", world.checkout):
                continue
            assert ROLE in world.patch(target, cwd=str(cwd)), (cwd, target)
    assert ROLE in world.shell_patch(f" {world.a}/x", cwd=world.checkout)
    assert ROLE in world.patch(None, body=f"*** Update File: {world.checkout}/new.py\n*** Move to: {world.b}/x\n@@\n-a\n+b")
    for fields in (dict(session_id="other"), dict(child="other"), dict(env=dict(CODEX_HOME=str(world.home)))):
        assert world.patch(world.checkout / "x", **fields), fields
    assert world.release(reservation["dispatch_id"]).returncode == 0
    for cwd in (world.a, world.checkout, world.off):
        assert "no live reservation" in world.patch(world.checkout / "x", cwd=str(cwd))


def test_unlinked_worker_patches_nothing(world):
    def refused_everywhere():
        for target in (world.checkout / "x", world.a / "x", world.b / "x", world.home / "scratch"):
            for cwd in (world.a, world.off):
                assert "no live reservation" in world.patch(target, cwd=str(cwd))
        assert "no live reservation" in world.patch(world.home / "scratch", role=SPELLINGS[0], cwd=str(world.off))

    refused_everywhere()
    reservation = world.reserve()
    assert "has not been claimed" in world.codex_link(reservation)
    refused_everywhere()
    assert world.codex_launch(reservation) == ""
    assert "already claimed" in world.codex_launch(reservation)
    refused_everywhere()
    assert world.release(reservation["dispatch_id"]).returncode == 0
    assert "unknown worker reservation" in world.codex_link(reservation)
    refused_everywhere()


def test_refused_launches_leave_the_reservation_usable(world):
    reservation = world.reserve()
    for reason, fields in (("another harness, session", dict(session_id="other")),
                           ("Nested", dict(agent_id="c", agent_type="engineer")),
                           ("role does not match", dict(role="engineer")),
                           *(("role does not match", dict(role=role)) for role in SPELLINGS)):
        text = world.codex_launch(reservation, **fields)
        assert reason in text and reservation["dispatch_id"] not in text, (fields, text)
    assert world.codex_launch(reservation) == ""


def test_ordinary_role_works_only_in_the_repository_it_is_launched_from(world):
    reservation = world.reserve_own(cwd=world.a)
    for cwd in (world.a, world.home):
        text = world.codex_launch(reservation, role="engineer", cwd=str(cwd))
        assert "claim-worker" in text and reservation["dispatch_id"] not in text
    assert "only in the repository it is launched from" in world.codex_launch(reservation, role="engineer")
    assert world.store("SELECT state FROM reservations") == [("prepared",)]
    assert world.codex_launch(reservation, role="engineer", cwd=str(world.sibling)) == ""


@pytest.mark.parametrize("layout", ("linked worktree", "submodule", "separate git dir", "bare repository"))
def test_own_repository_worker_in_every_layout(world, layout):
    origin, chat = f"{world.home}/b.git", world.home / "chat"
    if layout == "linked worktree":
        git(world.b, "worktree", "add", "-qb", "chat", str(chat))
    elif layout == "submodule":
        chat = world.a / "sub"
        git(world.a, "-c", "protocol.file.allow=always", "submodule", "add", "-q", origin, "sub")
    elif layout == "separate git dir":
        git(world.home, "clone", "-q", "--separate-git-dir", f"{world.home}/data", origin, str(chat))
    else:
        git(world.home, "clone", "-q", "--bare", origin, "bare.git")
        git(world.home / "bare.git", "worktree", "add", "-q", str(chat), "main")
    checkout = chat / ".agentic/worktrees/w"
    git(chat, "worktree", "add", "-qb", "w", str(checkout))
    assert world.prepare(checkout=checkout, target=chat).returncode == 2
    reservation = world.reserve_own(checkout, cwd=chat)
    own = dict(role="engineer", cwd=str(chat))
    assert "only in the repository it is launched from" in world.codex_launch(reservation, role="engineer")
    assert world.codex_launch(reservation, **own) == "" and world.codex_link(reservation, **own) == ""
    assert world.patch(checkout / "x", **own) == "" and world.patch(chat / "x", **own)
    assert world.release(reservation["dispatch_id"]).returncode == 0
    assert "no active reservation" in world.patch(checkout / "x", **own)


def test_own_repository_worker_keeps_its_limit_from_an_opted_out_folder(world):
    def unlinked():
        for target in (world.checkout / "x", world.b / "x"):
            for text in (world.shell_patch(target, role="engineer"), world.patch(target, role="engineer", cwd=str(world.b))):
                assert "no active reservation" in text or "reserved for another worker" in text, text

    unlinked()
    reservation = world.reserve_own()
    assert world.codex_launch(reservation, role="engineer", cwd=str(world.b)) == ""
    unlinked()
    assert world.codex_link(reservation, role="engineer", cwd=str(world.b)) == ""
    for fields in (dict(), dict(workspace_cwd=str(world.b))):
        fields.update(role="engineer", cwd=str(world.off))
        assert world.patch(world.checkout / "x", **fields) == ""
        assert world.patch(world.b / "x", **fields) and world.patch(world.off / "x", **fields)
    store = world.home / ".agentic/workers/reservations.sqlite3"
    good = store.read_bytes()
    store.write_bytes(b"damaged" * 100)
    unlinked()
    assert world.patch(world.checkout / "x", role="engineer", cwd=str(world.off)) == ""
    store.write_bytes(good)
    assert world.release(reservation["dispatch_id"]).returncode == 0
    unlinked()
    assert world.patch(world.checkout / "x", role="engineer", cwd=str(world.off)) == ""


def test_everyone_else_is_kept_out_of_the_reserved_checkout(linked):
    world, reservation = linked
    token = reservation["dispatch_id"]
    link = world.home / "shortcut"
    link.symlink_to(world.checkout)
    (world.home / "far/deep").mkdir(parents=True)
    away = world.home / "away"
    away.symlink_to(world.home / "far/deep")
    around = f"{away}/../{world.checkout.relative_to(world.home)}/x"
    (world.checkout / "deep").mkdir()
    into = world.home / "into"
    into.symlink_to(world.checkout / "deep")
    upper = world.checkout.with_name("ONE")
    for target in (world.checkout / "x", link / "x", f"{world.sibling}/../one/x", around, f"{into}/../x",
                   *([upper / "x"] if upper.exists() else [])):
        for cwd in (world.a, world.off):
            assert f"release {token}" in world.patch(target, None, cwd=str(cwd)), (target, cwd)
            for role in ("engineer", "learnings-agent"):
                text = world.patch(target, "other", role, cwd=str(cwd))
                assert "report to the conductor" in text and token not in text, (target, cwd, role)
    for cwd in (world.a, world.off):
        assert world.patch(world.sibling / "x", None, cwd=str(cwd)) == ""
    assert "delegate shippable edit" in world.patch(world.a / "code.py", None)


def test_control_characters_cannot_disguise_a_path(linked):
    """Codex drops tabs from a relative name, so ".<TAB>." means ".."."""
    world, _ = linked
    move = "*** Update File: a.py\n*** Move to: .\t./two/x\n@@\n-a\n+b"
    for fields in (dict(target=".\t./two/x"), dict(target=".g\tit"), dict(target=None, body=move)):
        assert ROLE in world.shell_patch(cwd=world.checkout, **fields), fields
    folder = world.b / ".agentic/tmp"
    folder.mkdir()
    for cwd, target in ((folder, ".\t./worktrees/one/x"), (folder.parent, ".\t./shipped.py")):
        assert world.patch(target, None, cwd=str(cwd)), target
    assert world.patch("notes.md", None, cwd=str(folder)) == ""


def test_hung_git_does_not_hold_the_hook_open(linked):
    world, _ = linked
    config = world.profile / "agentic-engineering.json"
    good = config.read_text()
    config.write_text("{")
    assert "malformed Codex config" in world.patch(world.a / "x", None)
    config.write_text(good)
    tools = world.home / "hung"
    tools.mkdir()
    (tools / "git").write_text("#!/bin/sh\nexec sleep 12\n")
    (tools / "git").chmod(0o755)
    world.limit_hooks(2)
    for child, reason in ((None, "timed out"), (CHILD, ROLE)):
        start = time.monotonic()
        assert reason in world.patch(world.checkout / "x", child, env=dict(PATH=f"{tools}:{world.env['PATH']}"))
        assert time.monotonic() - start < 9


def test_unusable_store_or_library_refuses_only_the_worker(linked):
    world, _ = linked
    store = world.home / ".agentic/workers/reservations.sqlite3"
    good = store.read_bytes()

    def only_worker_refused():
        for cwd in (world.a, world.off):
            assert ROLE in world.patch(world.checkout / "x", cwd=str(cwd))
            assert world.patch(world.checkout / "x", None, cwd=str(cwd)) == ""
            assert world.patch(world.home / "scratch", None, cwd=str(cwd)) == ""

    store.write_bytes(b"damaged" * 100)
    only_worker_refused()
    store.unlink()
    only_worker_refused()
    store.write_bytes(good)
    store.chmod(0o600)
    assert world.patch(world.checkout / "x") == ""
    (world.snapshot / "hooks/lib/worker_reservation.py").unlink()
    only_worker_refused()


def test_locked_store_is_decided_inside_the_hook_limit(linked):
    world, _ = linked
    hook = world.snapshot / ".codex/hooks/activation.py"
    limit = int(re.search(r"^DEADLINE = time\.monotonic\(\) \+ (\d+)", hook.read_text(), re.M)[1])
    groups = json.loads((world.snapshot / ".codex/config/hooks.json").read_text())["hooks"]["PreToolUse"]
    assert limit < next(group["hooks"][0]["timeout"] for group in groups if "apply_patch" in group.get("matcher", ""))
    world.limit_hooks(3)
    with sqlite3.connect(world.home / ".agentic/workers/reservations.sqlite3") as db:
        db.execute("BEGIN EXCLUSIVE")
        for child, refused in ((CHILD, True), (None, False)):
            start = time.monotonic()
            assert bool(world.patch(world.checkout / "x", child)) is refused
            assert time.monotonic() - start < 5  # SQLite's own default wait


def add(names):
    return "\n".join(f"*** Add File: {name}\n+x" for name in names)


def test_slow_paths_cannot_outlast_the_hook(world):
    """Codex applies the patch when it has to kill the hook."""
    links = world.off / "e"
    (links / "d").mkdir(parents=True)
    for i in range(40):
        (links / f"l{i}").symlink_to("d/../" * 180 + f"l{i + 1}")
    slow = add([*(f"e/l0/n{i}" for i in range(1500)), world.checkout / "x"])
    assert world.patch(None, None, body=slow, cwd=str(world.off)) == ""
    reservation = world.reserve()
    assert world.codex_launch(reservation) == "" and world.codex_link(reservation) == ""
    deep = world.checkout / ("d/" * ((990 - len(str(world.checkout))) // 2))
    deep.mkdir(parents=True)
    world.limit_hooks(3)
    for patch in (lambda: world.patch(None, None, body=slow, cwd=str(world.off)),
                  lambda: world.patch(None, "other", "engineer", slow, cwd=str(world.off)),
                  lambda: world.shell_patch(None, cwd=deep, body=add(range(1000)))):
        start = time.monotonic()
        assert "took too long" in patch()
        assert time.monotonic() - start < 8


@pytest.mark.parametrize("python", ("python3", "/usr/bin/python3"))
def test_paths_that_cannot_be_resolved_are_refused_while_a_worktree_is_reserved(world, python):
    """Python 3.12 and older cannot resolve a long chain of links, and realpath hides most errors."""
    tools = world.home / "tools"
    tools.mkdir()
    (tools / "python3").symlink_to(shutil.which(python) or pytest.skip(f"no {python}"))
    chain = world.off / "c"
    chain.mkdir()
    for i in range(1200):
        (chain / f"l{i}").symlink_to(f"l{i + 1}")
    (chain / "l1200").mkdir()
    bodies = (add(["c/l0/../ok", world.checkout / "x"]), add([overlong_link(world.off / "long", world.checkout) / "x"]),
              add(["/.vol/1/2/x"]), add([".\t./x"]))

    def patch(body, child):
        return world.patch(None, child, "engineer", body, cwd=str(world.off), env=dict(PATH=f"{tools}:{world.env['PATH']}"))

    assert [patch(body, None) for body in bodies] == [""] * 4
    world.reserve()
    for body in bodies:
        for child in (None, "other"):
            assert "cannot be checked" in patch(body, child), body[:80]
    assert patch(add(["ok"]), None) == ""


def test_a_reservation_changes_no_ordinary_patch(world):
    world.reserve()
    world.reserve(checkout=world.sibling)
    hidden = hide_reservation(world)
    (world.sibling / "out").symlink_to(world.off / "AGENTS.md")
    (world.off / " led").symlink_to(world.sibling)
    head = "*** Update File: doc.md\n@@\n"
    try:
        for body in (f"{head} # T\n\n ***\n \n-a\n+b", f"{head}  *** Update File: x\n-***\n+---\n*** End of File",
                     f"{head}-a\n+b".replace("\n", "\r\n"), "*** Add File: how.md\n+*** Begin Patch\n+*** Add File: y"):
            assert world.patch(None, None, body=body, cwd=str(world.off)) == "", body
        for body in (f"*** Add File: a\n+x\n  *** Add File: {world.sibling}/x\n+x", f"*** Delete File: {world.sibling}/out",
                     "*** Add File:  led/x\n+x"):
            assert "reserved for another worker" in world.patch(None, None, body=body, cwd=str(world.off)), body
    finally:
        hidden.chmod(0o700)


def test_opted_out_project_keeps_todays_patches(world):
    target = world.off / "one"
    target.touch()
    os.link(target, world.off / "two")
    update = f"*** Update File: {target}\n@@\n-a\n+b"
    for child in (None, CHILD):
        for body in (update, f"*** Add File: {world.off}/sub/../x\n+x", "not a patch header"):
            assert world.patch(None, child, "engineer", body, cwd=str(world.off)) == ""
    assert world.shell_patch(world.b / "code.py", child=None) == ""


def test_prepare_needs_current_hooks_only_for_another_repository(world):
    library = world.snapshot / "hooks/lib/worker_reservation.py"
    library.write_text(library.read_text().replace('GUARDED = {"claude", "codex"}', 'GUARDED = {"claude"}'))
    assert ".codex/install.sh" in world.prepare().stderr
    assert not (world.home / ".agentic/workers").exists()
    assert world.release(world.reserve_own()["dispatch_id"]).returncode == 0
    (world.codex_profile / "hooks.json").unlink()
    shutil.copy(world.snapshot / ".codex/config/hooks.json", world.codex_profile / "hooks.json")
    assert ".codex/install.sh" in world.prepare().stderr


def test_release_from_another_session_needs_force(world):
    reservation = world.reserve_own()
    token = reservation["dispatch_id"]
    assert world.codex_launch(reservation, role="engineer", cwd=str(world.b)) == ""
    for linked in (False, True):
        if linked:
            assert world.codex_link(reservation, role="engineer", cwd=str(world.b)) == ""
        assert "--force" in world.release(token, CODEX_THREAD_ID="other").stderr
    assert world.release(token, "--force", CODEX_THREAD_ID="other").returncode == 0
    assert world.store("SELECT * FROM reservations") == []


def test_b_rooted_chat_launches_the_same_worker(world):
    reservation = world.reserve(cwd=world.b)
    at = dict(cwd=str(world.b))
    assert world.codex_launch(reservation, **at) == "" and world.codex_link(reservation, **at) == ""
    assert world.patch(world.checkout / "x", **at) == "" and world.patch(world.b / "x", **at)
    git(world.checkout, "switch", "-qc", "moved")
    assert "branch changed" in world.patch(world.checkout / "x", **at)
