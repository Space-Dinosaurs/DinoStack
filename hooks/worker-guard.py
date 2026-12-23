#!/usr/bin/env python3
"""
Purpose: Apply the worker reservation rules to one event from a harness whose
         guard is a plugin. Retire it with hooks/lib/worker_reservation.py.

Public API: one JSON object on stdin:
              {harness, phase: "launch"|"link"|"write", session, agent, worker,
               message, targets, cwd}
            one JSON line on stdout: {"allow": true}, or
              {"allow": false, "reason": ..., "conductor_reason": ...}.
            The exit code carries no verdict. Empty stdin gives no output.

Upstream deps: hooks/lib/worker_reservation.py of the same checkout.

Downstream consumers: .opencode/worker-guard-core.mjs.

Failure modes: when a check cannot complete, a launch, a link and a worker's
               write are refused, and any other caller's write is allowed
               unless one of its own paths is what cannot be checked.
               conductor_reason holds the dispatch ID; show it only to the
               conductor.

Performance: one SQLite read per write, plus five Git calls for a worker's own.
             Internal deadline of 15 seconds, and 8 for the paths of any other
             caller's write.
"""

import importlib.util
import json
import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

DEADLINE = time.monotonic() + 15
PREFIX = re.compile(r"Work only in the pre-created worktree [^\n]+\nDinoStack dispatch (\S+) task ")


def load():
    path = Path(__file__).resolve().parent / "lib/worker_reservation.py"
    spec = importlib.util.spec_from_file_location("worker_reservation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.set_deadline(DEADLINE)
    return module


def check_strict(event):
    shared = load()
    caller = shared.guard_caller(event["harness"], event)
    if event["phase"] == "write":
        checkout = shared.worker_checkout(caller)
        names = event["targets"]
        if not names or any(re.search(r"[\x00-\x1f\x7f]", name) for name in names):
            raise ValueError("the call names no file, or its path has control characters")
        shared.check_worker_targets(checkout, names)
        return
    match = PREFIX.match(event["message"])
    if not match:
        raise ValueError("the prompt does not start with the message_prefix from ds-worker prepare")
    shared.check_message(match[1], event["message"])
    if event["phase"] == "launch":
        shared.claim(match[1], caller, match[1])
    else:
        shared.bind(match[1], caller, match[1], event["agent"])


def refuse(reason, hint=""):
    return dict(allow=False, reason=reason + ". Report to the conductor.", conductor_reason=f"{reason}.{hint}")


UNCHECKABLE = refuse("A file path in this call cannot be checked while a worktree is reserved")


@contextmanager
def path_limit():
    """Refuse the call if its paths take too long to check, because the adapter allows it once it kills this process.

    A thread also covers a file call that blocks, where a signal handler would never run."""
    def expire():
        os.write(1, (json.dumps(UNCHECKABLE) + "\n").encode())
        os._exit(0)

    timer = threading.Timer(min(8, DEADLINE + 1 - time.monotonic()), expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def check_other(event):
    shared = load()
    caller = shared.guard_caller(event["harness"], event)
    try:
        shared.worker_checkout(caller)
    except (shared.Unknown, shared.Unreadable):
        pass
    except shared.Refused as exc:
        return refuse(f"This session holds a worker reservation, so its file writes are refused: {exc}")
    with path_limit():
        return check_paths(shared, caller, event)


def check_paths(shared, caller, event):
    try:
        joined = [os.path.join(event["cwd"], name) for name in event["targets"]]
        # Checking a very long path can outlast the deadline.
        if any(len(path.encode()) > 4096 for path in joined):
            raise ValueError("path too long")
        # The harness may collapse ".." before following links, so check both readings.
        paths = list(dict.fromkeys(joined + [os.path.normpath(path) for path in joined]))
        if not shared.reserved_by_other(caller, paths):
            return dict(allow=True)
    except shared.Refused:
        return dict(allow=True)
    except Exception:
        return UNCHECKABLE
    try:
        hint = "\n" + shared.conductor_hint(paths)
    except Exception:
        hint = ""
    return refuse("This checkout is reserved for another worker", hint)


def main(event):
    if event["phase"] == "write" and not event["worker"]:
        try:
            return check_other(event)
        except Exception:
            return dict(allow=True)
    try:
        check_strict(event)
        return dict(allow=True)
    except Exception as exc:
        detail = str(exc) if isinstance(exc, ValueError) else f"the reservation check failed ({type(exc).__name__})"
        return refuse(detail)


if __name__ == "__main__":
    text = sys.stdin.read()
    if text:
        print(json.dumps(main(json.loads(text))), flush=True)
