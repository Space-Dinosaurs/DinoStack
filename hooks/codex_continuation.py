"""Purpose: Give Codex one chance to resume an unfinished authorized directive.

Public API: submit and stop read native hook JSON. guard_enabled and
guard_observation expose configuration and current-session evidence.
Upstream deps: Python stdlib, Git, memory_discovery's worktree and activation checks.
Downstream consumers: Codex hooks, ds-continuation, ds-doctor.
Failure modes: Correction only on uncertain scope. Invalid state or write failure never blocks.
Performance: Constant-size state reads, atomic replacement and bounded cleanup.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import time
from itertools import islice
from pathlib import Path

from memory_discovery import CONFIG_LIMIT, ERRORS, _active, _file, worktree

TTL = 86400
REASON = (
    "Check the operator's accepted scope. A promise, example or question grants no authority. "
    "Correct unsupported commitments without executing them. If authorized work remains, continue it now, "
    "including independent steps while another is blocked. A milestone is not completion. "
    "Respect pauses, cancellation, opt-out, approvals and genuine blockers. "
    "Do not expand scope, authorize additional spend, perform destructive actions or seek extra "
    "permissions based on this reminder. If done or blocked, report that and stop."
)
CORRECTION = (
    "Do not act on an unsupported promise. A question, example or assistant commitment "
    "is not authorization. Answer the question, correct the commitment or identify the "
    "specific decision needed. This retry authorizes no changes."
)
INSTRUCTION = (
    "Continue the assigned outcome through milestones and side tasks. For multiple steps "
    "track outstanding counts with ds-continuation set --runnable N --blocked M, "
    "update after progress or approval and run ds-continuation done on completion. "
    "Side tasks preserve prior counts. Clear all counts only when the entire goal is complete. "
    "If unavailable, track in context without requesting privileges. Continue independent "
    "authorized steps. Respect cancellation, pauses and required approvals. "
    "This reminder grants no authority for new scope, spending or destructive actions."
)


def _disabled_reason(root):
    try:
        config = json.loads(_file(root, ".agentic/config.json"))
        if (os.getenv("AE_ABDICATION_GUARD_DISABLE") == "1" or not isinstance(config, dict)
                or config.get("abdication_guard_enabled") is not True):
            return "guard-disabled"
        return None if _active(root, "codex") else "inactive-project"
    except FileNotFoundError:
        return "guard-disabled"
    except ERRORS:
        return "config-unavailable"


def guard_enabled(root: Path) -> bool:
    return _disabled_reason(root) is None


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
        # Unrelated profiles briefly share the same per-user handoff directory lock.
        deadline = time.monotonic() + 0.1
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.005, remaining))
        yield
    finally:
        os.close(fd)


def _save(path, state):
    import tempfile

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


def _valid_count(value):
    return type(value) is int and 0 <= value <= 1000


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
                or not all(_valid_count(counts[k]) for k in ("runnable", "blocked"))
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
        or not all(_valid_count(state.get(k)) for k in ("runnable", "blocked"))
        or ("inherited" in state and (
            not isinstance(state["inherited"], list)
            or len(state["inherited"]) != 2
            or not all(map(_valid_count, state["inherited"]))
        ))
        or any(type(state.get(k, False)) is not bool for k in ("side", "held", "correction"))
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
    r"\b(?:pause|cancel|hold(?: off| on)?|wait (?:for|until) (?:me|my|you|approval|permission|confirmation|authorization)|"
    r"stop(?=[.!?,;]|$)|stop (?:now|here|after|once|working)|"
    r"do not (?:continue|proceed)|don't (?:continue|proceed)|status (?:only|update)|"
    r"just (?:report|tell|explain)|only (?:report|tell|explain)|no (?:changes|further work)|"
    r"stop there|do not act|opt out|don't (?:act|make changes)|do not make changes)\b|^(?:stop|wait|status)[.!? ]*$"
)
OPENER = re.compile(r"^(?:(?:yes|yeah|ok(?:ay)?|great|thanks?|thank you|sounds good|(?:very )?cool)[,.! ]+)+")
RESUME = re.compile(
    r"^(?:please )?(?:approved?|go ahead|continue|resume|proceed|keep going|carry on|"
    r"go with your (?:recs|recommendations?))\b"
)
REPLACE = re.compile(r"\b(?:instead|replace (?:the |that )?(?:goal|task|request)|new (?:task|goal)|start over)\b")
SIDE = re.compile(
    r"\b(?:side task|detour|also|btw|by the way|before (?:continuing|you continue)|"
    r"in the meantime|while you(?:'re| are) at it)\b"
)
REQUEST = re.compile(
    r"^(?:please |can you |could you |would you )*(?:implement|add|create|build|write|fix|"
    r"run|test|check|review|verify|update|upgrade|commit|push|ship|open|complete|finish|"
    r"deploy|publish|make|change|edit|investigate|debug|resolve|install|refactor|export|remove|do(?! you\b))\b"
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
    r"(?:work|tests?|verification|steps?|tasks?|implementation) (?:is |are |still )?(?:pending|remain(?:s|ing)?|left|unfinished)|"
    r"still (?:need|have) to|not yet (?:done|finished|complete|tested|verified)|"
    r"(?:shall i|want me to|should i) (?:continue|proceed|finish)|"
    r"(?:i'm |still )?working on (?:it|this)|still working|in progress|next up)\b|^next:"
)
PROMISE = re.compile(
    r"(?:^|[.!?,;:\n]\s*|\bso )i(?:'ll| will|'m going to) "
    r"(?:continue|resume|finish|run|push|open|verify|test|check|implement|start|"
    r"remove|add|update|fix|change|build|create|write|edit|export|deploy|commit|"
    r"complete|make|review|work|proceed|do|restore|replace|keep|investigate|apply)\b"
)
DEFERRED = re.compile(
    r"\b(?:if you|unless you|once you|when you|after you|pending approval|"
    r"when approved|if approved|later|tomorrow|next week|optional|next session)\b"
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
    text = OPENER.sub("", prompt.strip().casefold().replace("’", "'"))
    boundaries = re.sub(r"\b(?:do not|don't|never) (?:stop|pause|cancel)\b", "", text)
    resume = bool(RESUME.search(text))
    cancelled = CANCEL.search(boundaries)
    held = bool(PAUSE.search(boundaries) or COST.search(text))
    prior = bool(previous and not cancelled)
    side = bool(prior and (SIDE.search(text) or re.search(r"^(?:please )?export\b", text)))
    request = REQUEST.search(text) or any(
        REQUEST.search(part) for part in re.split(r"[.!?]\s+|,\s+", text)[1:] if part.startswith("please ")
    )
    if not request and side:
        request = REQUEST.search(SIDE.sub("", text).lstrip(" ,.:-"))
    if re.search(r"\b(?:for example|as an example|hypothetically|what if|why did|should we)\b", text):
        request = False
    elif (request and REPLACE.search(text)) or (not text.endswith("?") and REPLACE.match(text.removeprefix("please "))):
        prior = side = False
    if prior and previous.get("held") and not resume and (side or not request):
        held = True
    active = bool(not (held or cancelled) and (resume or request))
    carry = prior and (resume or side or not active)
    state = dict(
        turn=turn,
        started=int(time.time()),
        observation="submitted",
        active=active,
        held=held,
        correction=not (active or held or cancelled),
        side=bool(active and side and (previous["runnable"] or previous["blocked"])),
        multi=bool(active and (resume or MULTI.search(text))),
        commit_final="commit" in text and not MULTI.search(text.rsplit("commit", 1)[-1]),
        tracked=False,
        runnable=0,
        blocked=0,
    )
    if carry and previous["tracked"] and not (previous["runnable"] or previous["blocked"]):
        # Zero counts close the previous goal. A resume alone supplies no new milestone evidence.
        state["multi"] = bool(active and MULTI.search(text))
    elif carry:
        for key in ("tracked", "runnable", "blocked", "commit_final", "multi"):
            state[key] = previous[key]
    return state


def _retry(state, message):
    if not isinstance(message, str) or not message.strip() or len(message) > 8192:
        return None
    text = message.strip().casefold().replace("’", "'")
    if CONDITIONAL_APPROVAL.search(text) or COST.search(text):
        return None
    text = re.sub(r"\bi(?:'d| had) paused (?:after|when|following)\b", "", text)
    if re.search(r"\b(?:paused|cancelled|canceled|aborted)\b", text):
        return None
    promise = PROMISE.search(text) and not DEFERRED.search(text)
    if state.get("correction"):
        if promise and not BLOCKER.search(text):
            if state["tracked"] and state["runnable"] and re.search(r"\b(?:continue|resume)\b", text):
                return REASON
            return CORRECTION
        return None
    if not state["active"]:
        return None
    text, negatives = NEGATIVE_PROGRESS.subn("", text.replace("`", ""))
    if COMPLETE.search(text) or (negatives and not PENDING.search(text)):
        if not state.get("side"):
            state.update(tracked=True, runnable=0, blocked=0, multi=False)
            return None
    if re.search(r"\b(?:please (?:approve|confirm)|need your (?:approval|permission)|awaiting approval)\b", text):
        return None
    if state.get("side") and promise and state["blocked"] and not BLOCKER.search(text):
        return REASON
    if state["tracked"]:
        # A blocked branch does not erase a separately recorded runnable step.
        return REASON if state["runnable"] and (state["blocked"] or not BLOCKER.search(text)) else None
    if BLOCKER.search(text):
        return None
    if promise:
        return REASON
    if not state["multi"] or (state["commit_final"] and "commit" in text and not PENDING.search(text)):
        return None
    return REASON if PENDING.search(text) or MILESTONE.fullmatch(text) else None


def hook(action, event):
    if not isinstance(event, dict) or any(
        event.get(k) is not None for k in ("agent_id", "parent_session_id", "subagent_id")
    ):
        return {}
    if event.get("hook_event_name") != {"submit": "UserPromptSubmit", "stop": "Stop"}.get(action):
        return {}
    if action not in ("submit", "stop") or not event.get("session_id"):
        return {}
    prompt = event.get("prompt")
    if action == "submit" and isinstance(prompt, str) and "refresh" in prompt.casefold():
        if Path(__file__).with_name("session_refresh.py").is_file():
            from session_refresh import refresh

            # Leave the interrupted turn and any pending count handoff intact.
            response = refresh("codex", event)
            if response is not None:
                return response
    try:
        result = _continuation(action, event)
    except (*ERRORS, ImportError, IndexError):
        result = {}
    if action == "submit":
        try:
            from lib.refresh_probe import probe

            update = probe("codex", event)
            if update:
                output = result.setdefault("hookSpecificOutput", {"hookEventName": "UserPromptSubmit"})
                output["additionalContext"] = (output.get("additionalContext", "") + "\n" + update).strip()
        except Exception:
            pass
    return result


def _continuation(action, event):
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
        if not state or state["turn"] != turn:
            return {}
        if state["observation"] != "submitted":
            if (state["observation"] == "block_requested" and event.get("stop_hook_active") is True
                    and state["active"] and not state.get("side")):
                final = event.get("last_assistant_message")
                if isinstance(final, str) and COMPLETE.fullmatch(final.strip().casefold().rstrip(".!")):
                    state.update(tracked=True, runnable=0, blocked=0, multi=False)
                    _save(path, state)
                    _discard(path, state)
            return {}
        if state["active"]:
            if state.get("side"):
                # The first Stop persists temporary progress before a retry can call done.
                state["inherited"] = [state["runnable"], state["blocked"]]
            _counts(path, state)
        reason = _retry(state, event.get("last_assistant_message")) if event.get("stop_hook_active") is False else None
        state["observation"] = "block_requested" if reason else "stopped"
        _save(path, state)
        _discard(path, state)
        return {"decision": "block", "reason": reason} if reason else {}


def cli():
    import argparse

    parser = argparse.ArgumentParser(description="Track Codex steps or save task context for compaction.")
    commands = parser.add_subparsers(dest="action", required=True)
    update = commands.add_parser("set")
    for name in ("runnable", "blocked"):
        update.add_argument("--" + name, type=int, required=True, choices=range(1001), metavar="N")
    commands.add_parser("status")
    commands.add_parser("done")
    for action in ("checkpoint", "clear-checkpoint"):
        commands.add_parser(action).add_argument("adapter", choices=("codex", "claude"))
    args = parser.parse_args()
    if args.action in ("checkpoint", "clear-checkpoint"):
        try:
            from lib.task_checkpoint import update_checkpoint

            result = update_checkpoint(args.adapter, clear=args.action == "clear-checkpoint")
        except (*ERRORS, ImportError):
            result = "unavailable"
        print(json.dumps({"status": result}))
        return int(result == "unavailable")
    reason = "worktree-unavailable"
    try:
        root = worktree(os.getcwd())
        reason = _disabled_reason(root)
        if reason:
            raise ValueError
        if not (os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")):
            reason = "no-session"
            raise ValueError
        reason = "profile-unavailable"
        path = _path(root)
        reason = "state-unavailable" if path.parent.exists() else "no-turn"
        with _lock(path):
            state = _read(path)
            if not state:
                reason = "expired" if path.exists() else "no-turn"
                raise ValueError
            reason = "handoff-unavailable"
            if args.action != "status":
                if not state["active"]:
                    reason = "inactive-turn"
                    raise ValueError
                if args.action != "done" or not state.get("side"):
                    state.update(tracked=True, runnable=getattr(args, "runnable", 0), blocked=getattr(args, "blocked", 0))
                else:
                    inherited = state.get("inherited", (state["runnable"], state["blocked"]))
                    _counts(path, state)
                    if state["runnable"] or state["blocked"]:
                        state["runnable"], state["blocked"] = inherited
                _counts(path, state, write=True)
            elif state["active"]:
                _counts(path, state)
            print(json.dumps({key: state[key] for key in ("active", "tracked", "runnable", "blocked", "observation")}))
            return 0
    except (*ERRORS, ImportError):
        print(json.dumps({"status": "unavailable", "reason": reason}))
        return 1


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(CONFIG_LIMIT + 1)
        result = hook(sys.argv[1], json.loads(raw)) if len(raw) <= CONFIG_LIMIT else {}
    except (*ERRORS, ImportError, IndexError):
        result = {}
    print(json.dumps(result))
