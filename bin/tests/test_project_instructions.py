"""Exercise project instruction reporting and actual hook payloads in isolated homes."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOK = REPO / "hooks/memory_discovery.py"
CORRECTIONS = ".agentic/corrections.md"


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("AGENTIC_CONFIG_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "project"
    subprocess.run(["git", "init", "-q", root], check=True)
    (root / ".agentic/memory").mkdir(parents=True)
    (root / ".agentic/memory/MEMORY.md").write_text("PRIVATE_CANARY")
    return root


def start(cwd, adapter="codex", source="startup", **fields):
    event = {"hook_event_name": "SessionStart", "cwd": str(cwd), "source": source, **fields}
    result = subprocess.run(
        [sys.executable, HOOK, "session-start", adapter], cwd=cwd,
        input=json.dumps(event), text=True, capture_output=True, timeout=5, check=True,
    )
    assert not result.stderr
    assert "PRIVATE_CANARY" not in result.stdout
    if not result.stdout:
        return ""
    assert len(result.stdout.rstrip()) <= 8500
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def report(cwd):
    command = """
import json, runpy, sys
from pathlib import Path
api = runpy.run_path(sys.argv[1])
doc = api["Doctor"](Path.cwd(), fix=False, json_mode=True)
api["check_memory_discovery"](doc)
print(json.dumps(doc.findings))
"""
    result = subprocess.run(
        [sys.executable, "-c", command, REPO / "bin/ds-doctor"], cwd=cwd, capture_output=True, text=True,
        timeout=5, check=True,
    )
    assert not result.stderr
    assert "PRIVATE_CANARY" not in result.stdout and "SHARED_CANARY" not in result.stdout
    return result.stdout


def configure(root, **settings):
    (root / ".agentic/config.json").write_text(json.dumps(settings))


@pytest.mark.parametrize("adapter", ["claude", "codex"])
def test_delivery_lifecycle(project, adapter):
    configure(project, project_corrections={"version": 1, adapter: "required"},
              memory_discovery={"version": 1, adapter: {"notes": "lookup"}})
    path = project / CORRECTIONS
    assert "missing" in start(project, adapter)
    path.write_text("SHARED_CANARY")
    for stage in ("startup", "resume", "compact", "clear"):
        text = start(project, adapter, stage)
        assert text.count("SHARED_CANARY") == 1
        assert "pauses" in text and "approvals" in text
        assert ("ds-memory search" in text) == (stage == "startup")
        for key in ("agent_id", "parent_id", "parent_session_id", "subagent_id"):
            assert not start(project, adapter, stage, **{key: "child"})
    assert "corrections=available" in report(project)
    assert not start(project, adapter, "unknown")
    assert not start(project, "gemini", "compact")
    path.write_text("updated")
    assert "updated" in start(project, adapter, "compact")
    path.write_text("x" * 8000)
    startup = start(project, adapter)
    assert "ds-memory search" in startup and "oversized" in startup and "xxx" not in startup
    assert "x" * 8000 in start(project, adapter, "compact")
    other = project.parent / "other"
    subprocess.run(["git", "init", "-q", other], check=True)
    assert not start(other, adapter, "resume")
    (project / "AGENTS.md").write_text("agentic-engineering: opt-out")
    assert not start(project, adapter)
    assert not start(project, adapter, "compact")


def test_active_config_and_opt_out(project, monkeypatch):
    profile = project.parent / "profile"
    profile.mkdir()
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", str(profile))
    (profile / "agentic-engineering.json").write_text('{"mode":"opt-in"}')
    configure(project, project_corrections={"version": 1, "claude": "required", "codex": "required"})
    (project / CORRECTIONS).write_text("SHARED_CANARY")
    doc = project / "AGENTS.md"
    doc.write_text("Z" * 47958)
    assert not start(project) and not start(project, "claude")
    doc.write_text("agentic-engineering: opt-in\n" + "Z" * 47958)
    text = start(project)
    assert "SHARED_CANARY" in text and "overflow" in text
    assert "SHARED_CANARY" in start(project, "claude")


def test_corrections_are_explicit_and_confined(project):
    path = project / CORRECTIONS
    path.write_text("SHARED_CANARY")
    assert not start(project)
    assert "corrections=omitted" in report(project)
    configure(project, project_corrections={"version": 1, "codex": "off"})
    assert not start(project)
    assert "corrections=off" in report(project)
    for settings in (None, {"version": True}, {"version": 1, "codex": "required", "path": "MEMORY.md"}):
        configure(project, project_corrections=settings)
        text = start(project)
        assert "invalid" in text and "SHARED_CANARY" not in text
    configure(project, project_corrections={"version": 1, "codex": "required"})
    assert not start(project, "claude")
    for body in ("é" * 1600, "x" * 8501):
        path.write_text("SHARED_CANARY" + body)
        text = start(project)
        assert "oversized" in text and "SHARED_CANARY" not in text
    assert "corrections=oversized" in report(project)
    for data in (b"", b"SHARED_CANARY\0", b"\xff"):
        path.write_bytes(data)
        assert "invalid" in start(project)
    path.unlink()
    private = project / ".agentic/memory/MEMORY.md"
    path.symlink_to(private)
    assert "invalid" in start(project)
    path.unlink()
    os.link(private, path)
    assert "invalid" in start(project)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib required for profile overrides")
def test_project_budget_override_and_fallback(project, monkeypatch):
    folder = project / "nested"
    cwd = folder / "inner"
    cwd.mkdir(parents=True)
    (folder / "AGENTS.override.md").write_text("override")
    (folder / "AGENTS.md").write_text("SHADOWED" * 20000)
    (cwd / "GUIDE.md").write_text("fallback")
    doc = project / "AGENTS.md"
    doc.write_text("é" * 23979)
    profile = project.parent / "alternate"
    profile.mkdir()
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", str(profile))
    inactive = project.parent / ".codex"
    inactive.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(inactive))
    (inactive / "config.toml").write_text("project_doc_max_bytes = 1000000")
    assert "32768" in start(cwd)
    info = report(cwd)
    assert "32768/47958" in info and "omitted_bytes=15198" in info
    assert "nested/AGENTS.override.md" in info and "nested/AGENTS.md" not in info
    assert "via=AGENTIC_CONFIG_DIR" in info and "receipt=unverified" in info
    cfg = profile / "config.toml"
    cfg.write_text('project_doc_max_bytes = 131072\nproject_doc_fallback_filenames = ["GUIDE.md"]')
    assert not start(cwd)
    info = report(cwd)
    assert "nested/inner/GUIDE.md" in info and "omitted_bytes=0" in info
    doc.write_text("x" * 131070)
    assert "14 bytes omitted at 131072" in start(cwd, source="compact")
    doc.write_text("x" * 150000)
    assert "131072/150000" in report(cwd)
    cfg.write_text('project_doc_fallback_filenames = ["../MEMORY.md"]')
    assert "unknown-assuming-default" in report(cwd)
    cfg.write_text("bad toml")
    assert "uncertain=true" in report(cwd)


def test_installed_codex_lifecycle_and_claude_import(project, monkeypatch):
    profile = project.parent / ".codex-profile"
    profile.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(profile))
    settings = REPO / ".codex/config/hooks.json"
    (profile / "hooks.json").symlink_to(settings)
    (profile / "agents").symlink_to(REPO / ".codex/agents")
    (project / "CLAUDE.md").write_text("@AGENTS.md\n<!-- dinostack:memory-main-only -->")
    (project / "AGENTS.md").write_text("SHARED_CANARY")
    configure(project, project_corrections={"version": 1, "codex": "required"})
    (project / CORRECTIONS).write_text("SHARED_CANARY")
    groups = json.loads(settings.read_text())["hooks"]["SessionStart"]
    [command] = [h["command"] for g in groups if not g.get("matcher") for h in g["hooks"]]
    event = {"hook_event_name": "SessionStart", "cwd": str(project), "source": "compact"}
    result = subprocess.run(["bash", "-c", command], input=json.dumps(event), text=True, capture_output=True,
                            cwd=project, timeout=5, check=True)
    assert "SHARED_CANARY" in result.stdout and not result.stderr
    info = report(project)
    assert "startup=1 lifecycle=1" in info and "legacy_memory=root" in info
    assert "import:" in info and "imports=inspection-only" in info
