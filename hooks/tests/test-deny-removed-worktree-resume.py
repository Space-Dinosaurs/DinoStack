# Run with: python3 hooks/tests/test-deny-removed-worktree-resume.py
"""
Tests for hooks/deny-removed-worktree-resume.py. Each case builds a session
folder with agent metadata shaped like the files Claude Code 2.1.354 wrote,
pipes a SendMessage payload into the hook as a subprocess, and reads the
decision and the fire log. main() runs every test_* function and exits 1 if
any raises AssertionError.
"""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import tempfile

HOOK_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "deny-removed-worktree-resume.py",
)
AGENT = "ab1ac7233f8585273"
HEAD = "4a3333c6cc0d33895886070c42f5009027f3680c"
MARKER = "zebra-message-text"


class Sandbox:
    def __init__(self):
        self._dir = tempfile.TemporaryDirectory(prefix="test-resume-guard-")
        self.tmp = self._dir.name
        self.repo = self.make_repo("repo")
        self.transcript = os.path.join(self.tmp, "projects", "s1.jsonl")
        self.agents = os.path.join(self.tmp, "projects", "s1", "subagents")
        os.makedirs(self.agents)

    def make_repo(self, name):
        repo = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(repo, ".git"))
        os.makedirs(os.path.join(repo, ".agentic"))
        return repo

    def folder(self, agent=AGENT, exists=True):
        path = os.path.join(self.repo, ".claude", "worktrees", f"agent-{agent}")
        if exists:
            os.makedirs(path)
        return path

    def meta(self, agent=AGENT, **fields):
        path = os.path.join(self.agents, f"agent-{agent}.meta.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"agentType": "engineer", **fields}, f)

    def stop(self, age_s=0, agent=AGENT, **worktree):
        now = datetime.datetime.now(datetime.timezone.utc)
        ts = (now - datetime.timedelta(seconds=age_s)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        data = {"source": "hook", "agent_id": agent}
        if worktree:
            data["worktree"] = worktree
        with open(os.path.join(self.repo, ".agentic", "events.jsonl"), "a",
                  encoding="utf-8") as f:
            f.write(json.dumps({"ts": ts, "event": "spawn_complete", "data": data}) + "\n")

    def send(self, to=AGENT, cwd=None):
        """The refusal text, or None when the message is allowed."""
        payload = {
            "session_id": "s1", "transcript_path": self.transcript,
            "cwd": cwd or self.repo, "hook_event_name": "PreToolUse",
            "tool_name": "SendMessage", "tool_use_id": "toolu_1",
            "tool_input": {"to": to, "summary": MARKER, "message": MARKER,
                           "type": "message", "recipient": to, "content": MARKER},
        }
        env = dict(os.environ, HOME=self.tmp, AE_RESUME_GUARD_DISABLE="")
        r = subprocess.run([sys.executable, HOOK_PATH], input=json.dumps(payload),
                           capture_output=True, text=True, cwd=self.tmp, env=env)
        assert r.returncode == 0 and not r.stderr, r
        if not r.stdout:
            return None
        out = json.loads(r.stdout)["hookSpecificOutput"]
        assert out["hookEventName"] == "PreToolUse", out
        assert out["permissionDecision"] == "deny", out
        return out["permissionDecisionReason"]

    def fire_log(self):
        path = os.path.join(self.repo, ".agentic", ".enforcement-fires.jsonl")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def rows(self):
        return [json.loads(line) for line in self.fire_log().splitlines()]


def _no_metadata(sb):
    pass


def _unreadable_metadata(sb):
    with open(os.path.join(sb.agents, f"agent-{AGENT}.meta.json"), "w") as f:
        f.write('{"worktreeCleanlyRemoved": tr')


def _removed(sb):
    sb.meta(finished=True, worktreeCleanlyRemoved=True)


def _not_isolated(sb):
    sb.meta(finished=True)


def _missing(sb):
    sb.meta(finished=True, worktreePath=sb.folder(exists=False))


def _running(sb):
    path = sb.folder()
    sb.meta(worktreePath=path)
    sb.stop(path=path, unchanged=True)


def _deleting(sb):
    path = sb.folder()
    sb.meta(finished=True, worktreePath=path)
    sb.stop(age_s=290, path=path, unchanged=True)


def _unchanged_but_old(sb):
    path = sb.folder()
    sb.meta(finished=True, worktreePath=path)
    sb.stop(age_s=310, path=path, unchanged=True)


def _kept_with_changes(sb):
    path = sb.folder()
    sb.meta(finished=True, worktreePath=path)
    sb.stop(path=path, unchanged=True)
    sb.stop(path=path, unchanged=False)


CASES = [
    ("1 no metadata", _no_metadata, None),
    ("2 unreadable metadata", _unreadable_metadata, None),
    ("3 cleanly removed", _removed, "removed"),
    ("4 not isolated", _not_isolated, None),
    ("5 folder missing", _missing, "missing"),
    ("6 running", _running, None),
    ("7 deleting, under 5 minutes", _deleting, "deleting"),
    ("7 unchanged, over 5 minutes", _unchanged_but_old, None),
    ("8 kept with changes", _kept_with_changes, None),
]


def test_decision_table():
    for label, build, reason in CASES:
        sb = Sandbox()
        build(sb)
        text = sb.send()
        got = [row["reason"] for row in sb.rows()]
        want = [f"resume refused: {reason}"] if reason else []
        assert got == want, (label, got)
        assert (text is not None) == bool(reason), (label, text)


def test_recipient_forms():
    sb = Sandbox()
    sb.meta(name="alpha", finished=True, worktreeCleanlyRemoved=True)
    for to in (AGENT, "alpha", "alpha [d92549]"):
        assert sb.send(to), to
    assert sb.send("alph") is None
    sb.meta(agent="a75b8a0249e312d10", name="alpha", finished=True)
    assert sb.send("alpha") is None
    assert sb.send(AGENT)


def test_name_lookup_skips_only_the_unreadable_files():
    sb = Sandbox()
    sb.meta(agent="a75b8a0249e312d10", name="alpha", finished=True,
            worktreeCleanlyRemoved=True)
    _unreadable_metadata(sb)
    with open(os.path.join(sb.agents, "agent-a0.meta.json"), "w") as f:
        f.write("[]")
    assert sb.send("alpha"), "an unrelated agent's bad file let the message through"
    assert sb.send("beta") is None
    assert sb.send(AGENT) is None


def test_stop_row_is_found_from_a_sender_in_another_repository():
    sb = Sandbox()
    _deleting(sb)
    assert sb.send(cwd=sb.make_repo("other")), "case 7 missed the folder's own log"


def test_location_names_only_what_the_last_stop_recorded():
    sb = Sandbox()
    path = sb.folder(exists=False)
    sb.meta(finished=True, worktreePath=path, worktreeBranch="worktree-agent-x")
    sb.stop(path=path, branch="feature/other-name", head=HEAD, unchanged=False)
    text = sb.send()
    assert (f"At its last recorded finish, it had branch `feature/other-name` "
            f"checked out at commit `{HEAD}`") in text, text
    assert "If the branch is gone, start from the commit." in text, text
    assert "worktree-agent-x" not in text, text

    sb.stop(path=path, head=HEAD, unchanged=False)
    text = sb.send()
    assert f"it had commit `{HEAD}` checked out with no branch" in text, text

    stopped_by_hand = Sandbox()
    path = stopped_by_hand.folder(exists=False)
    stopped_by_hand.meta(worktreePath=path, worktreeBranch="worktree-agent-x")
    stopped_by_hand.stop(path=path, branch="feature/old", head=HEAD, unchanged=False)
    no_row = Sandbox()
    no_row.meta(finished=True, worktreePath=no_row.folder(exists=False),
                worktreeBranch="worktree-agent-x")
    for sb in (stopped_by_hand, no_row):
        text = sb.send()
        assert "No record of the branch it finished on was found" in text, text
        assert "worktree-agent-x" not in text and "feature/old" not in text, text
        assert not {"branch", "head"} & set(sb.rows()[0]["detail"]), sb.rows()


def test_refusal_row_has_no_recipient_name_or_message_text():
    sb = Sandbox()
    path = sb.folder(exists=False)
    sb.meta(name="quokka-name", finished=True, worktreePath=path)
    sb.stop(path=path, branch="feature/x", head=HEAD, unchanged=False)
    assert sb.send("quokka-name")
    [row] = sb.rows()
    assert row["decision"] == "deny" and row["reason"] == "resume refused: missing", row
    assert row["detail"] == {
        "agent_self_corrects": True, "target_agent_id": AGENT,
        "worktree_path": path, "branch": "feature/x", "head": HEAD,
    }, row
    assert MARKER not in sb.fire_log() and "quokka-name" not in sb.fire_log()


def main():
    tests = [
        (name, fn) for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  [PASS] {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  [FAIL] {name}: {exc!r}")
    if failed:
        print(f"{failed} of {len(tests)} test(s) FAILED.")
        sys.exit(1)
    print(f"All {len(tests)} tests passed.")
    sys.exit(0)


if __name__ == "__main__":
    main()
