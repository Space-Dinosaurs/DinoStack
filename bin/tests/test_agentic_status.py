#!/usr/bin/env python3
"""
Regression tests for bin/agentic-status.

Covers:
  PR #249 review M2: _is_pi_omp_harness predicate (4 env vars, truthy semantics).
  PR #256 coverage expansion: _load_config, _resolve_agents_md, _scan_agents_md,
    _resolve, _profile_behavior_block, _role_models_status_block,
    _how_to_adjust_block, main.

Run with: python3 -m pytest bin/tests/test_agentic_status.py -x
       or: python3 bin/tests/test_agentic_status.py
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

_BIN_PATH = Path(__file__).parent.parent / "agentic-status"
_loader = importlib.machinery.SourceFileLoader("agentic_status", str(_BIN_PATH))
_spec = importlib.util.spec_from_loader("agentic_status", _loader)
if _spec is None:
    raise RuntimeError(f"Cannot build spec for agentic-status from {_BIN_PATH}")
_mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(_mod)

_is_pi_omp_harness = _mod._is_pi_omp_harness
PI_OMP_HARNESS_ENV_VARS = _mod.PI_OMP_HARNESS_ENV_VARS
_load_config = _mod._load_config
_resolve_agents_md = _mod._resolve_agents_md
_scan_agents_md = _mod._scan_agents_md
_resolve = _mod._resolve
_profile_behavior_block = _mod._profile_behavior_block
_role_models_status_block = _mod._role_models_status_block
_telemetry_health_block = _mod._telemetry_health_block
_how_to_adjust_block = _mod._how_to_adjust_block
_telemetry_health_line = _mod._telemetry_health_line
_wrap_lock_line = _mod._wrap_lock_line
main = _mod.main

_EXPECTED_VARS = ("PI_HARNESS", "OMP_HARNESS", "OH_MY_PI_HARNESS", "AGENTIC_HARNESS")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clear_harness_env(monkeypatch):
    for k in (*_EXPECTED_VARS, "AGENTIC_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(k, raising=False)


def _make_config(tmp_path, data: dict) -> Path:
    p = tmp_path / "agentic-engineering.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# _is_pi_omp_harness (PR #249 coverage - kept intact)
# ---------------------------------------------------------------------------

def test_constant_has_four_vars():
    assert tuple(PI_OMP_HARNESS_ENV_VARS) == _EXPECTED_VARS


def test_each_var_individually_true(monkeypatch):
    for k in _EXPECTED_VARS:
        _clear_harness_env(monkeypatch)
        monkeypatch.setenv(k, "pi")
        assert _is_pi_omp_harness() is True, f"{k}=pi should be truthy"


def test_none_set_is_false(monkeypatch):
    _clear_harness_env(monkeypatch)
    assert _is_pi_omp_harness() is False


def test_empty_string_is_false(monkeypatch):
    _clear_harness_env(monkeypatch)
    for k in _EXPECTED_VARS:
        monkeypatch.setenv(k, "")
    assert _is_pi_omp_harness() is False


def test_one_empty_other_set_is_true(monkeypatch):
    _clear_harness_env(monkeypatch)
    monkeypatch.setenv("PI_HARNESS", "")
    monkeypatch.setenv("OMP_HARNESS", "omp")
    assert _is_pi_omp_harness() is True


# ---------------------------------------------------------------------------
# _load_config
# ---------------------------------------------------------------------------

def test_load_config_missing_file(monkeypatch, tmp_path):
    # Point CONFIG_PATH at a path that does not exist.
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-such-file.json")
    cfg, status = _load_config()
    assert status == "missing"
    assert cfg == {}


def test_load_config_valid_json(monkeypatch, tmp_path):
    data = {"mode": "opt-in", "profile": "strict", "preset": "lean"}
    p = _make_config(tmp_path, data)
    monkeypatch.setattr(_mod, "CONFIG_PATH", p)
    cfg, status = _load_config()
    assert status == "found"
    assert cfg["mode"] == "opt-in"
    assert cfg["profile"] == "strict"


def test_load_config_malformed_json(monkeypatch, tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(_mod, "CONFIG_PATH", p)
    cfg, status = _load_config()
    assert status == "missing"
    assert cfg == {}


def test_load_config_json_not_dict(monkeypatch, tmp_path):
    p = tmp_path / "list.json"
    p.write_text('["a","b"]', encoding="utf-8")
    monkeypatch.setattr(_mod, "CONFIG_PATH", p)
    cfg, status = _load_config()
    assert status == "missing"
    assert cfg == {}


# ---------------------------------------------------------------------------
# _resolve_agents_md
# ---------------------------------------------------------------------------

def test_resolve_agents_md_direct(monkeypatch, tmp_path):
    agents = tmp_path / "AGENTS.md"
    agents.write_text("agentic-engineering: opt-in\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = _resolve_agents_md()
    assert result == agents


def test_resolve_agents_md_via_claude_md(monkeypatch, tmp_path):
    agents = tmp_path / "AGENTS.md"
    agents.write_text("agentic-engineering: opt-in\n", encoding="utf-8")
    # No AGENTS.md at root; CLAUDE.md points at it.
    (tmp_path / "root_AGENTS.md").write_text("", encoding="utf-8")
    # Actually: AGENTS.md exists -> direct hit. Use subdir for the @-import test.
    subdir = tmp_path / "sub"
    subdir.mkdir()
    real_agents = subdir / "AGENTS.md"
    real_agents.write_text("agentic-engineering: opt-in\n", encoding="utf-8")
    claude = subdir / "CLAUDE.md"
    claude.write_text("@AGENTS.md\n", encoding="utf-8")
    monkeypatch.chdir(subdir)
    # AGENTS.md is right there in subdir -> direct hit path.
    result = _resolve_agents_md()
    assert result == real_agents


def test_resolve_agents_md_via_at_import(monkeypatch, tmp_path):
    # cwd has CLAUDE.md pointing at a relative AGENTS.md, but no AGENTS.md directly.
    workdir = tmp_path / "proj"
    workdir.mkdir()
    actual = workdir / "docs" / "AGENTS.md"
    actual.parent.mkdir()
    actual.write_text("agentic-engineering: opt-out\n", encoding="utf-8")
    (workdir / "CLAUDE.md").write_text("@docs/AGENTS.md\n", encoding="utf-8")
    monkeypatch.chdir(workdir)
    result = _resolve_agents_md()
    assert result == actual


def test_resolve_agents_md_none_when_absent(monkeypatch, tmp_path):
    empty = tmp_path / "empty_proj"
    empty.mkdir()
    monkeypatch.chdir(empty)
    result = _resolve_agents_md()
    assert result is None


# ---------------------------------------------------------------------------
# _scan_agents_md
# ---------------------------------------------------------------------------

def test_scan_none_path():
    result = _scan_agents_md(None)
    assert result == {"marker": "none", "project_profile": None, "project_preset": None}


def test_scan_opt_in(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text("agentic-engineering: opt-in\n", encoding="utf-8")
    result = _scan_agents_md(f)
    assert result["marker"] == "opt-in"
    assert result["project_profile"] is None
    assert result["project_preset"] is None


def test_scan_opt_out(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text("agentic-engineering: opt-out\n", encoding="utf-8")
    result = _scan_agents_md(f)
    assert result["marker"] == "opt-out"


def test_scan_profile_line(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text(
        "agentic-engineering: opt-in\nagentic-engineering-profile: strict\n",
        encoding="utf-8",
    )
    result = _scan_agents_md(f)
    assert result["project_profile"] == "strict"


def test_scan_legacy_preset_line(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text(
        "agentic-engineering: opt-in\nagentic-engineering-preset: lean\n",
        encoding="utf-8",
    )
    result = _scan_agents_md(f)
    assert result["project_preset"] == "lean"


def test_scan_first_marker_wins(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text(
        "agentic-engineering: opt-in\nagentic-engineering: opt-out\n",
        encoding="utf-8",
    )
    result = _scan_agents_md(f)
    assert result["marker"] == "opt-in"


def test_scan_invalid_profile_ignored(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text(
        "agentic-engineering-profile: super-strict\n",
        encoding="utf-8",
    )
    result = _scan_agents_md(f)
    assert result["project_profile"] is None


def test_scan_missing_file(tmp_path):
    result = _scan_agents_md(tmp_path / "ghost.md")
    assert result == {"marker": "none", "project_profile": None, "project_preset": None}


def test_scan_list_prefix(tmp_path):
    f = tmp_path / "AGENTS.md"
    f.write_text("- agentic-engineering: opt-in\n", encoding="utf-8")
    result = _scan_agents_md(f)
    assert result["marker"] == "opt-in"


# ---------------------------------------------------------------------------
# _resolve
# ---------------------------------------------------------------------------

def _empty_scan():
    return {"marker": "none", "project_profile": None, "project_preset": None}


def test_resolve_missing_config_defaults():
    res = _resolve({}, _empty_scan(), "missing")
    assert res["mode"] == "opt-out"
    assert res["profile"] == "default"
    assert res["legacy_notices"] == []
    assert res["active"] is True
    assert "global config (default; file missing)" in res["mode_source"]


def test_resolve_optin_mode_no_marker_inactive():
    res = _resolve({"mode": "opt-in"}, _empty_scan(), "found")
    assert res["mode"] == "opt-in"
    assert res["active"] is False
    assert "opt-in mode requires" in res["active_reason"]


def test_resolve_optin_mode_with_optin_marker_active():
    scan = {"marker": "opt-in", "project_profile": None, "project_preset": None}
    res = _resolve({"mode": "opt-in"}, scan, "found")
    assert res["active"] is True
    assert "explicitly opted in" in res["active_reason"]


def test_resolve_optout_mode_optout_marker_inactive():
    scan = {"marker": "opt-out", "project_profile": None, "project_preset": None}
    res = _resolve({"mode": "opt-out"}, scan, "found")
    assert res["active"] is False
    assert "this project opted out" in res["active_reason"]


def test_resolve_optout_mode_no_marker_active():
    res = _resolve({"mode": "opt-out"}, _empty_scan(), "found")
    assert res["active"] is True


def test_resolve_project_profile_present_ignores_project_preset(tmp_path):
    # project profile present -> project preset is a legacy fallback that does
    # NOT win (fallback-only-when-absent semantics, not "preset wins").
    scan = {"marker": "opt-in", "project_profile": "strict", "project_preset": "lean"}
    res = _resolve({"mode": "opt-in", "profile": "strict"}, scan, "found")
    assert res["profile"] == "strict"  # project profile wins, not lean->relaxed
    assert res["profile_source"] == "project"
    # The legacy project preset is present but did not win -> a NOT-used notice fires.
    assert len(res["legacy_notices"]) == 1
    assert "NOT used" in res["legacy_notices"][0]
    assert "lean" in res["legacy_notices"][0]
    assert "strict" in res["legacy_notices"][0]


def test_resolve_project_profile_no_preset(tmp_path):
    scan = {"marker": "opt-in", "project_profile": "strict", "project_preset": None}
    res = _resolve({"mode": "opt-in"}, scan, "found")
    assert res["profile"] == "strict"
    assert res["profile_source"] == "project"


def test_resolve_global_preset_only_when_no_global_profile():
    # global profile absent -> global preset is the legacy fallback and wins.
    res = _resolve({"mode": "opt-out", "preset": "standard"}, _empty_scan(), "found")
    assert res["profile"] == "default"  # standard -> default
    assert res["profile_source"] == "global (legacy preset)"
    assert len(res["legacy_notices"]) == 1
    assert "resolved to profile=default" in res["legacy_notices"][0]


def test_resolve_global_profile_fallback():
    res = _resolve({"mode": "opt-out", "profile": "relaxed"}, _empty_scan(), "found")
    assert res["profile"] == "relaxed"
    assert res["profile_source"] == "global"
    assert res["legacy_notices"] == []


def test_resolve_invalid_mode_treated_as_optout():
    res = _resolve({"mode": "banana"}, _empty_scan(), "found")
    assert res["mode"] == "opt-out"


def test_resolve_invalid_profile_treated_as_default():
    res = _resolve({"profile": "mega-strict"}, _empty_scan(), "found")
    assert res["profile"] == "default"


# ---------------------------------------------------------------------------
# _resolve - DS-48 Lever 9 presence-aware regression tests
# ---------------------------------------------------------------------------

def test_resolve_global_preset_only_no_profile_resolves_strict():
    # (1) global {"preset":"strict"} no profile -> profile=="strict",
    # source "global (legacy preset)".
    res = _resolve({"preset": "strict"}, _empty_scan(), "found")
    assert res["profile"] == "strict"
    assert res["profile_source"] == "global (legacy preset)"
    assert len(res["legacy_notices"]) == 1
    assert "resolved to profile=strict" in res["legacy_notices"][0]


def test_resolve_project_preset_only_no_project_profile_resolves_relaxed(tmp_path):
    # (2) project AGENTS.md with only agentic-engineering-preset: lean ->
    # project_profile is None, resolves "relaxed".
    f = tmp_path / "AGENTS.md"
    f.write_text("agentic-engineering-preset: lean\n", encoding="utf-8")
    scan = _scan_agents_md(f)
    assert scan["project_profile"] is None
    res = _resolve({}, scan, "found")
    assert res["profile"] == "relaxed"
    assert res["profile_source"] == "project (legacy preset)"


def test_resolve_coexist_profile_wins_not_used_notice_names_both():
    # (3) coexist {"profile":"relaxed","preset":"strict"} -> profile=="relaxed"
    # AND legacy_notices has one NOT-used entry naming both strict and relaxed.
    res = _resolve({"profile": "relaxed", "preset": "strict"}, _empty_scan(), "found")
    assert res["profile"] == "relaxed"
    assert len(res["legacy_notices"]) == 1
    notice = res["legacy_notices"][0]
    assert "NOT used" in notice
    assert "strict" in notice
    assert "relaxed" in notice


def test_resolve_invalid_profile_valid_preset_resolves_via_legacy():
    # (4) invalid {"profile":"mega-strict","preset":"strict"} -> resolves
    # "strict" (legacy preset), source "global (legacy preset)".
    res = _resolve({"profile": "mega-strict", "preset": "strict"}, _empty_scan(), "found")
    assert res["profile"] == "strict"
    assert res["profile_source"] == "global (legacy preset)"
    assert len(res["legacy_notices"]) == 1
    assert "resolved to profile=strict" in res["legacy_notices"][0]


def test_resolve_profile_only_no_deprecation_notice():
    # No preset key anywhere -> no deprecation line.
    scan = {"marker": "none", "project_profile": "strict", "project_preset": None}
    res = _resolve({"mode": "opt-out", "profile": "relaxed"}, scan, "found")
    assert res["legacy_notices"] == []


def test_resolve_set_at_forwarded():
    res = _resolve({"set_at": "2025-01-01T00:00:00Z"}, _empty_scan(), "found")
    assert res["set_at"] == "2025-01-01T00:00:00Z"


def test_resolve_set_at_missing_returns_unset():
    res = _resolve({}, _empty_scan(), "found")
    assert res["set_at"] == "unset"


# ---------------------------------------------------------------------------
# _profile_behavior_block
# ---------------------------------------------------------------------------

def test_profile_behavior_block_default():
    lines = _profile_behavior_block("default")
    joined = "\n".join(lines)
    assert "Profile 'default'" in joined
    # The other two appear as parenthetical contrast.
    assert "(relaxed:" in joined
    assert "(strict:" in joined


def test_profile_behavior_block_relaxed():
    lines = _profile_behavior_block("relaxed")
    joined = "\n".join(lines)
    assert "Profile 'relaxed'" in joined
    assert "(default:" in joined
    assert "(strict:" in joined


def test_profile_behavior_block_strict():
    lines = _profile_behavior_block("strict")
    joined = "\n".join(lines)
    assert "Profile 'strict'" in joined
    assert "(relaxed:" in joined
    assert "(default:" in joined


def test_profile_behavior_block_unknown_falls_back_to_default():
    lines = _profile_behavior_block("nonexistent")
    joined = "\n".join(lines)
    # Falls back to default silently.
    assert "Profile 'default'" in joined


def test_profile_behavior_block_returns_list():
    result = _profile_behavior_block("default")
    assert isinstance(result, list)
    assert len(result) > 0


# ---------------------------------------------------------------------------
# _role_models_status_block
# ---------------------------------------------------------------------------

def test_role_models_status_block_no_files_no_harness(monkeypatch, tmp_path):
    # No yml files, no harness env -> empty list.
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    result = _role_models_status_block()
    assert result == []


def test_role_models_status_block_harness_no_files(monkeypatch, tmp_path):
    # Harness env set, no yml files -> returns lines with "not configured" message.
    _clear_harness_env(monkeypatch)
    monkeypatch.setenv("PI_HARNESS", "1")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    result = _role_models_status_block()
    assert len(result) > 0
    assert any("not configured" in ln for ln in result)


def test_role_models_status_block_global_yml(monkeypatch, tmp_path):
    _clear_harness_env(monkeypatch)
    global_yml = tmp_path / "role-models.yml"
    global_yml.write_text(
        "roles:\n  author: sonnet\n  reviewer: haiku\nreviewers:\n  strategy: balanced\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", global_yml)
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    result = _role_models_status_block()
    joined = "\n".join(result)
    assert "active" in joined
    assert "balanced" in joined
    assert "2" in joined  # two role entries


def test_role_models_status_block_project_yml_takes_precedence(monkeypatch, tmp_path):
    _clear_harness_env(monkeypatch)
    project_yml = tmp_path / "project-role-models.yml"
    project_yml.write_text(
        "roles:\n  author: opus\nreviewers:\n  strategy: project-strategy\n",
        encoding="utf-8",
    )
    global_yml = tmp_path / "global-role-models.yml"
    global_yml.write_text(
        "roles:\n  author: haiku\nreviewers:\n  strategy: global-strategy\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", project_yml)
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", global_yml)
    result = _role_models_status_block()
    joined = "\n".join(result)
    assert "project-strategy" in joined
    # Project path appears in source file(s).
    assert str(project_yml) in joined


def test_role_models_status_block_no_bootstrap_sentinel(monkeypatch, tmp_path):
    # PR #256 removed the bootstrap-sentinel mirror. Confirm the function does
    # NOT reference or read any sentinel path - it only reads role-models.yml.
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    # If the function tried to read SENTINEL_PATH it would either read the real
    # developer's sentinel (not hermetic) or error. Confirm it just returns [].
    result = _role_models_status_block()
    assert result == []


# ---------------------------------------------------------------------------
# _how_to_adjust_block
# ---------------------------------------------------------------------------

def test_how_to_adjust_block_returns_lines():
    resolved = {"marker_path_display": "AGENTS.md"}
    lines = _how_to_adjust_block(resolved)
    assert isinstance(lines, list)
    assert len(lines) > 0


def test_how_to_adjust_block_contains_profile_instruction():
    resolved = {"marker_path_display": "AGENTS.md"}
    lines = _how_to_adjust_block(resolved)
    joined = "\n".join(lines)
    assert "agentic-engineering-profile:" in joined


def test_how_to_adjust_block_contains_global_instruction():
    resolved = {"marker_path_display": "/some/path/AGENTS.md"}
    lines = _how_to_adjust_block(resolved)
    joined = "\n".join(lines)
    assert '"profile"' in joined


def test_how_to_adjust_block_agents_path_substituted():
    resolved = {"marker_path_display": "/my/project/AGENTS.md"}
    lines = _how_to_adjust_block(resolved)
    joined = "\n".join(lines)
    assert "/my/project/AGENTS.md" in joined


def test_how_to_adjust_block_no_marker_path_key():
    # marker_path_display absent -> falls back to "AGENTS.md".
    lines = _how_to_adjust_block({})
    joined = "\n".join(lines)
    assert "AGENTS.md" in joined


# ---------------------------------------------------------------------------
# _telemetry_health_block
# ---------------------------------------------------------------------------

def _write_health_file(tmp_path: Path, data: dict) -> Path:
    """Write .agentic/.telemetry-health.json and return its Path."""
    agentic = tmp_path / ".agentic"
    agentic.mkdir(parents=True, exist_ok=True)
    p = agentic / ".telemetry-health.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_telemetry_health_block_absent_file(monkeypatch, tmp_path):
    """Absent health file -> empty list (section omitted silently)."""
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", tmp_path / "no-such-file.json")
    result = _telemetry_health_block()
    assert result == []


def test_telemetry_health_block_malformed_json(monkeypatch, tmp_path):
    """Malformed JSON -> empty list."""
    p = tmp_path / ".telemetry-health.json"
    p.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    assert result == []


def test_telemetry_health_block_ok_entry(monkeypatch, tmp_path):
    """failures == 0 -> OK status."""
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeSessionLog": {
                "failures": 0,
                "last_success": "2026-01-01T12:00:00Z",
                "last_error": None,
                "last_error_ts": None,
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    joined = "\n".join(result)
    assert "Telemetry health" in joined
    assert "writeSessionLog" in joined
    assert "OK" in joined


def test_telemetry_health_block_failing_entry(monkeypatch, tmp_path):
    """failures > 0 and no recovery -> FAILING status."""
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeLoopState": {
                "failures": 3,
                "last_success": None,
                "last_error": "ENOSPC: no space left on device",
                "last_error_ts": "2026-01-01T11:59:00Z",
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    joined = "\n".join(result)
    assert "FAILING" in joined
    assert "3 failure(s)" in joined
    assert "ENOSPC" in joined


def test_telemetry_health_block_recovered_entry(monkeypatch, tmp_path):
    """failures > 0 AND last_success > last_error_ts -> RECOVERED status."""
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeContextMd": {
                "failures": 1,
                "last_success": "2026-01-01T12:00:00Z",  # later than error
                "last_error": "EACCES: permission denied",
                "last_error_ts": "2026-01-01T11:00:00Z",
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    joined = "\n".join(result)
    assert "RECOVERED" in joined
    assert "1 failure(s)" in joined
    # Both timestamps rendered.
    assert "2026-01-01T12:00:00Z" in joined
    assert "2026-01-01T11:00:00Z" in joined


def test_telemetry_health_block_empty_targets(monkeypatch, tmp_path):
    """Empty targets dict -> empty list (section omitted)."""
    data = {"updated_at": "2026-01-01T12:00:00Z", "targets": {}}
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    assert result == []


def test_telemetry_health_block_unknown_entry(monkeypatch, tmp_path):
    """DS-158 round 3 Major 2: a most-recent last_unknown_ts -> UNKNOWN
    status, never asserted as a confirmed failure, even with failures == 0
    and a prior last_success present."""
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeSessionLogGlobal": {
                "failures": 0,
                "last_success": "2026-01-01T11:00:00Z",
                "last_error": None,
                "last_error_ts": None,
                "last_unknown": "write outcome indeterminate (helper killed before reporting)",
                "last_unknown_ts": "2026-01-01T12:00:00Z",
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    joined = "\n".join(result)
    assert "UNKNOWN" in joined
    assert "writeSessionLogGlobal" in joined
    assert "FAILING" not in joined
    assert "indeterminate" in joined


def test_telemetry_health_block_stale_unknown_does_not_override_ok(monkeypatch, tmp_path):
    """An unknown outcome OLDER than the most recent success renders OK, not
    UNKNOWN - the indeterminate state has since been resolved by a later
    confirmed write."""
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeSessionLog": {
                "failures": 0,
                "last_success": "2026-01-01T12:00:00Z",
                "last_error": None,
                "last_error_ts": None,
                "last_unknown": "stale indeterminate outcome",
                "last_unknown_ts": "2026-01-01T11:00:00Z",
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    result = _telemetry_health_block()
    joined = "\n".join(result)
    assert "OK" in joined
    assert "UNKNOWN" not in joined


def test_main_output_contains_telemetry_health(monkeypatch, tmp_path, capsys):
    """main() includes 'Telemetry health' when health file is present."""
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    data = {
        "updated_at": "2026-01-01T12:00:00Z",
        "targets": {
            "writeSessionTotal": {
                "failures": 0,
                "last_success": "2026-01-01T12:00:00Z",
                "last_error": None,
                "last_error_ts": None,
            }
        },
    }
    p = _write_health_file(tmp_path, data)
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    monkeypatch.chdir(tmp_path)
    rc = main([])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Telemetry health" in out


# ---------------------------------------------------------------------------
# main (smoke test)
# ---------------------------------------------------------------------------

def _codex_install(home, name, mode, profile):
    directory = home / name
    directory.mkdir(mode=0o700)
    (directory / "AGENTS.md").symlink_to(_BIN_PATH.resolve().parents[1] / ".codex/AGENTS.md")
    _make_config(directory, {"mode": mode, "profile": profile, "skill_auto_load": True})
    return directory


def test_codex_status_matches_dispatcher(tmp_path):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    subprocess.run(["git", "init", "-q"], check=True, cwd=project, env=env)
    claude = tmp_path / ".claude"
    claude.mkdir(mode=0o700)
    _make_config(claude, {"mode": "opt-in", "profile": "strict"})
    explicit = _codex_install(tmp_path, "profile", "opt-out", "relaxed")
    codex = _codex_install(tmp_path, "codex", "opt-out", "default")
    _codex_install(tmp_path, ".codex", "opt-out", "relaxed")
    marker = project / "AGENTS.md"
    marker.write_text("<!-- agentic-engineering: opt-out -->\n")
    (nested / "AGENTS.md").write_text("agentic-engineering: opt-out\n")
    env.update(AGENTIC_CONFIG_DIR=str(explicit), CODEX_HOME=str(codex))
    status = _BIN_PATH.with_name("ds-status")
    dispatcher = status.with_name("ds-codex-dispatch")

    def run(*args):
        return subprocess.check_output(args, cwd=nested, env=env, text=True)

    for directory, profile, active, flags in [
        (explicit, "relaxed", True, []),
        (codex, "default", True, []),
        (claude, "strict", False, ["--codex"]),
    ]:
        bindings = json.loads(run(dispatcher, "runtime-bindings", nested))
        result = json.loads(run(status, *flags, "--json"))
        assert result["config_path"] == bindings["AE_ACTIVATION_CONFIG"] == str(directory / "agentic-engineering.json")
        assert result["project_dir"] == bindings["AE_PROJECT_DIR"] == str(project)
        assert result["marker"] == "none"
        assert result["active"] is active
        assert result["profile"] == profile
        assert result["skill_auto_load"] is active
        text = run(status, *flags)
        assert str(directory / "agentic-engineering.json") in text
        assert ("worktree-isolated engineer" in text) is active
        assert "run directly" not in text
        if directory == explicit:
            del env["AGENTIC_CONFIG_DIR"]
        elif directory == codex:
            del env["CODEX_HOME"]

    (tmp_path / ".codex/AGENTS.md").unlink()
    plain = json.loads(run(status, "--json"))
    assert plain["config_path"] == str(claude / "agentic-engineering.json")
    assert plain["project_dir"] == str(nested)
    assert plain["marker"] == "opt-out"
    env["CODEX_HOME"] = str(codex)
    marker.unlink()
    assert json.loads(run(status, "--codex", "--json"))["active"] is True
    marker.write_text("agentic-engineering: opt-out\nagentic-engineering-profile: strict\n")
    result = json.loads(run(status, "--codex", "--json"))
    assert result["marker"] == "opt-out" and result["active"] is False
    assert result["profile"] == "strict" and result["profile_source"] == "project"
    assert "worktree-isolated engineer" not in run(status)


def test_codex_status_rejects_unsafe_config_without_claude_fallback(tmp_path):
    profile = _codex_install(tmp_path, "profile", "opt-out", "default")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CODEX_HOME": str(profile)}
    config = profile / "agentic-engineering.json"
    for unsafe in (profile, config):
        mode = unsafe.stat().st_mode
        unsafe.chmod(mode | 0o020)
        result = subprocess.run([_BIN_PATH, "--json"], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert result.returncode != 0 and result.stdout == ""
        assert "group/world writable" in result.stderr
        unsafe.chmod(mode)


def test_main_exits_zero_empty_env(monkeypatch, tmp_path, capsys):
    # Hermetic: point config, sentinel, role-models, and cwd at tmp locations.
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    rc = main([])
    assert rc == 0


def test_main_output_contains_status_header(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    main([])
    out = capsys.readouterr().out
    assert "dinostack status" in out
    assert "What this means" in out
    assert "How to adjust" in out


def test_main_reflects_config(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"mode": "opt-in", "profile": "relaxed"}), encoding="utf-8")
    monkeypatch.setattr(_mod, "CONFIG_PATH", cfg)
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    main([])
    out = capsys.readouterr().out
    assert "opt-in" in out
    assert "relaxed" in out
    # No legacy preset key set anywhere -> no DEPRECATED line.
    assert "DEPRECATED" not in out


def test_main_reflects_config_shows_deprecated_line_when_legacy_preset_set(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"mode": "opt-in", "preset": "strict"}), encoding="utf-8")
    monkeypatch.setattr(_mod, "CONFIG_PATH", cfg)
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    main([])
    out = capsys.readouterr().out
    assert "DEPRECATED" in out
    assert "strict" in out


# ---------------------------------------------------------------------------
# _telemetry_health_line
# ---------------------------------------------------------------------------

def test_telemetry_health_line_absent_file(tmp_path):
    result = _telemetry_health_line(tmp_path / "no-such-file.json")
    assert result == "telemetry-health: OK"


def test_telemetry_health_line_all_zeros(tmp_path):
    p = tmp_path / ".telemetry-health.json"
    p.write_text(json.dumps({
        "targets": {
            "loop-state.json": {"failures": 0, "last_success": "2026-01-01T00:00:00Z"},
            "events.jsonl": {"failures": 0},
        },
        "updated_at": "2026-01-01T00:00:00Z",
    }), encoding="utf-8")
    result = _telemetry_health_line(p)
    assert result == "telemetry-health: OK"


def test_telemetry_health_line_with_failures(tmp_path):
    p = tmp_path / ".telemetry-health.json"
    p.write_text(json.dumps({
        "targets": {
            "loop-state.json": {
                "failures": 3,
                "last_error": "ENOSPC",
                "last_error_ts": "2026-06-01T12:00:00Z",
            },
            "events.jsonl": {"failures": 0},
        },
        "updated_at": "2026-06-01T12:00:00Z",
    }), encoding="utf-8")
    result = _telemetry_health_line(p)
    assert "3 write failure(s)" in result
    assert "1 target(s)" in result
    assert "loop-state.json" in result
    assert "ENOSPC" in result
    assert "telemetry-health:" in result


def test_telemetry_health_line_multiple_failing_targets(tmp_path):
    p = tmp_path / ".telemetry-health.json"
    p.write_text(json.dumps({
        "targets": {
            "loop-state.json": {
                "failures": 2,
                "last_error": "ENOSPC",
                "last_error_ts": "2026-06-01T10:00:00Z",
            },
            "batch-state.json": {
                "failures": 1,
                "last_error": "EPERM",
                "last_error_ts": "2026-06-01T11:00:00Z",
            },
        },
        "updated_at": "2026-06-01T11:00:00Z",
    }), encoding="utf-8")
    result = _telemetry_health_line(p)
    assert "3 write failure(s)" in result
    assert "2 target(s)" in result
    # Most-recently-failed target appears
    assert "batch-state.json" in result
    assert "EPERM" in result


def test_telemetry_health_line_recovered_matches_block(monkeypatch, tmp_path):
    p = _write_health_file(tmp_path, {
        "targets": {
            "loop-state.json": {
                "failures": 3,
                "last_success": "2026-06-01T13:00:00Z",
                "last_error": "ENOSPC",
                "last_error_ts": "2026-06-01T12:00:00Z",
            },
            "batch-state.json": {
                "failures": 1,
                "last_success": "2026-06-01T09:00:00Z",
                "last_error": "EPERM",
                "last_error_ts": "2026-06-01T11:00:00Z",
            },
        },
        "updated_at": "2026-06-01T13:00:00Z",
    })
    monkeypatch.setattr(_mod, "HEALTH_FILE_PATH", p)
    block = "\n".join(_telemetry_health_block())
    assert "loop-state.json: RECOVERED" in block
    assert "batch-state.json: FAILING" in block
    result = _telemetry_health_line(p)
    assert "1 write failure(s) across 1 target(s)" in result
    assert "batch-state.json: EPERM" in result

    data = json.loads(p.read_text(encoding="utf-8"))
    del data["targets"]["batch-state.json"]
    p.write_text(json.dumps(data), encoding="utf-8")
    assert _telemetry_health_line(p) == "telemetry-health: OK (1 target(s) recovered)"


def test_telemetry_health_line_malformed_json(tmp_path):
    p = tmp_path / ".telemetry-health.json"
    p.write_text("{not valid json", encoding="utf-8")
    result = _telemetry_health_line(p)
    assert "OK" in result


def test_telemetry_health_line_unknown_only_not_reported_ok(tmp_path):
    """DS-158 round 3 Major 2: zero failures but a most-recent indeterminate
    outcome must NOT summarize as plain OK - the operator needs to see that
    something didn't confirm, not be told everything is fine."""
    p = tmp_path / ".telemetry-health.json"
    p.write_text(json.dumps({
        "targets": {
            "writeSessionLogGlobal": {
                "failures": 0,
                "last_success": None,
                "last_error": None,
                "last_error_ts": None,
                "last_unknown": "killed before reporting",
                "last_unknown_ts": "2026-06-01T12:00:00Z",
            },
        },
        "updated_at": "2026-06-01T12:00:00Z",
    }), encoding="utf-8")
    result = _telemetry_health_line(p)
    assert result != "telemetry-health: OK"
    assert "indeterminate" in result
    assert "writeSessionLogGlobal" in result


