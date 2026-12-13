"""Read-only Codex diagnostics with synthetic profiles and receipts."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


doctor = load("_ds_doctor_continuation", REPO / "bin/ds-doctor")


@pytest.fixture
def install(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "hooks"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    profile = tmp_path / "selected profile"
    profile.mkdir(mode=0o700)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "other"))
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", str(profile))
    monkeypatch.delenv("AE_ABDICATION_GUARD_DISABLE", raising=False)
    state = SimpleNamespace(enabled=True, observed="unobserved")
    guard = SimpleNamespace(guard_enabled=lambda _: state.enabled, guard_observation=lambda _: state.observed)
    monkeypatch.setitem(sys.modules, "codex_continuation", guard)
    diag = load("_guard_doctor", REPO / "hooks/codex_guard_doctor.py")
    monkeypatch.setitem(sys.modules, "codex_guard_doctor", diag)
    monkeypatch.setattr(diag, "worktree", lambda _: tmp_path)
    source = tmp_path / "source"
    snapshot = tmp_path / "snapshot"
    config = Path(".codex/config/hooks.json")
    for path in [source, snapshot]:
        (path / config).parent.mkdir(parents=True)
        (path / ".codex/hooks").mkdir()
        (path / "hooks").mkdir()
        (path / "hooks/codex_continuation.py").write_text("print('private')")
        (path / "hooks/memory_discovery.py").write_text("pass")
        (path / config).write_text(
            json.dumps(
                {
                    "hooks": {
                        event: [{"hooks": [{"type": "command", "command": f"bash {filename}"}]}]
                        for event, filename in diag.EVENTS.items()
                    }
                }
            )
        )
        for filename in diag.EVENTS.values():
            (path / ".codex/hooks" / filename).write_text("exit 0")
    monkeypatch.setattr(diag, "SOURCE", source)
    (profile / "hooks.json").symlink_to(snapshot / config)
    return SimpleNamespace(profile=profile, config=snapshot / config, snapshot=snapshot, state=state)


def finding(expected):
    doc = doctor.Doctor(REPO, fix=True, json_mode=True)
    doctor.check_codex_continuation(doc)
    [(severity, detail)] = doc.findings
    assert severity == expected
    assert "private" not in detail
    assert not doc.has_unresolved_findings()
    return detail


@pytest.mark.parametrize("receipt", ["unobserved", "submitted", "stopped", "block_requested"])
def test_ready_distinguishes_receipt_from_trust(install, receipt):
    install.state.observed = receipt
    data = install.config.read_bytes()
    detail = finding("OK")
    assert "submit=current stop=current snapshot=current" in detail
    assert f"trust=unverified observed={receipt}" in detail
    assert data == install.config.read_bytes()


@pytest.mark.parametrize("event,key", [("UserPromptSubmit", "submit"), ("Stop", "stop")])
@pytest.mark.parametrize("problem", ["missing", "changed", "duplicate"])
def test_bad_registration(install, event, key, problem):
    config = json.loads(install.config.read_text())
    groups = config["hooks"][event]
    if problem == "missing":
        groups.clear()
    elif problem == "changed":
        groups[0]["matcher"] = "never"
    else:
        groups *= 2
    install.config.write_text(json.dumps(config))
    assert f"{key}={problem}" in finding("WARN")


@pytest.mark.parametrize(
    "script",
    [
        ".codex/hooks/continuation-submit.sh",
        ".codex/hooks/continuation-stop.sh",
        "hooks/codex_continuation.py",
        "hooks/memory_discovery.py",
    ],
)
def test_snapshot_bytes_and_missing_script(install, script):
    path = install.snapshot / script
    path.write_bytes(b"stale")
    assert "snapshot=stale" in finding("WARN")
    path.unlink()
    assert "snapshot=missing" in finding("WARN")


def test_profile_precedence_malformed_and_opt_out(install, monkeypatch):
    install.config.write_text("private")
    assert "wiring=unknown" in finding("WARN")
    monkeypatch.delenv("AGENTIC_CONFIG_DIR")
    assert "submit=missing stop=missing" in finding("WARN")
    install.state.enabled = False
    assert "enabled=false" in finding("SKIP")
    monkeypatch.setenv("AE_ABDICATION_GUARD_DISABLE", "1")
    assert "environment override" in finding("SKIP")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib required")
@pytest.mark.parametrize("feature", ["hooks", "codex_hooks"])
def test_disabled_feature_wins_over_old_receipt(install, feature):
    install.state.observed = "block_requested"
    (install.profile / "config.toml").write_text(f"[features]\n{feature} = false\n")
    assert "hooks=disabled" in finding("WARN")


def test_unusable_profile_does_not_look_ready(install, monkeypatch):
    install.profile.chmod(0o770)
    assert "profile=unsafe" in finding("WARN")
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", "relative")
    assert "wiring=unknown" in finding("WARN")


def test_managed_hook_damage_advisory_is_independent_of_guard(install):
    path = install.profile / "hooks.json"
    path.unlink()
    path.write_bytes((REPO / ".codex/config/hooks.json").read_bytes())

    def inspect():
        doc = doctor.Doctor(REPO, fix=True, json_mode=True)
        doctor.check_codex_hook_link(doc)
        return doc.findings

    assert "flattened" in inspect()[0][1]
    assert not path.is_symlink()
    path.write_text('{"hooks":{}}')
    assert not inspect()
    path.unlink()
    path.symlink_to(REPO / ".codex/hooks.json")
    assert "broken" in inspect()[0][1]
    assert path.is_symlink() and not path.exists()
