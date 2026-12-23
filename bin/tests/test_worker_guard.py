"""Exercise ds-worker and hooks/worker-guard.py: an OpenCode chat in repository A, a worker in repository B."""

import importlib.util
import json
import os
import subprocess
import sys
import time

import pytest

from test_worker_reservation import REPO, ROLE, World, overlong_link

GUARD = REPO / "hooks/worker-guard.py"


class OpenCode(World):
    def __init__(self, home):
        super().__init__(home, home / "b")
        self.bin = home / "bin"
        self.bin.mkdir()
        self.tool("ps", "echo 1 opencode")
        self.env.pop("CLAUDE_CODE_SESSION_ID")
        # ds-worker runs directly under this test process, which the fake ps calls opencode.
        self.env.update(PATH=f"{self.bin}:{self.env['PATH']}", DINOSTACK_OPENCODE_SESSION="chat",
                        DINOSTACK_OPENCODE_GUARD=f"1:chat:{os.getpid()}")
        self.env.pop("XDG_CONFIG_HOME", None)

    def tool(self, name, script):
        (self.bin / name).write_text(f"#!/bin/sh\n{script}\n")
        (self.bin / name).chmod(0o755)

    def worker(self, command, *args, **env):
        return super().worker(command, *args, *(["--harness", "opencode"] if command == "prepare" else []), **env)

    def guard(self, phase, env=None, guard=GUARD, **event):
        """Return "" for an allow, otherwise the child's refusal text."""
        payload = dict(harness="opencode", phase=phase, session="chat", agent=None, worker=True, message=None,
                       targets=[], cwd=str(self.a))
        payload.update(event)
        result = subprocess.run([sys.executable, guard], input=json.dumps(payload), env={**self.env, **(env or {})},
                                capture_output=True, text=True, timeout=17)
        assert result.returncode == 0 and result.stdout.count("\n") == 1, result
        self.verdict = json.loads(result.stdout)
        return "" if self.verdict["allow"] else self.verdict["reason"]

    def launch(self, reservation, **event):
        return self.guard("launch", **{"message": reservation["message_prefix"] + "\nBrief", **event})

    def link(self, reservation, agent="w", **event):
        return self.guard("link", **{"message": reservation["message_prefix"] + "\nBrief", "agent": agent, **event})

    def write(self, *targets, agent="w", **event):
        return self.guard("write", agent=agent, targets=list(map(str, targets)), **event)

    def other(self, *targets, agent="e", **event):
        return self.write(*targets, agent=agent, worker=False, session=None, **event)


@pytest.fixture
def world(tmp_path):
    home = tmp_path.resolve() / "home"
    home.mkdir()
    return OpenCode(home)


@pytest.fixture
def linked(world):
    reservation = world.reserve()
    assert world.launch(reservation) == "" and world.link(reservation) == ""
    return world, reservation


