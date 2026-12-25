"""Native Codex launch and patch events against temporary local worktrees."""

import json
import runpy

import pytest
from test_codex_worker import DISPATCH, commit, denied, event, git, prepare, prepare_documents, run
from test_codex_worker import project as project
from test_codex_worker import ready as ready

GUARD = runpy.run_path(str(DISPATCH.parents[1] / ".codex/hooks/write_guard.py"))


def patch(root, body, **fields):
    data = dict(cwd=str(root), tool_name="apply_patch", hook_event_name="PreToolUse",
                tool_input={"command": f"*** Begin Patch\n{body}\n*** End Patch\n"}, **fields)
    GUARD["check"](data, dict(active=True, project_dir=str(root)), {"skeptic"}, GUARD["CAPTURE_PATHS"])


def test_conductor(ready):
    (ready / ".gitignore").write_text("/.agentic/\n/ignored/\n/.gitignore\n")
    for name in ("MEMORY.md", "sub/AGENTS.md", "CLAUDE.md", ".agentic/tasks.jsonl", "docs/planning/one", "ignored/a"):
        patch(ready, f"*** Add File: {name}\n+notes")
    for body in ("*** Add File: code.py\n+x", "*** Delete File: .gitignore",
                 "*** Update File: code.py\n@@\n-x\n+y",
                 "*** Update File: MEMORY.md\n*** Move to: code.py\n@@\n-x\n+y",
                 "*** Update File: code.py\n*** Move to: MEMORY.md\n@@\n-x\n+y",
                 "*** Delete File: .agentic/worktrees/one/AGENTS.md",
                 "*** Delete File: MEMORY.md\n*** Delete File: source",
                 "*** Add File: .agentic/../source", "*** Move to: MEMORY.md", "*** Invalid: source", ""):
        with pytest.raises(ValueError):
            patch(ready, body)


def test_read_only_and_capture(ready):
    patch(ready, "*** Add File: .agentic/learnings.md\n+ok", agent_id="child", agent_type="learning-extractor")
    for role in ("learning-extractor", "learnings-agent", "wrap-ticket", "skeptic"):
        with pytest.raises(ValueError):
            patch(ready, "*** Delete File: .agentic/tasks.jsonl", agent_id="child", agent_type=role)


@pytest.mark.parametrize("native_v2", (False, True))
def test_native_child_identity_and_release(ready, native_v2):
    reservation = json.loads(prepare(ready).stdout)
    pre = event(ready, reservation)
    child = dict(session_id=pre["session_id"], agent_id="child", agent_type="engineer")
    if not native_v2:
        pre["tool_name"] = "spawn_agent"
    denied(run(ready, "claim-worker", event={**pre, "session_id": ""}), "identity")
    assert run(ready, "claim-worker", event=pre).returncode == 0
    post = dict(pre, hook_event_name="PostToolUse", tool_response=json.dumps({"agent_id": "child"}))
    worker = ready / ".agentic/worktrees/one"
    add = f"*** Add File: {worker}/new\n+yes"
    with pytest.raises(ValueError):
        patch(ready, add, **child)
    if native_v2:
        transcript = ready.parent / "host.jsonl"
        item = dict(type="SubAgentActivity", kind="started", id=pre["tool_use_id"],
                    agent_path="/root/a", agent_thread_id="child")
        post.update(transcript_path=str(transcript), tool_response=json.dumps({"task_name": "/root/a"}))
        transcript.write_text(json.dumps(dict(type="response_item", payload={"item": item})) + "\n")
        denied(run(ready, "bind-worker", event=post), "no unique")
        transcript.write_text(json.dumps(dict(type="event_msg", payload=dict(thread_id=pre["session_id"], item=item))))
    denied(run(ready, "bind-worker", event={**post, "tool_use_id": "other"}), "unexpected")
    result = run(ready, "bind-worker", event=post)
    assert result.returncode == 0, result.stderr
    denied(run(ready, "bind-worker", event=post), "repeated")
    patch(ready, add, **child)
    for key in child:
        with pytest.raises(ValueError):
            patch(ready, add, **{**child, key: "other"})
    (worker / "alias").symlink_to(ready)
    for target in ("main.py", ".agentic/worktrees/two/file", worker / "alias/AGENTS.md", worker / ".git"):
        with pytest.raises(ValueError):
            patch(ready, f"*** Update File: {worker}/new\n*** Move to: {target}\n@@\n-a\n+b", **child)
    git(worker, "switch", "-qc", "changed")
    with pytest.raises(ValueError, match="branch changed"):
        patch(ready, add, **child)
    git(worker, "switch", "-q", "one")
    assert run(ready, "release-worker", reservation["dispatch_id"]).returncode == 0
    with pytest.raises(ValueError):
        patch(ready, add, **child)