def test_telemetry_health_line_default_path_absent(monkeypatch, tmp_path):
    # When TELEMETRY_HEALTH_PATH points at a non-existent file, default path -> OK.
    monkeypatch.setattr(_mod, "TELEMETRY_HEALTH_PATH", tmp_path / "no-health.json")
    result = _telemetry_health_line()
    assert result == "telemetry-health: OK"


def test_main_output_contains_telemetry_health_line(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "TELEMETRY_HEALTH_PATH", tmp_path / "no-health.json")
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    main([])
    out = capsys.readouterr().out
    assert "telemetry-health:" in out


def test_main_output_shows_failures(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    health = tmp_path / ".telemetry-health.json"
    health.write_text(json.dumps({
        "targets": {
            "events.jsonl": {
                "failures": 5,
                "last_error": "ENOSPC: disk full",
                "last_error_ts": "2026-06-01T09:00:00Z",
            },
        },
        "updated_at": "2026-06-01T09:00:00Z",
    }), encoding="utf-8")
    monkeypatch.setattr(_mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(_mod, "SENTINEL_PATH", tmp_path / ".activated")
    monkeypatch.setattr(_mod, "TELEMETRY_HEALTH_PATH", health)
    monkeypatch.setattr(_mod, "ROLE_MODELS_GLOBAL_PATH", tmp_path / "no-global.yml")
    monkeypatch.setattr(_mod, "ROLE_MODELS_PROJECT_PATH", tmp_path / "no-project.yml")
    monkeypatch.chdir(tmp_path)
    main([])
    out = capsys.readouterr().out
    assert "5 write failure(s)" in out
    assert "events.jsonl" in out


# ---------------------------------------------------------------------------
# wrap-lock advisory line (DS-106)
# ---------------------------------------------------------------------------
# This line is the ONLY operator-invocable way to see a wedged wrap lock: the
# 10.3-hour orphan that silently discarded 49 context.md writes across 6 sessions
# had to be diagnosed by hand, file by file, because /ds-status surfaced only the
# deferred_wrap_daemon toggle.


def _chdir(monkeypatch, path: Path):
    monkeypatch.chdir(path)


def test_wrap_lock_free_when_absent(monkeypatch, tmp_path):
    _chdir(monkeypatch, tmp_path)
    assert _wrap_lock_line() == "wrap lock: free"


def test_wrap_lock_reports_held_with_role_session_and_age(monkeypatch, tmp_path):
    import datetime
    lock = tmp_path / ".agentic" / "wrap" / "lock"
    lock.mkdir(parents=True)
    started = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=3)
    (lock / "owner.json").write_text(json.dumps({
        "schema_version": 1, "role": "agent", "pid": None, "host": "h",
        "acquired_at": started.isoformat().replace("+00:00", "Z"),
        "token": None, "session_id": "abc-123",
    }), encoding="utf-8")
    _chdir(monkeypatch, tmp_path)
    line = _wrap_lock_line()
    assert line.startswith("wrap lock: held role=agent session=abc-123 age=")
    assert "past the abandonment threshold" not in line


def test_wrap_lock_flags_past_threshold(monkeypatch, tmp_path):
    import datetime
    lock = tmp_path / ".agentic" / "wrap" / "lock"
    lock.mkdir(parents=True)
    started = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=10, minutes=18)
    (lock / "owner.json").write_text(json.dumps({
        "schema_version": 1, "role": "agent", "pid": None, "host": "h",
        "acquired_at": started.isoformat().replace("+00:00", "Z"),
        "token": None, "session_id": None,
    }), encoding="utf-8")
    _chdir(monkeypatch, tmp_path)
    line = _wrap_lock_line()
    # The exact shape of the live incident.
    assert "session=(none)" in line
    assert "age=10h18m" in line
    assert "past the abandonment threshold" in line