@pytest.fixture
def library():
    spec = importlib.util.spec_from_file_location("worker_reservation", REPO / "hooks/lib/worker_reservation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_whole_life(world):
    target = world.checkout / "new/file.py"
    assert "no live reservation" in world.write(target)
    reservation = world.reserve()
    assert reservation["enforced"] is True
    assert "has not been claimed" in world.link(reservation)
    assert world.launch(reservation) == ""
    assert "already claimed" in world.launch(reservation)
    assert "no live reservation" in world.write(target)
    assert world.link(reservation) == ""
    assert "unexpected or repeated binding" in world.link(reservation, agent="second")
    assert world.write(target) == "" and world.write(world.checkout / "AGENTS.md", target) == ""
    assert world.worker("release", reservation["dispatch_id"]).returncode == 0
    assert "no live reservation" in world.write(target)


def test_worker_writes_only_plain_paths_in_its_checkout(linked):
    world, _ = linked
    inside = world.checkout / "x"
    for target in (*world.outside(), f"{inside}\n", f"{world.checkout}/a\x7fb"):
        assert world.write(target), target
        assert world.write(inside, target), target
    assert world.write()
    assert world.guard("write", agent="w", targets=[None])


def test_launch_and_write_need_the_same_session_profile_and_role(world):
    reservation = world.reserve()
    prompt = reservation["message_prefix"]
    for reason, event in (
        ("another harness, session", dict(session="other")),
        ("another harness, session", dict(env=dict(XDG_CONFIG_HOME=str(world.home / "xdg")))),
        ("role does not match", dict(worker=False)),
        ("only the conductor", dict(agent="child")),
        ("message_prefix", dict(message="Write code")),
        ("message_prefix", dict(message=f"Note: {prompt}\nBrief")),
        ("message_prefix", dict(message=prompt.replace("risk Low", "risk Trivial") + "\nBrief")),
        ("unknown worker reservation", dict(message=prompt.replace(reservation["dispatch_id"], "0" * 32) + "\nBrief")),
    ):
        text = world.launch(reservation, **event)
        assert reason in text and reservation["dispatch_id"] not in text, (event, text)
    assert world.launch(reservation) == ""
    assert "another harness, session" in world.link(reservation, session="other")
    assert world.link(reservation) == ""
    for event in (dict(session="other"), dict(session=None), dict(env=dict(XDG_CONFIG_HOME=str(world.home / "xdg")))):
        assert "another harness, session" in world.write(world.checkout / "x", **event)


def test_everyone_else_is_kept_out_of_the_checkout_only(world):
    token = world.reserve()["dispatch_id"]
    link = world.home / "shortcut"
    link.symlink_to(world.checkout / "sub")
    (world.checkout / "sub").mkdir()
    inside = os.path.relpath(world.checkout / "x", world.a)
    for target in (world.checkout / "x", inside, link / "x", f"{link}/../x", f"{world.sibling}/../one/x"):
        text = world.other(world.b / "x", target)
        assert "Report to the conductor" in text and token not in text, target
        assert f"release {token}" in world.verdict["conductor_reason"]
    for target in (world.b / "x", world.sibling / "x", world.a / "x", "x", world.home / "scratch"):
        assert world.other(target) == "", target


def test_one_path_that_cannot_be_checked_does_not_free_the_others(world):
    world.reserve()
    reserved = world.checkout / "x"
    for bad in ("junk\ud800", "junk\udc80", "junk\0", "a/" * 20000, None):
        for targets in ([bad, str(reserved)], [str(reserved), bad]):
            assert world.guard("write", agent="e", worker=False, session=None, targets=targets), (bad, targets)
        assert "cannot be checked" in world.guard("write", agent="e", worker=False, session=None, targets=[bad])
    assert world.other(world.a / "caf\u00e9\ufffd") == ""


def test_symlink_chains_cannot_outlast_the_check(world):
    """The adapter lets an ordinary caller go ahead when it has to kill the check after 18 seconds."""
    world.reserve()
    links = world.a / "e"
    (links / "d").mkdir(parents=True)
    for i in range(40):
        (links / f"l{i}").symlink_to("d/../" * 180 + f"l{i + 1}")
    slow = ["./" * i + "e/l0" for i in range(1500)]
    start = time.monotonic()
    assert "cannot be checked" in world.guard("write", agent="e", worker=False, session=None,
                                              targets=[*slow, str(world.checkout / "x")])
    assert time.monotonic() - start < 14
    assert "cannot be checked" in world.other(overlong_link(world.a / "long", world.checkout) / "x")


def test_empty_input_gives_no_verdict_and_no_traceback(world):
    result = subprocess.run([sys.executable, GUARD], input="", env=world.env, capture_output=True, text=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_a_linked_session_resumed_as_another_agent_type_stays_limited(linked):
    world, _ = linked
    for target in (world.checkout / "x", world.a / "x"):
        assert "holds a worker reservation" in world.other(target, agent="w")


def test_unusable_store_or_library_refuses_only_the_worker(linked, tmp_path):
    world, reservation = linked

    def only_worker_refused(**event):
        assert world.write(world.checkout / "x", **event)
        assert world.launch(reservation, **event) and world.link(reservation, **event)
        assert world.other(world.checkout / "x", **event) == ""

    guard = tmp_path / "hooks/worker-guard.py"
    guard.parent.mkdir()
    guard.write_text(GUARD.read_text())
    only_worker_refused(guard=guard)
    store = world.home / ".agentic/workers/reservations.sqlite3"
    store.write_bytes(b"not a database" * 100)
    only_worker_refused()


def test_slow_git_ends_at_the_deadline_despite_a_leftover_child(linked):
    world, _ = linked
    guard = world.home / "fast/hooks/worker-guard.py"
    guard.parent.mkdir(parents=True)
    (guard.parent / "lib").symlink_to(REPO / "hooks/lib")
    source = GUARD.read_text()
    assert source.count("time.monotonic() + 15") == 1
    guard.write_text(source.replace("time.monotonic() + 15", "time.monotonic() + 2"))
    world.tool("git", "sleep 6 >&2 &\nexec sleep 6")
    start = time.monotonic()
    assert "time limit" in world.write(world.checkout / "x", guard=guard)
    assert time.monotonic() - start < 4.5


def test_prepare_needs_this_chats_marker(world):
    def refused(reason, **env):
        result = world.prepare(**env)
        assert result.returncode == 2 and reason in result.stderr, result

    not_loaded = "worker guard is not loaded in this chat"
    refused(not_loaded, DINOSTACK_OPENCODE_SESSION=None)
    refused(not_loaded, DINOSTACK_OPENCODE_GUARD=None)
    for marker in (f"1:other:{os.getpid()}", "1:chat:1", "1:chat:", f"2:chat:{os.getpid()}"):
        refused(not_loaded, DINOSTACK_OPENCODE_GUARD=marker, OPENCODE_PID="1")
    world.tool("ps", "exit 1")
    refused("cannot find this chat's opencode process")
    assert not (world.home / ".agentic/workers").exists()


def test_prepare_accepts_the_adapters_own_marker(world):
    script = world.home / "adapter.mjs"
    script.write_text(f"""
import {{ spawnSync }} from "node:child_process"
import {{ createGuard }} from "{REPO}/.opencode/worker-guard-core.mjs"
const output = {{ env: {{}} }}
await createGuard({{ client: null, directory: "/" }})["shell.env"]({{ sessionID: "ses_1" }}, output)
const [command, ...args] = process.argv.slice(2)
const result = spawnSync(command, args, {{ env: {{ ...process.env, ...output.env }}, encoding: "utf8" }})
process.stderr.write(result.stderr)
process.stdout.write(result.stdout)
""")
    result = subprocess.run(["node", script, REPO / "bin/ds-worker", "prepare", "--harness", "opencode", "--checkout",
                             world.checkout, "--role", ROLE, "--task", "t1", "--risk", "Low", "--target-repo", world.b,
                             "--target-approval", "operator:msg-1"], env=world.env, capture_output=True, text=True)
    assert result.stdout and json.loads(result.stdout)["enforced"] is True, result
    assert json.loads(world.store("SELECT record FROM reservations")[0][0])["launcher"]["session"] == "ses_1"


@pytest.mark.parametrize("names, marker, reason", [
    ({10: (20, "sh"), 20: (1, "opencode"), 1: (0, "init")}, 20, None),
    ({10: (20, "sh"), 20: (30, "opencode"), 30: (1, "opencode"), 1: (0, "init")}, 30, "is not loaded"),
    *(({10: (20, "sh"), 20: (30, name), 30: (1, "opencode"), 1: (0, "init")}, 30, "is not loaded")
      for name in ("opencode.exe", ".opencode", "OpenCode-dev")),
    ({10: (20, "sh"), 20: (1, "opencode.exe"), 1: (0, "init")}, 20, None),
    ({10: (20, "sh"), 20: (1, "my-opencode"), 1: (0, "init")}, 20, "no process named opencode"),
    ({10: (20, "sh")}, 20, "cannot find"),
], ids=["match", "nearer unguarded opencode", "nearer opencode.exe", "nearer .opencode", "nearer OpenCode-dev",
        "guarded opencode.exe", "no such process", "lookup fails"])
def test_marker_must_come_from_the_nearest_opencode_process(library, monkeypatch, names, marker, reason):
    monkeypatch.setattr(os, "getppid", lambda: 10)
    monkeypatch.setenv("DINOSTACK_OPENCODE_GUARD", f"1:chat:{marker}")

    def lookup(pid):
        if pid not in names:
            raise subprocess.TimeoutExpired("ps", 5)
        return names[pid]

    if reason is None:
        library._check_live_guard("opencode", "chat", lookup)
    else:
        with pytest.raises(library.Refused, match=reason):
            library._check_live_guard("opencode", "chat", lookup)


def test_real_process_lookup(library):
    child = subprocess.Popen(["sleep", "30"])
    try:
        assert library._process(child.pid) == (os.getpid(), "sleep")
    finally:
        child.kill()
        child.wait()
    with pytest.raises(ValueError):
        library._process(child.pid)


def test_harness_is_still_detected_only_for_claude_and_codex(world):
    args = ["prepare", "--checkout", world.checkout, "--role", ROLE, "--task", "t1", "--risk", "Low"]
    assert "pass --harness" in World.worker(world, *args).stderr
    assert "pass --target-repo" in World.worker(world, *args, CODEX_THREAD_ID="codex").stderr


def test_release_belongs_to_the_launching_session(linked):
    world, reservation = linked
    token = reservation["dispatch_id"]
    assert "--force" in world.worker("release", token, DINOSTACK_OPENCODE_SESSION="other").stderr
    assert world.worker("release", token).returncode == 0


def test_composed_worker_text_carries_the_full_engineer_rules():
    text = subprocess.check_output([sys.executable, REPO / "scripts/compose-worker-rules.py"], text=True)
    rules = (REPO / "content/agents/engineer.md").read_text().split("## Role\n", 1)[1]
    assert text.rstrip("\n").endswith(rules.rstrip("\n"))
    assert "<agents>" not in text and "ds-codex-dispatch path references" in text
