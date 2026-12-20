"""Synthetic installations only. No model calls or user settings."""

import importlib.machinery
import importlib.util
import json
import shlex
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


_BIN = Path(__file__).resolve().parents[1]
doctor = _load("_ds_doctor_memory", _BIN / "ds-doctor")
memory = _load("_memory_doctor", _BIN.parent / "hooks/memory_doctor.py")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("CLAUDE_CONFIG_DIR", "AGENTIC_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path


def _settings(path, command, matcher="startup"):
    registration = {"type": "command", "command": command}
    group = {"matcher": matcher, "hooks": [registration]}
    data = {"hooks": {"SessionStart": [group]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return data


@pytest.mark.parametrize("adapter", ["claude", "gemini"])
def test_native_targets_and_duplicate_registration(home, adapter):
    script = home / "active snapshot/hooks/memory_discovery.py"
    path = home / f".{adapter}/settings.json"
    target = shlex.quote(str(script))
    command = (f"test -f {target} && DINOSTACK_MEMORY_DISCOVERY={adapter} "
               f"python3 {target} session-start {adapter} || exit 0")
    data = _settings(path, command, "*" if adapter == "claude" else "startup")
    assert memory.native_count(adapter) == 0
    script.parent.mkdir(parents=True)
    script.touch()
    assert memory.native_count(adapter) == 1
    data["hooks"]["SessionStart"] *= 2
    path.write_text(json.dumps(data))
    assert memory.native_count(adapter) == 2
    data["disableAllHooks"] = True
    path.write_text(json.dumps(data))
    assert memory.native_count(adapter) == 0
    _settings(path, command, "compact")
    assert memory.native_count(adapter) == 0
    path.write_text("{bad")
    assert memory.native_count(adapter) == -1


def test_codex_observes_active_profile_snapshot_and_feature_flag(home, monkeypatch):
    profile = home / "profile"
    profile.mkdir()
    snapshot = home / "snapshot"
    config = snapshot / ".codex/config/hooks.json"
    _settings(config, 'bash "$(dirname "$(dirname "$(realpath "$CODEX_HOME/hooks.json")")")/hooks/memory-discovery.sh"')
    (profile / "hooks.json").symlink_to(config)
    monkeypatch.setenv("CODEX_HOME", str(profile))
    assert memory.native_count("codex") == 0
    for target in (snapshot / ".codex/hooks/memory-discovery.sh", snapshot / "hooks/memory_discovery.py"):
        target.parent.mkdir(parents=True)
        target.touch()
    assert memory.native_count("codex") == 1
    if sys.version_info >= (3, 11):
        (profile / "config.toml").write_text("[features]\ncodex_hooks = false\n")
        assert memory.native_count("codex") == 0
    (profile / "config.toml").write_text("[invalid")
    assert memory.native_count("codex") == -1
    monkeypatch.setenv("AGENTIC_CONFIG_DIR", str(home / "other"))
    assert memory.native_count("codex") == 0


def test_opencode_installed_plugin_and_unsupported_native(home):
    plugin = home / "repo/.opencode/plugins/session-context.ts"
    plugin.parent.mkdir(parents=True)
    plugin.write_text("session.created memory_discovery.py experimental.chat.system.transform")
    installed = home / ".config/opencode/plugins/session-context.ts"
    installed.parent.mkdir(parents=True)
    installed.symlink_to(plugin)
    assert memory.native_count("opencode") == 0
    (home / "repo/hooks").mkdir()
    (home / "repo/hooks/memory_discovery.py").touch()
    assert memory.native_count("opencode") == 1
    assert memory.native_count("kimi") == memory.native_count("generic") == 0


@pytest.mark.parametrize("state,native,fallback,mode,severity", [
    ("lookup", 0, "absent", "unavailable", "WARN"),
    ("lookup", -1, "absent", "unknown", "WARN"),
    ("lookup", 1, "absent", "native", "OK"),
    ("lookup", 2, "absent", "conflict", "WARN"),
    ("lookup", 1, "active", "conflict", "WARN"),
    ("lookup", 0, "active", "fallback", "OK"),
    ("external", 1, "absent", "external", "OK"),
    ("off", 0, "stale", "off", "WARN"),
    ("missing", 1, "absent", "unavailable", "WARN"),
    ("conflict", 1, "absent", "conflict", "WARN"),
])
def test_doctor_routing(home, monkeypatch, state, native, fallback, mode, severity):
    monkeypatch.setattr(memory, "_instructions", lambda *_: None)
    discovery = SimpleNamespace(
        ADAPTERS=("claude",), ERRORS=(ValueError,), worktree=Path,
        _settings=lambda root: {"claude": {"notes": "private marker"}},
        discovery_status=lambda root, adapter: {"root": "off", "notes": state},
    )
    monkeypatch.setitem(sys.modules, "memory_discovery", discovery)
    monkeypatch.setitem(sys.modules, "memory_delivery", SimpleNamespace(fallback_status=lambda *_: fallback))
    monkeypatch.setitem(sys.modules, "memory_doctor", memory)
    monkeypatch.setattr(memory, "native_count", lambda _: native)
    doc = doctor.Doctor(repo_dir=home, fix=True, json_mode=True)
    doctor.check_memory_discovery(doc)
    [(status, message)] = doc.findings
    assert status == severity
    assert "private" not in message
    assert f"notes={state}" in message and f"delivery={mode}" in message
    assert "trust=unverified" in message
    assert not doc.has_unresolved_findings()


def test_unconfigured_lookup_skips_fallback_and_profile_reads(home, monkeypatch):
    monkeypatch.setattr(memory, "_instructions", lambda *_: None)
    discovery = SimpleNamespace(
        ADAPTERS=("claude", "cursor", "codex"), ERRORS=(ValueError,), worktree=Path,
        _settings=lambda root: {}, discovery_status=pytest.fail,
    )
    monkeypatch.setitem(sys.modules, "memory_discovery", discovery)
    monkeypatch.setitem(sys.modules, "memory_delivery", SimpleNamespace(fallback_status=pytest.fail))
    monkeypatch.setattr(memory, "native_count", pytest.fail)
    doc = doctor.Doctor(repo_dir=home, fix=False, json_mode=True)
    memory.check_project(doc, home)
    assert doc.findings == []


def test_fix_leaves_shell_quoted_discovery_command_intact(home):
    target = shlex.quote(str(home / "other clone/DinoStack/hooks/memory_discovery.py"))
    command = (f"test -f {target} && DINOSTACK_MEMORY_DISCOVERY=claude "
               f"python3 {target} session-start claude || exit 0")
    assert doctor._hook_replacement(command, home / "DinoStack") is None
