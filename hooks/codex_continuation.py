"""Purpose: Give Codex one chance to resume an unfinished authorized directive.

Public API: submit and stop read native hook JSON. guard_enabled and
guard_observation expose configuration and current-session evidence.
Upstream deps: Python stdlib, Git, memory_discovery's worktree and activation checks.
Downstream consumers: Codex hooks, ds-continuation, ds-doctor.
Failure modes: No block on uncertain scope, invalid state or write failure.
Performance: Constant-size state reads, atomic replacement and bounded cleanup.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from itertools import islice
from pathlib import Path

from memory_discovery import CONFIG_LIMIT, ERRORS, _active, _file, worktree

TTL = 86400
REASON = (
    "Check the original directive. If authorized work remains, continue it now, "
    "including independent steps while another is blocked. A milestone is not completion. "
    "Respect pauses, cancellation, opt-out, approvals and genuine blockers. "
    "Do not expand scope, authorize additional spend, perform destructive actions or seek extra "
    "permissions based on this reminder. If done or blocked, report that and stop."
)
INSTRUCTION = (
    "Continue the assigned outcome through milestones and side tasks. For multiple steps "
    "track outstanding counts with ds-continuation set --runnable N --blocked M, "
    "update after progress or approval and run ds-continuation done on completion. "
    "If unavailable, track in context without requesting privileges. Continue independent "
    "authorized steps. Respect cancellation, pauses and required approvals. "
    "This reminder grants no authority for new scope, spending or destructive actions."
)


def guard_enabled(root: Path) -> bool:
    try:
        config = json.loads(_file(root, ".agentic/config.json"))
        return (
            os.getenv("AE_ABDICATION_GUARD_DISABLE") != "1"
            and isinstance(config, dict)
            and config.get("abdication_guard_enabled") is True
            and _active(root, "codex")
        )
    except ERRORS:
        return False


def _digest(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError
    return hashlib.sha256(value.encode()).hexdigest()


def _path(root, session=None):
    profile = Path(os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CODEX_HOME") or Path.home() / ".codex")
    if not profile.is_absolute() or profile.is_symlink():
        raise ValueError
    info = profile.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
        raise ValueError
    if session is None:
        session = os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")
    key = hashlib.sha256(os.fsencode(root) + b"\0" + _digest(session).encode()).hexdigest()
    return profile / "dinostack-continuation" / (key + ".json")


@contextlib.contextmanager
def _lock(path, create=False):
    import fcntl

    if create:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError
        # Serialize across atomic replacements, including concurrent Stop deliveries.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _save(path, state):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        try:
            json.dump(state, out)
            out.flush()
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def _handoff(path, state):
    # Only the hook may persist turn identity and the retry latch in the
    # profile. Sandbox commands can exchange counts via the private tmp slot.
    key = hashlib.sha256(
        os.fsencode(path.resolve()) + b"\0" + state["turn"].encode() + str(state["started"]).encode()
    ).hexdigest()
    return Path("/tmp") / f"dinostack-continuation-{os.getuid()}" / (key + ".json")


def _private_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError
    return info


def _counts(path, state, write=False):
    slot = _handoff(path, state)
    try:
        with _lock(slot, create=write):
            try:
                _private_file(slot)
            except FileNotFoundError:
                if not write:
                    return
            if write:
                _save(slot, {"key": slot.stem, "runnable": state["runnable"], "blocked": state["blocked"]})
                return
            counts = json.loads(_file(slot.parent, slot.name, 256))
            if (
                not isinstance(counts, dict)
                or set(counts) != {"key", "runnable", "blocked"}
                or counts["key"] != slot.stem
                or any(type(counts[k]) is not int or not 0 <= counts[k] <= 1000 for k in ("runnable", "blocked"))
            ):
                raise ValueError
            state.update(tracked=True, runnable=counts["runnable"], blocked=counts["blocked"])
    except FileNotFoundError:
        if write:
            raise


def _discard(path, state):
    slot = _handoff(path, state)
    with contextlib.suppress(OSError, ValueError), _lock(slot):
        with contextlib.suppress(FileNotFoundError):
            _private_file(slot)
            slot.unlink()
        # A previous hook may have exited between committing and removing counts.
        with os.scandir(slot.parent) as entries:
            for entry in islice(entries, 32):
                if re.fullmatch(r"[a-f0-9]{64}\.json", entry.name):
                    old = Path(entry.path)
                    if time.time() - _private_file(old).st_mtime >= TTL:
                        old.unlink()


def _read(path):
    try:
        state = json.loads(_file(path.parent, path.name, 2048))
    except FileNotFoundError:
        return None
    if (
        not isinstance(state, dict)
        or not isinstance(state.get("turn"), str)
        or not re.fullmatch("[a-f0-9]{64}", state["turn"])
        or type(state.get("started")) is not int
        or any(type(state.get(k)) is not bool for k in ("active", "multi", "tracked", "commit_final"))
        or any(type(state.get(k)) is not int or not 0 <= state[k] <= 1000 for k in ("runnable", "blocked"))
        or state.get("observation") not in ("submitted", "stopped", "block_requested")
    ):
        raise ValueError
    return state if 0 <= time.time() - state["started"] < TTL else None


def guard_observation(root: Path) -> str:
    try:
        path = _path(root)
        with _lock(path):
            state = _read(path)
            return state["observation"] if state else "unobserved"
    except (*ERRORS, ImportError):
        return "unobserved"


CANCEL = re.compile(r"\b(?:cancel|abort|abandon|never mind|forget (?:it|that)|stop altogether)\b")
COST = re.compile(
    r"\b(?:budget|quota|costs?|credits?|billing|payment|spend(?:ing)?|rate limit|usage limit|paid)\b|\$\d"
)
PAUSE = re.compile(
    r"\b(?:pause|cancel|hold off|wait (?:for|until) (?:me|my|you|approval|permission|confirmation|authorization)|"
    r"stop(?=[.!?,;]|$)|stop (?:now|here|after|once|working)|"
    r"do not (?:continue|proceed)|don't (?:continue|proceed)|status (?:only|update)|"
    r"just (?:report|tell|explain)|no (?:changes|further work)|stop there|do not act|opt out)\b|^(?:stop|wait|status)[.!? ]*$"
)
RESUME = re.compile(r"^(?:yes[,.]? |please )?(?:approved?|go ahead|continue|resume|proceed|keep going|carry on)\b")
SIDE = re.compile(
    r"\b(?:side task|detour|before (?:continuing|you continue)|in the meantime|while you(?:'re| are) at it)\b"
)
REQUEST = re.compile(
    r"^(?:please |can you |could you |would you )*(?:implement|add|create|build|write|fix|"
    r"run|test|check|review|verify|update|upgrade|commit|push|ship|open|complete|finish|"
    r"deploy|publish|make|change|edit|investigate|debug|resolve|install|refactor|do)\b"
)
MULTI = re.compile(r"\b(?:then|and|after that|followed by|next|finally)\b|[;\n]|\b2[.)] ")
BLOCKER = re.compile(
    r"\b(?:blocked|blocker|unable to|can't|cannot|could not|paused|cancelled|canceled|"
    r"waiting (?:for|on)|permission denied|credentials?|approval required|awaiting approval|please (?:approve|confirm)|"
    r"need (?:your |an? )?(?:approval|permission|input|access|decision|confirmation)|"
    r"requires? (?:your |an? )?(?:approval|permission|payment|access|confirmation))\b"
)
CONDITIONAL_APPROVAL = re.compile(
    r"\b(?:when|once|after|if|until) (?:you (?:approve|confirm|authorize|give permission)|"
    r"(?:i (?:get|have|receive) )?(?:your )?(?:approval|permission|confirmation|authorization))\b"
)
NEGATIVE_PROGRESS = re.compile(
    r"\bno (?:more |further )?(?:work|tests?|verification|steps?|tasks?|implementation) "
    r"(?:(?:is|are) )?(?:still )?(?:pending|remain(?:s|ing)?|left|unfinished)\b"
)
COMPLETE = re.compile(
    r"\b(?:all (?:requested )?(?:work|steps|tasks) (?:are |is )?(?:done|complete|completed)|"
    r"nothing (?:else )?(?:left|remains)|no (?:remaining|outstanding) (?:work|steps|tasks))\b|^(?:done|completed?)[.! ]*$"
)
PENDING = re.compile(
    r"\b(?:i (?:can|could) (?:continue|proceed|finish|do the rest)|"
    r"i'll (?:continue|resume|finish|run|push|open|verify|test|check|implement|start)|"
    r"(?:work|tests?|verification|steps?|tasks?|implementation) (?:is |are |still )?(?:pending|remain(?:s|ing)?|left|unfinished)|"
    r"still (?:need|have) to|not yet (?:done|finished|complete|tested|verified)|"
    r"(?:shall i|want me to|should i) (?:continue|proceed|finish)|"
    r"(?:i'm |still )?working on (?:it|this)|still working|in progress|next up)\b|^next:"
)
MILESTONE = re.compile(
    r"(?:status: )?(?:i (?:have )?)?(?:committed(?: locally)?|(?:local )?commit (?:created|complete|done)|"
    r"(?:tool(?:ing)?|dependency|package) (?:updated|upgraded)|(?:updated|upgraded) (?:the )?tool(?:ing)?|"
    r"side task (?:complete|done|finished)|first step (?:complete|done))"
    r"(?: [a-f0-9]{7,40})?[.! ]*"
)


def _submit(previous, turn, prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError
    text = prompt.strip().casefold().replace("’", "'")
    resume = RESUME.search(text) or SIDE.search(text)
    boundaries = re.sub(r"\b(?:do not|don't|never) (?:stop|pause|cancel)\b", "", text)
    active = bool(
        (resume or REQUEST.search(text))
        and not (PAUSE.search(boundaries) or CANCEL.search(boundaries) or COST.search(text))
    )
    carry = bool(previous and not CANCEL.search(boundaries) and (resume or not active))
    state = dict(
        turn=turn,
        started=int(time.time()),
        observation="submitted",
        active=active,
        multi=bool(MULTI.search(text)),
        commit_final="commit" in text and not MULTI.search(text.rsplit("commit", 1)[-1]),
        tracked=False,
        runnable=0,
        blocked=0,
    )
    if previous and carry:
        for key in ("tracked", "runnable", "blocked", "multi", "commit_final"):
            state[key] = previous[key]
    return state


def _unfinished(state, message):
    if not isinstance(message, str) or not message.strip() or len(message) > 8192:
        return False
    text = message.strip().casefold().replace("’", "'").replace("`", "")
    if CONDITIONAL_APPROVAL.search(text):
        return False
    text, negatives = NEGATIVE_PROGRESS.subn("", text)
    if negatives and not PENDING.search(text):
        return False
    if COMPLETE.search(text) or COST.search(text) or re.search(r"\b(?:paused|cancelled|canceled|aborted)\b", text):
        return False
    if state["tracked"]:
        # A blocked branch does not erase a separately recorded runnable step.
        return state["runnable"] > 0 and (state["blocked"] > 0 or not BLOCKER.search(text))
    if BLOCKER.search(text) or not state["multi"]:
        return False
    if state["commit_final"] and "commit" in text and not PENDING.search(text):
        return False
    return bool(PENDING.search(text) or MILESTONE.fullmatch(text))


def hook(action, event):
    if not isinstance(event, dict) or any(
        event.get(k) is not None for k in ("agent_id", "parent_session_id", "subagent_id")
    ):
        return {}
    if event.get("hook_event_name") != {"submit": "UserPromptSubmit", "stop": "Stop"}.get(action):
        return {}
    if action not in ("submit", "stop") or not event.get("session_id"):
        return {}
    turn = _digest(event.get("turn_id"))
    root = worktree(event.get("cwd"))
    if not guard_enabled(root):
        return {}
    path = _path(root, event["session_id"])
    with _lock(path, create=action == "submit"):
        try:
            state = _read(path)
        except (ValueError, RecursionError):
            info = path.lstat()
            if action != "submit" or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise
            state = None
        if action == "submit":
            if state and state["turn"] == turn:
                return {}
            previous = state
            if previous and previous["active"]:
                try:
                    _counts(path, previous)
                except ERRORS:
                    previous = None
            state = _submit(previous, turn, event.get("prompt"))
            _save(path, state)
            if previous:
                _discard(path, previous)
            if state["active"]:
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": INSTRUCTION}}
            return {}
        if not state or state["turn"] != turn or state["observation"] != "submitted":
            return {}
        if state["active"]:
            _counts(path, state)
        block = (
            event.get("stop_hook_active") is False
            and state["active"]
            and _unfinished(state, event.get("last_assistant_message"))
        )
        state["observation"] = "block_requested" if block else "stopped"
        _save(path, state)
        _discard(path, state)
        return {"decision": "block", "reason": REASON} if block else {}


def cli():
    parser = argparse.ArgumentParser(description="Track counts of unfinished authorized Codex steps.")
    commands = parser.add_subparsers(dest="action", required=True)
    update = commands.add_parser("set")
    for name in ("runnable", "blocked"):
        update.add_argument("--" + name, type=int, required=True, choices=range(1001), metavar="N")
    commands.add_parser("status")
    commands.add_parser("done")
    args = parser.parse_args()
    try:
        root = worktree(os.getcwd())
        if not guard_enabled(root):
            raise ValueError
        path = _path(root)
        with _lock(path):
            state = _read(path)
            if not state:
                raise ValueError
            if args.action != "status":
                if not state["active"]:
                    raise ValueError
                state.update(tracked=True, runnable=getattr(args, "runnable", 0), blocked=getattr(args, "blocked", 0))
                _counts(path, state, write=True)
            elif state["active"]:
                _counts(path, state)
            print(json.dumps({key: state[key] for key in ("active", "tracked", "runnable", "blocked", "observation")}))
            return 0
    except (*ERRORS, ImportError):
        print('{"status":"unavailable"}')
        return 1


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(CONFIG_LIMIT + 1)
        result = hook(sys.argv[1], json.loads(raw)) if len(raw) <= CONFIG_LIMIT else {}
    except (*ERRORS, ImportError, IndexError):
        result = {}
    print(json.dumps(result))
