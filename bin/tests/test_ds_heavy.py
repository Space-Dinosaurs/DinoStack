"""Behavioral tests for bin/ds-heavy: one command at a time, who frees the
slot and when, nested calls, and pass-through of status and arguments.

Isolation: HOME is pytest's tmp_path, so the real ~/.agentic/heavy.lock is
never touched. Commands are short sleeps, and teardown ends only the
ds-heavy processes a test started.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

_HEAVY = Path(__file__).resolve().parent.parent / "ds-heavy"
_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def _default_signals():
    # ds-heavy keeps an inherited "ignore", which a backgrounded test run would pass on.
    for sig in _SIGNALS:
        signal.signal(sig, signal.SIG_DFL)


def _until(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Runner:
    def __init__(self, home: Path):
        self.home = home
        self.lock = home / ".agentic" / "heavy.lock"
        self.procs = []

    def start(self, *command, name="a", **env):
        full_env = {k: v for k, v in os.environ.items() if k != "DS_HEAVY_SLOT"}
        full_env.update(HOME=str(self.home), **env)
        with open(self.home / f"{name}.err", "wb") as err:
            proc = subprocess.Popen(
                [sys.executable, str(_HEAVY), *command],
                cwd=self.home, env=full_env, stdout=subprocess.PIPE, stderr=err, text=True,
                preexec_fn=_default_signals,
            )
        self.procs.append(proc)
        return proc

    def err(self, name="a") -> str:
        return (self.home / f"{name}.err").read_text()

    def pid_from(self, filename: str) -> int:
        path = self.home / filename
        return int(_until(lambda: path.exists() and path.read_text().strip()))


@pytest.fixture
def heavy(tmp_path):
    runner = Runner(tmp_path)
    yield runner
    for proc in runner.procs:
        if proc.poll() is None:
            proc.terminate()
        proc.communicate(timeout=20)


def test_second_caller_names_the_holder_and_starts_after_it_ends(heavy):
    first = heavy.start("bash", "-c", "echo up > up; sleep 2; echo first >> order")
    _until((heavy.home / "up").exists)
    # A slot value naming some other live process is not a nested call.
    second = heavy.start("bash", "-c", "echo second >> order", name="b", DS_HEAVY_SLOT=str(os.getpid()))
    assert second.wait(timeout=20) == 0
    assert first.wait(timeout=20) == 0
    assert (heavy.home / "order").read_text().split() == ["first", "second"]
    waiting, got = heavy.err("b").splitlines()
    assert waiting.startswith("ds-heavy: waiting for the heavy-run slot: held since ")
    assert waiting.endswith(f" by pid {first.pid} in {os.path.realpath(heavy.home)}")
    assert got.startswith("ds-heavy: got the slot after ")


def test_waiter_proceeds_after_holder_is_sigkilled(heavy):
    holder = heavy.start("bash", "-c", "echo $$ > cmd.pid; exec sleep 8")
    command_pid = heavy.pid_from("cmd.pid")
    waiter = heavy.start("true", name="b")
    _until(lambda: "waiting" in heavy.err("b"))
    holder.kill()
    assert waiter.wait(timeout=5) == 0
    assert _alive(command_pid), "the slot must free while the command still runs"


@pytest.mark.parametrize("sig", _SIGNALS)
def test_signal_ends_the_whole_group_before_the_slot_frees(heavy, sig):
    # One child dies only if the group is signalled; the other ignores the signal and
    # outlives the leader, so only the group wait can hold the slot for it.
    script = """
import os, signal, time
if os.fork() == 0:
    time.sleep(30)
elif os.fork() == 0:
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, signal.SIG_IGN)
    open("child.pid", "w").write(str(os.getpid()))
    time.sleep(3)
else:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    time.sleep(30)
"""
    holder = heavy.start(sys.executable, "-c", script)
    child_pid = heavy.pid_from("child.pid")
    waiter = heavy.start("bash", "-c", f"kill -0 {child_pid} 2>/dev/null && echo overlap || echo gone", name="b")
    _until(lambda: "waiting" in heavy.err("b"))
    holder.send_signal(sig)
    assert waiter.communicate(timeout=20)[0].strip() == "gone"
    assert holder.wait(timeout=20) == 128 + sig


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="zombie states are read from /proc")
def test_a_group_of_only_zombies_frees_the_slot(heavy):
    # The keeper leaves the group and never reaps its child, as a container's PID 1 may not.
    script = """
import os, time
if os.fork() == 0:
    if os.fork() == 0:
        os._exit(0)
    os.setsid()
    os.closerange(0, 3)
    open("keeper.pid", "w").write(str(os.getpid()))
time.sleep(30)
"""
    holder = heavy.start(sys.executable, "-c", script)
    keeper_pid = heavy.pid_from("keeper.pid")
    try:
        holder.terminate()
        assert holder.wait(timeout=10) == 128 + signal.SIGTERM
        assert _alive(keeper_pid)
    finally:
        os.kill(keeper_pid, signal.SIGKILL)


def test_normal_exit_with_a_leftover_child_frees_the_slot(heavy):
    first = heavy.start("bash", "-c", "sleep 8 >/dev/null 2>&1 & echo $! > child.pid")
    assert first.wait(timeout=5) == 0
    assert heavy.start("true", name="b").wait(timeout=5) == 0
    assert "waiting" not in heavy.err("b")
    assert _alive(heavy.pid_from("child.pid"))


def test_nested_call_completes(heavy):
    outer = heavy.start(sys.executable, str(_HEAVY), "echo", "inner")
    assert outer.communicate(timeout=20)[0].strip() == "inner"
    assert outer.returncode == 0
    assert heavy.err() == ""


def test_stale_record_naming_a_dead_pid_does_not_count_as_nested(heavy):
    holder = heavy.start("bash", "-c", "echo up > up; sleep 2; echo first >> order")
    _until((heavy.home / "up").exists)
    dead = subprocess.Popen(["true"])
    dead.wait()
    heavy.lock.write_text(json.dumps({"pid": dead.pid, "since": 0, "cwd": "/"}) + "\n")
    caller = heavy.start("bash", "-c", "echo second >> order", name="b", DS_HEAVY_SLOT=str(dead.pid))
    assert caller.wait(timeout=20) == 0
    assert holder.wait(timeout=20) == 0
    assert (heavy.home / "order").read_text().split() == ["first", "second"]


def test_status_and_spaced_arguments_pass_through(heavy):
    proc = heavy.start("bash", "-c", 'printf "%s|" "$@"; exit 7', "_", "a b", "", "c")
    assert proc.communicate(timeout=20)[0] == "a b||c|"
    assert proc.returncode == 7


def test_unusable_lock_path_warns_and_still_runs(heavy):
    heavy.lock.mkdir(parents=True)
    proc = heavy.start("echo", "ran")
    assert proc.communicate(timeout=20)[0].strip() == "ran"
    assert proc.returncode == 0
    assert heavy.err().startswith("ds-heavy: no slot (")
    assert heavy.err().rstrip().endswith("; running without it")