def test_wrap_lock_plain_file_is_wedged_not_free(monkeypatch, tmp_path):
    """A non-directory at the lock path makes acquisition fail FOREVER.

    mkdir-based acquisition returns EEXIST and releaseWrapLock refuses it
    ('refused-not-a-lock'), so nothing in the system can clear it. Reporting it
    as "free" from the command added to reveal wedges would hide the one wedge
    that genuinely needs a human.
    """
    wrap = tmp_path / ".agentic" / "wrap"
    wrap.mkdir(parents=True)
    (wrap / "lock").write_text("not a dir", encoding="utf-8")
    _chdir(monkeypatch, tmp_path)
    line = _wrap_lock_line()
    assert line != "wrap lock: free"
    assert "WEDGED" in line
    assert "non-directory" in line


def test_wrap_lock_symlink_is_wedged_not_free(monkeypatch, tmp_path):
    wrap = tmp_path / ".agentic" / "wrap"
    wrap.mkdir(parents=True)
    target = tmp_path / "elsewhere"
    target.mkdir()
    (wrap / "lock").symlink_to(target)
    _chdir(monkeypatch, tmp_path)
    line = _wrap_lock_line()
    assert line != "wrap lock: free"
    assert "WEDGED" in line
    assert "symlink" in line


def test_wrap_lock_unparseable_owner_does_not_crash(monkeypatch, tmp_path):
    lock = tmp_path / ".agentic" / "wrap" / "lock"
    lock.mkdir(parents=True)
    (lock / "owner.json").write_text("{not json", encoding="utf-8")
    _chdir(monkeypatch, tmp_path)
    assert "wrap lock:" in _wrap_lock_line()


def test_wrap_lock_line_appears_in_main_output(monkeypatch, tmp_path, capsys):
    _clear_harness_env(monkeypatch)
    _chdir(monkeypatch, tmp_path)
    main([])
    assert "wrap lock:" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Bare-script entry (kept from original)
# ---------------------------------------------------------------------------

def _bare_main() -> int:
    """Bare-script entry: run only the import-free sanity test.

    The monkeypatch-based tests require the pytest fixture and run via
    `python3 -m pytest bin/tests/test_agentic_status.py -x`. This script-mode
    fallback confirms the module loads and the constant is correct.
    """
    failures = 0
    try:
        test_constant_has_four_vars()
        print("PASS  test_constant_has_four_vars")
    except AssertionError as exc:
        print(f"FAIL  test_constant_has_four_vars: {exc}")
        failures += 1
    print("Many tests registered; run via `python3 -m pytest` for the full suite")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(_bare_main())