def test_project_root_case_alias_including_new_target(ready, monkeypatch):
    alias = ready.with_name(ready.name.upper())
    if not alias.exists():
        alias.mkdir()
        original = type(ready).samefile
        monkeypatch.setattr(type(ready), "samefile",
                            lambda p, other: (p == alias and other == ready) or original(p, other))
    for target in (alias / ".gitignore", alias / "new/subtree/source.py"):
        with pytest.raises(ValueError, match="alias"):
            patch(ready, f"*** Add File: {target}\n+code")
    patch(ready, f"*** Add File: {ready.parent}/external\n+notes")


def test_reserved_qa_is_read_only(ready):
    result = run(ready, "prepare-worker", "--risk", "Low", "--task", "qa", "--role", "qa-engineer",
                 "--checkout", ready / ".agentic/worktrees/one")
    pre = event(ready, json.loads(result.stdout), "qa-engineer")
    assert run(ready, "claim-worker", event=pre).returncode == 0
    post = dict(pre, hook_event_name="PostToolUse", tool_response=json.dumps({"agent_id": "child"}))
    assert run(ready, "bind-worker", event=post).returncode == 0
    with pytest.raises(ValueError, match="read-only"):
        patch(ready, "*** Delete File: .agentic/worktrees/one/AGENTS.md",
              agent_type="qa-engineer", agent_id="child", session_id=pre["session_id"])


def test_wrap_ticket_first_matching_log(ready):
    def select(allowed, *denied):
        child = dict(agent_type="wrap-ticket", agent_id="child")
        patch(ready, f"*** Add File: {allowed}\n+decision", **child)
        for name in denied:
            with pytest.raises(ValueError):
                patch(ready, f"*** Add File: {name}\n+decision", **child)

    root, docs, custom = "decisions.md", "docs/decisions.md", "notes/custom.md"
    select(root, docs, custom)
    (ready / "docs/adr").mkdir(parents=True)
    (ready / "docs/adr/007-existing.md").touch()
    adr = "docs/adr/008-first-decision.md"
    select(adr, root, docs, "docs/adr/007-existing.md", "docs/adr/009-late.md")
    (ready / docs).touch()
    select(docs, root, custom, adr)
    (ready / root).touch()
    select(root, docs, custom, adr)
    (ready / "AGENTS.md").write_text(f"Decisions are recorded in `{custom}`.\n")
    select(custom, root, docs, adr)


@pytest.mark.parametrize("state", ("committed", "no commits", "no Git"))
def test_document_worker_writes_only_its_listed_files(project, tmp_path, state):
    if state == "committed":
        commit(project)
    if state == "no Git":
        project = tmp_path / "plain"
        project.mkdir()
    (project / "mine.md").write_text("local edit\n")
    result = prepare_documents(project, "notes/a.md", "decks/a.md", "notes/r\u00e9sum\u00e9.md")
    assert result.returncode == 0, result.stderr
    for name in ("notes/A.md", "notes/re\u0301sume\u0301.md"):
        denied(prepare_documents(project, name), "another worker holds")
    pre = event(project, json.loads(result.stdout), "worker")
    assert run(project, "claim-worker", event=pre).returncode == 0
    post = dict(pre, hook_event_name="PostToolUse", tool_response=json.dumps({"agent_id": "child"}))
    assert run(project, "bind-worker", event=post).returncode == 0
    child = dict(session_id=pre["session_id"], agent_id="child", agent_type="worker")
    patch(project, "*** Add File: notes/a.md\n+x\n*** Add File: decks/a.md\n+x", **child)
    for name in ("mine.md", "code.py"):
        with pytest.raises(ValueError, match="only write"):
            patch(project, f"*** Add File: {name}\n+x", **child)
    with pytest.raises(ValueError):
        patch(project, "*** Add File: notes/a.md\n+x")
    for name in ("code.py", "AGENTS.md", "AGENTS.override.md", "sub/CLAUDE.local.md", "gemini.md", "MEMORY.md",
                 "a/SKILL.md", "Agents/x.md", "commands/x.md", "output-styles/x.md", "prompts/x.md", "skills/a/b.md",
                 ".claude/a.md", "../outside.md"):
        assert prepare_documents(project, name).returncode == 2, name
    result = prepare_documents(project, "notes/claude-pricing.md")
    assert result.returncode == 0, result.stderr
