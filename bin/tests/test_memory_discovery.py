"""Hermetic startup, search, and confinement checks using the installed CLI shape."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[2]
HOOK = BASE / "hooks/memory_discovery.py"
CLI = BASE / "bin/ds-memory"


def configure(root, **modes):
    (root / ".agentic/config.json").write_text(json.dumps({"memory_discovery": {"version": 1, **modes}}))


def project(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    notes = root / ".agentic/memory"
    notes.mkdir(parents=True)
    configure(root, codex={"notes": "lookup"})
    (notes / "MEMORY.md").write_text("[Alpha](first.md)\n[Beta](last.md)")
    (notes / "first.md").write_text("private canary")
    (notes / "last.md").write_text("z" * 4096)
    return root


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("AGENTIC_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(key, raising=False)
    return project(tmp_path / "repo")


def run(root, *args, payload=""):
    proc = subprocess.run(
        [sys.executable, *args], input=payload, cwd=root, capture_output=True, text=True, timeout=5, check=True
    )
    assert proc.stderr == ""
    return proc.stdout


def cli(root, *args):
    return json.loads(run(root, CLI, *args))


def hook(root, adapter="codex", **event):
    data = {"hook_event_name": "SessionStart", "cwd": str(root), "source": "startup", **event}
    return run(root, HOOK, "session-start", adapter, payload=json.dumps(data))


def test_startup(repo):
    text = json.loads(hook(repo, agent_type="custom"))["hookSpecificOutput"]
    assert text["hookEventName"] == "SessionStart"
    assert "ds-memory search --adapter codex" in text["additionalContext"]
    assert all(word not in str(text) for word in ["Alpha", "first.md", "canary", str(repo)])
    for fields in [
        {"cwd": "."},
        {"cwd": None},
        {"hook_event_name": "SubagentStart"},
        {"agent_id": "child"},
        {"parent_session_id": "parent"},
        {"source": "resume"},
        {"source": "clear"},
        {"source": "compact"},
    ]:
        assert hook(repo, **fields) == ""
    assert not hook(repo, padding="X" * (1024 * 1024))
    assert not run(repo, HOOK, "session-start", "codex", payload="garbage")


def test_activation_and_modes(repo):
    config = repo / ".agentic/config.json"
    for invalid in (
        "[]",
        "{",
        '{"memory_discovery":{"version":2}}',
        '{"memory_discovery":{"version":1,"codex":{"notes":"bad"}}}',
    ):
        config.write_text(invalid)
        assert not hook(repo)
    config.unlink()
    assert not hook(repo)
    for mode in ("off", "external"):
        configure(repo, codex={"notes": mode})
        assert not hook(repo)
    configure(repo, codex={"notes": "lookup"})
    marker = repo / "AGENTS.md"
    marker.write_text("- agentic-engineering: opt-out\n")
    assert not hook(repo)
    assert cli(repo, "search", "Alpha")["status"] == "unavailable"
    marker.unlink()
    global_cfg = repo.parent / ".claude/agentic-engineering.json"
    global_cfg.parent.mkdir()
    for value in ("[]", '{"mode":"opt-in"}'):
        global_cfg.write_text(value)
        assert not hook(repo)
    marker.write_text("agentic-engineering: opt-in")
    assert hook(repo)


def test_legacy_source_owners_and_absence(repo):
    configure(repo, claude={"root": "lookup", "notes": "lookup"})
    (repo / "CLAUDE.md").write_text("<!-- dinostack:memory-main-only -->")
    (repo / "MEMORY.md").write_text("Alpha legacy")
    assert len(cli(repo, "search", "alpha")["results"]) == 1
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.local.json").write_text(
        '{"hooks":{"SessionStart":[{"command":"session-start-automem-index.py"}]}}'
    )
    assert not hook(repo, "claude")
    (repo / "CLAUDE.md").write_text("@MEMORY.md\n")
    assert not hook(repo, "claude")
    (repo / "CLAUDE.md").unlink()
    (repo / "MEMORY.md").unlink()
    assert "unavailable" in hook(repo, "claude")


def test_offsets_and_unambiguous_selection(repo):
    configure(repo, codex={"root": "lookup", "notes": "lookup"}, claude={"notes": "lookup"})
    (repo / "MEMORY.md").write_text("alpha\n" * 16)
    assert cli(repo, "search", "alpha")["status"] == "unavailable"
    args = ("search", "--adapter", "codex", "ALPHA beta")
    first = cli(repo, *args)
    assert first["next_offset"] == 16
    assert {item["source"] for item in first["results"]} == {"MEMORY.md"}
    last = cli(repo, *args, "--offset", "16")
    assert last["next_offset"] is None
    assert len(last["results"]) == 2
    token = last["results"][1]["handles"][0]
    page = cli(repo, "read", "--adapter", "codex", token)
    assert page["next_offset"] == 4000
    end = cli(repo, "read", "--adapter", "codex", token, "--offset", "4000")
    assert end["next_offset"] is None
    assert page["text"] + end["text"] == "z" * 4096


def test_missing_and_incomplete(repo):
    assert cli(repo, "search", ".*")["status"] == "no_matches"
    index = repo / ".agentic/memory/MEMORY.md"
    index.write_text("Alpha" * 500)
    assert cli(repo, "search", "alpha")["status"] == "incomplete"
    index.unlink()
    assert "unavailable" in hook(repo)
    assert cli(repo, "search", "alpha")["status"] == "unavailable"


def test_link_confinement_and_revalidation(repo):
    notes = repo / ".agentic/memory"
    index = notes / "MEMORY.md"
    handle = cli(repo, "search", "alpha")["results"][0]["handles"][0]
    assert cli(repo, "read", handle)["text"] == "private canary"
    for path in (
        "../first.md",
        "/tmp/first.md",
        "https://test/first.md",
        "nested/../../escape.md",
        "./MEMORY.md",
        "first%2emd",
    ):
        index.write_text(f"[Alpha]({path})")
        assert not cli(repo, "search", "alpha")["results"][0]["handles"]
    assert cli(repo, "read", handle)["status"] == "unavailable"
    index.write_text("[Alpha](first.md)")
    private = repo / "private.md"
    note = notes / "first.md"
    note.rename(private)
    note.symlink_to(private)
    assert cli(repo, "read", handle)["status"] == "unavailable"
    note.unlink()
    os.mkfifo(note)
    assert cli(repo, "read", handle)["status"] == "unavailable"
    note.unlink()
    os.link(private, note)
    assert cli(repo, "read", handle)["status"] == "unavailable"
    notes.rename(repo / "moved")
    notes.symlink_to(repo / "moved", target_is_directory=True)
    assert cli(repo, "search", "alpha")["status"] == "unavailable"


def test_nested_checkout_and_other_project(repo, monkeypatch):
    handle = cli(repo, "search", "alpha")["results"][0]["handles"][0]
    nested = project(repo / "nested")
    monkeypatch.setenv("GIT_WORK_TREE", str(repo))
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    assert cli(nested, "read", handle)["status"] == "unavailable"
    (nested / ".agentic/config.json").unlink()
    assert not hook(repo, cwd=str(nested))
    assert cli(nested, "search", "alpha")["status"] == "unavailable"


def test_only_complete_marker_lines_can_override_opt_out(repo):
    marker = repo / "AGENTS.md"
    marker.write_bytes(b"agentic-engineering:\r\nopt-in\r\n- agentic-engineering: opt-out\r\n")
    assert not hook(repo)
    assert cli(repo, "search", "alpha")["status"] == "unavailable"
    marker.write_bytes(b"- AGENTIC-ENGINEERING:\topt-in\r\nagentic-engineering: opt-out\r\n")
    assert hook(repo)


@pytest.mark.parametrize("boundary", [".agentic", ".agentic/memory", ".agentic/memory/team"])
def test_nested_repository_blocks_config_index_and_note_reads(repo, boundary):
    notes = repo / ".agentic/memory"
    (notes / "team").mkdir()
    (notes / "team/private.md").write_text("nested canary")
    (notes / "MEMORY.md").write_text("[Alpha](team/private.md)")
    handle = cli(repo, "search", "alpha")["results"][0]["handles"][0]
    assert cli(repo, "read", handle)["text"] == "nested canary"
    dotgit = repo / boundary / ".git"
    for create in (dotgit.mkdir, dotgit.touch):
        create()
        assert cli(repo, "read", handle)["status"] == "unavailable"
        if not boundary.endswith("team"):
            assert cli(repo, "search", "alpha")["status"] == "unavailable"
            assert "ds-memory search" not in hook(repo)
        if dotgit.is_dir():
            dotgit.rmdir()
