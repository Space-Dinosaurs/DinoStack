#!/usr/bin/env python3
"""
Tests for bin/agentic-team Unit 1 + Unit 2.

Unit 1 - team.yml loader + schema validation (AC1):
  test_invalid_harness_rejected          - unknown harness in roles -> non-zero exit
  test_invalid_default_harness_rejected  - unknown default_harness -> non-zero exit
  test_role_maps_to_harness_model        - valid role entry round-trips through loader
  test_project_team_yml_overrides_global - project file wins on per-key merge

Unit 2 - harness discovery (AC2):
  test_discover_marks_absent_harness     - absent binary -> installed=false
  test_discover_json_shape               - --json payload has required keys
  test_discover_uses_mapped_binary_name  - kimi probes kimi (Kimi Code 2.x), not kimi-cli

Additional coverage:
  test_valid_config_loads_cleanly        - well-formed team.yml parses without error
  test_unknown_role_rejected             - unknown role key -> non-zero exit
  test_missing_files_treated_as_empty   - absent team.yml files -> empty config (ok)
  test_scalar_role_treated_as_harness   - scalar string role value sets harness
  test_dispatch_block_parsed             - dispatch sub-block round-trips
  test_normalize_role_spec_imported      - _role_spec.normalize_role_spec is wired
  test_claude_fable_scores_at_least_claude_opus_for_review_roles - DS-226 round 2:
    claude-fable-5-1 >= claude-opus-4-8 for skeptic and architect in
    _TEAM_CAPABILITY_TABLE

Run with: python3 -m pytest bin/tests/test_agentic_team.py -x
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import textwrap
from pathlib import Path

import pytest
from harness_scope import non_claude

# ---------------------------------------------------------------------------
# Load agentic-team as a module (no .py extension)
# ---------------------------------------------------------------------------
_BIN = Path(__file__).parent.parent
_TEAM_PATH = _BIN / "agentic-team"

_loader = importlib.machinery.SourceFileLoader("agentic_team", str(_TEAM_PATH))
_spec = importlib.util.spec_from_loader("agentic_team", _loader)
if _spec is None:
    raise RuntimeError(f"Cannot build spec for agentic-team from {_TEAM_PATH}")
_mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(_mod)

_load_team_config = _mod._load_team_config
_validate_config = _mod._validate_config
_role_entry = _mod._role_entry
_resolve_role_model = _mod._resolve_role_model
_parse_team_yml = _mod._parse_team_yml
_score_model_for_role = _mod._score_model_for_role
main = _mod.main


@pytest.fixture(autouse=True)
def _kimi_code_2_installed(monkeypatch):
    """In-process dispatch tests see Kimi Code 2.x; version-gate tests override."""
    monkeypatch.setattr(_mod, "_kimi_code_major", lambda: 2)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write(tmp_path: Path, filename: str, content: str) -> Path:
    p = tmp_path / filename
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(content), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# AC1 required tests
# ---------------------------------------------------------------------------

def test_invalid_harness_rejected(tmp_path):
    """Unknown harness in roles -> non-zero exit."""
    team_yml = _write(tmp_path, "team.yml", """
        enabled: true
        roles:
          engineer:
            harness: notaharness
            model: gpt-5
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert errors, "expected at least one error for unknown harness"
    assert any("notaharness" in e for e in errors)


def test_invalid_default_harness_rejected(tmp_path):
    """Unknown default_harness -> non-zero exit, named error."""
    team_yml = _write(tmp_path, "team.yml", """
        enabled: true
        default_harness: badharness
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert errors, "expected error for unknown default_harness"
    assert any("badharness" in e for e in errors)
    assert any("default_harness" in e for e in errors)


def test_role_maps_to_harness_model(tmp_path):
    """Valid role with harness + model round-trips through loader and _role_entry."""
    team_yml = _write(tmp_path, "team.yml", """
        enabled: true
        roles:
          engineer:
            harness: codex
            model: gpt-5.3-codex
            effort: medium
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert not errors, f"unexpected errors: {errors}"
    entry = _role_entry(config["roles"]["engineer"])
    assert entry["harness"] == "codex"
    assert entry["model"] == "gpt-5.3-codex"
    assert entry["effort"] == "medium"


def test_project_team_yml_overrides_global(tmp_path):
    """Project team.yml wins on per-top-level-key merge."""
    global_dir = tmp_path / "global_agentic"
    project_dir = tmp_path / "project_agentic"
    global_dir.mkdir()
    project_dir.mkdir()

    global_yml = global_dir / "team.yml"
    global_yml.write_text(textwrap.dedent("""
        enabled: true
        default_harness: codex
        roles:
          engineer:
            harness: codex
            model: gpt-5.3-codex
    """), encoding="utf-8")

    project_yml = project_dir / "team.yml"
    project_yml.write_text(textwrap.dedent("""
        default_harness: gemini
        roles:
          engineer:
            harness: gemini
            model: gemini-2.5-flash
    """), encoding="utf-8")

    config = _load_team_config(global_path=global_yml, project_path=project_yml)
    # project wins on default_harness
    assert config["default_harness"] == "gemini"
    # project wins on roles block entirely (shallow merge)
    assert config["roles"]["engineer"]["harness"] == "gemini"
    assert config["roles"]["engineer"]["model"] == "gemini-2.5-flash"
    # enabled from global survives (project didn't set it)
    assert config.get("enabled") is True


# ---------------------------------------------------------------------------
# Additional coverage
# ---------------------------------------------------------------------------

def test_valid_config_loads_cleanly(tmp_path):
    """Well-formed team.yml with multiple roles parses without error."""
    team_yml = _write(tmp_path, "team.yml", """
        enabled: true
        default_harness: codex
        roles:
          engineer:
            harness: codex
            model: gpt-5.3-codex
          qa-engineer:
            harness: gemini
            model: gemini-2.5-flash
          skeptic:
            harness: claude
            model: claude-sonnet-4-6
        dispatch:
          timeout_seconds: 1800
          output_format: json
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert not errors, f"unexpected errors: {errors}"
    assert config["enabled"] is True
    assert config["default_harness"] == "codex"
    assert config["dispatch"]["timeout_seconds"] == 1800


def test_unknown_role_rejected(tmp_path):
    """Unknown role key -> error returned."""
    team_yml = _write(tmp_path, "team.yml", """
        roles:
          notarole:
            harness: codex
            model: gpt-5
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert errors, "expected error for unknown role"
    assert any("notarole" in e for e in errors)


def test_missing_files_treated_as_empty(tmp_path):
    """Absent team.yml files produce empty config (no error)."""
    config = _load_team_config(
        global_path=tmp_path / "nonexistent_global.yml",
        project_path=tmp_path / "nonexistent_project.yml",
    )
    assert config == {}
    errors = _validate_config(config)
    assert not errors


def test_scalar_role_treated_as_harness(tmp_path):
    """Scalar string role value is treated as harness name."""
    team_yml = _write(tmp_path, "team.yml", """
        roles:
          engineer: codex
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert not errors, f"unexpected errors: {errors}"
    entry = _role_entry(config["roles"]["engineer"])
    assert entry["harness"] == "codex"


def test_dispatch_block_parsed(tmp_path):
    """dispatch sub-block round-trips correctly."""
    team_yml = _write(tmp_path, "team.yml", """
        dispatch:
          timeout_seconds: 900
          output_format: json
    """)
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    assert config["dispatch"]["timeout_seconds"] == 900
    assert config["dispatch"]["output_format"] == "json"


def test_normalize_role_spec_imported():
    """normalize_role_spec is available and wired from _role_spec."""
    nrs = _mod.normalize_role_spec
    assert nrs("opus") == {"model": "opus"}
    assert nrs({"model": "sonnet", "effort": "high"}) == {"model": "sonnet", "effort": "high"}
    assert nrs(None) == {}
    assert nrs("") == {}


def test_main_exits_nonzero_on_bad_harness(tmp_path):
    """main() returns non-zero when config has invalid harness."""
    project_yml = _write(tmp_path, "team.yml", """
        roles:
          engineer:
            harness: BADHARNESS
            model: x
    """)
    rc = main([
        "--project-config", str(project_yml),
        "--global-config", str(tmp_path / "absent.yml"),
        "discover",
    ])
    assert rc != 0


def test_yaml_parser_handles_4space_indent_and_special_chars(tmp_path):
    """MAJOR regression: pyyaml loader must accept 4-space-indented team.yml
    and must NOT corrupt model values containing ':' or ' #'."""
    # 4-space indented (valid YAML, rejected by old hand-rolled parser)
    team_yml = _write(tmp_path, "team.yml", """\
enabled: true
default_harness: codex
roles:
    engineer:
        harness: codex
        model: gpt-5.3-codex
    skeptic:
        harness: claude
        model: claude-sonnet-4-6
""")
    config = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml)
    errors = _validate_config(config, source=str(team_yml))
    assert not errors, f"4-space indent must be accepted, got errors: {errors}"
    assert config["roles"]["engineer"]["model"] == "gpt-5.3-codex"

    # Model value containing ':' must not be truncated
    team_yml2 = _write(tmp_path, "team_colon.yml", """\
roles:
  engineer:
    harness: codex
    model: "namespace:gpt-5"
""")
    config2 = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml2)
    # model value must survive intact (old parser truncated at ':')
    assert config2["roles"]["engineer"]["model"] == "namespace:gpt-5", (
        f"colon in model value was corrupted: {config2['roles']['engineer'].get('model')!r}"
    )

    # Model value containing ' #' must not be truncated
    team_yml3 = _write(tmp_path, "team_hash.yml", """\
roles:
  engineer:
    harness: codex
    model: "gpt-5 #fast"
""")
    config3 = _load_team_config(global_path=Path("/dev/null"), project_path=team_yml3)
    assert config3["roles"]["engineer"]["model"] == "gpt-5 #fast", (
        f"hash in model value was corrupted: {config3['roles']['engineer'].get('model')!r}"
    )


def test_main_exits_nonzero_on_bad_default_harness(tmp_path):
    """main() returns non-zero when default_harness is invalid."""
    project_yml = _write(tmp_path, "team.yml", """
        default_harness: BADONE
    """)
    rc = main([
        "--project-config", str(project_yml),
        "--global-config", str(tmp_path / "absent.yml"),
        "discover",
    ])
    assert rc != 0


# ---------------------------------------------------------------------------
# Unit 2 - AC2: harness discovery
# ---------------------------------------------------------------------------

# Import discover internals
_discover_harnesses = _mod._discover_harnesses
_probe_binary_installed = _mod._probe_binary_installed
HARNESS_BINARY = _mod.HARNESS_BINARY
KNOWN_HARNESSES = _mod.KNOWN_HARNESSES


def test_discover_marks_absent_harness(monkeypatch):
    """Monkeypatching shutil.which to None marks harness as installed=false.

    AC2 regression: absent binary -> installed=false, exit 0 overall.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    import shutil as _shutil

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)
    # Make every binary appear absent
    monkeypatch.setattr(_shutil, "which", lambda _b: None)
    payload = _discover_harnesses()

    for harness in KNOWN_HARNESSES:
        assert harness in payload, f"harness {harness!r} missing from discover output"
        assert payload[harness]["installed"] is False, (
            f"harness {harness!r} should be absent but got installed=True"
        )
        assert payload[harness]["models"] == [], (
            f"absent harness {harness!r} should have models=[]"
        )


def test_discover_json_shape(monkeypatch):
    """--json payload contains required top-level keys for every harness.

    AC2 regression: json shape must include installed, models,
    invocation_family, native_subagent_disable_flag.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    import shutil as _shutil

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)
    monkeypatch.setattr(_shutil, "which", lambda _b: None)
    payload = _discover_harnesses()

    required_keys = {
        "installed",
        "models",
        "invocation_family",
        "native_subagent_disable_flag",
    }
    for harness, info in payload.items():
        missing = required_keys - info.keys()
        assert not missing, (
            f"harness {harness!r} payload missing keys: {missing}"
        )
        assert isinstance(info["installed"], bool)
        assert isinstance(info["models"], list)
        assert isinstance(info["invocation_family"], str)
        # native_subagent_disable_flag may be None or str
        assert info["native_subagent_disable_flag"] is None or isinstance(
            info["native_subagent_disable_flag"], str
        )


def test_discover_uses_mapped_binary_name(monkeypatch):
    """discover probes kimi (Kimi Code 2.x), not the legacy kimi-cli.

    AC2 regression: the binary-name map is the only hardcoded per-harness
    fact; kimi -> kimi must be honoured.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    probed: list[str] = []

    import shutil as _shutil

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    def fake_which(binary: str) -> str | None:
        probed.append(binary)
        return None  # report all absent; we only care what was probed

    monkeypatch.setattr(_shutil, "which", fake_which)
    _discover_harnesses()

    assert "kimi" in probed, (
        f"expected kimi to be probed but got: {probed}"
    )
    assert "kimi-cli" not in probed, (
        f"legacy kimi-cli should NOT be probed; got: {probed}"
    )


def test_discover_installed_harness_has_version_field(monkeypatch):
    """When a harness is installed, the version key is present (may be None).

    Installed but --version failing -> version=None is acceptable.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    import shutil as _shutil
    import subprocess as _subprocess

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    # Make 'codex' appear installed, all others absent
    def fake_which(binary: str) -> str | None:
        return "/usr/local/bin/codex" if binary == "codex" else None

    # Make --version call fail (simulate no --version support)
    def fake_run(*args, **kwargs):  # type: ignore[override]
        class _Result:
            stdout = ""
            returncode = 1
        return _Result()

    monkeypatch.setattr(_shutil, "which", fake_which)
    monkeypatch.setattr(_subprocess, "run", fake_run)

    payload = _discover_harnesses()
    assert payload["codex"]["installed"] is True
    assert "version" in payload["codex"]  # key must be present even if None


def test_discover_omp_models_populated_from_canned_json(monkeypatch):
    """omp models probe: canned `omp models ls --json` stdout -> models list
    populated with id/selector strings; discover still succeeds."""
    import shutil as _shutil
    import subprocess as _subprocess

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    def fake_which(binary: str) -> str | None:
        return "/usr/local/bin/omp" if binary == "omp" else None

    def fake_run(argv, **kwargs):  # type: ignore[override]
        class _Result:
            pass
        r = _Result()
        if argv[1:] == ["models", "ls", "--json"]:
            r.stdout = json.dumps({"models": [{"id": "minimax/MiniMax-M3"}, {"selector": "kimi/kimi-k2.7"}]})
            r.stderr = "extension load warning: ignored\n"
        else:
            r.stdout = "omp 16.2.6\n"
            r.stderr = ""
        r.returncode = 0
        return r

    monkeypatch.setattr(_shutil, "which", fake_which)
    monkeypatch.setattr(_subprocess, "run", fake_run)

    payload = _discover_harnesses()
    assert payload["omp"]["installed"] is True
    assert payload["omp"]["models"] == ["minimax/MiniMax-M3", "kimi/kimi-k2.7"]


def test_discover_omp_models_probe_exception_yields_empty_list(monkeypatch):
    """omp models probe raising (e.g. timeout, bad JSON) -> models=[];
    discover as a whole still succeeds (does not raise)."""
    import shutil as _shutil
    import subprocess as _subprocess

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    def fake_which(binary: str) -> str | None:
        return "/usr/local/bin/omp" if binary == "omp" else None

    def fake_run(argv, **kwargs):  # type: ignore[override]
        if argv[1:] == ["models", "ls", "--json"]:
            raise _subprocess.TimeoutExpired(cmd=argv, timeout=10)
        class _Result:
            stdout = "omp 16.2.6\n"
            stderr = ""
            returncode = 0
        return _Result()

    monkeypatch.setattr(_shutil, "which", fake_which)
    monkeypatch.setattr(_subprocess, "run", fake_run)

    payload = _discover_harnesses()
    assert payload["omp"]["installed"] is True
    assert payload["omp"]["models"] == []


def test_discover_cursor_agent_models_populated_from_canned_json(monkeypatch):
    """cursor-agent models probe: canned `cursor-agent --list-models` stdout
    (newline-separated model ids) -> models list populated; discover still
    succeeds."""
    import shutil as _shutil
    import subprocess as _subprocess

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    def fake_which(binary: str) -> str | None:
        return "/usr/local/bin/cursor-agent" if binary == "cursor-agent" else None

    def fake_run(argv, **kwargs):  # type: ignore[override]
        class _Result:
            pass
        r = _Result()
        if argv[1:] == ["--list-models"]:
            r.stdout = "gpt-5.4\ncomposer-2\n"
            r.stderr = ""
        else:
            r.stdout = "cursor-agent 2026.6.1\n"
            r.stderr = ""
        r.returncode = 0
        return r

    monkeypatch.setattr(_shutil, "which", fake_which)
    monkeypatch.setattr(_subprocess, "run", fake_run)

    payload = _discover_harnesses()
    assert payload["cursor-agent"]["installed"] is True
    assert payload["cursor-agent"]["models"] == ["gpt-5.4", "composer-2"]


def test_discover_cursor_agent_models_probe_exception_yields_empty_list(monkeypatch):
    """cursor-agent models probe raising (e.g. timeout) -> models=[];
    discover as a whole still succeeds (does not raise)."""
    import shutil as _shutil
    import subprocess as _subprocess

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)

    def fake_which(binary: str) -> str | None:
        return "/usr/local/bin/cursor-agent" if binary == "cursor-agent" else None

    def fake_run(argv, **kwargs):  # type: ignore[override]
        if argv[1:] == ["--list-models"]:
            raise _subprocess.TimeoutExpired(cmd=argv, timeout=10)
        class _Result:
            stdout = "cursor-agent 2026.6.1\n"
            stderr = ""
            returncode = 0
        return _Result()

    monkeypatch.setattr(_shutil, "which", fake_which)
    monkeypatch.setattr(_subprocess, "run", fake_run)

    payload = _discover_harnesses()
    assert payload["cursor-agent"]["installed"] is True
    assert payload["cursor-agent"]["models"] == []


def test_discover_exit_zero_when_all_absent(monkeypatch, tmp_path):
    """main() returns 0 from discover even when every harness is absent.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    import shutil as _shutil

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)
    monkeypatch.setattr(_shutil, "which", lambda _b: None)

    rc = main([
        "--global-config", str(tmp_path / "absent.yml"),
        "--project-config", str(tmp_path / "absent2.yml"),
        "discover",
    ])
    assert rc == 0, f"discover should exit 0 when all harnesses absent, got {rc}"


def test_discover_json_flag_produces_valid_json(monkeypatch, tmp_path, capsys):
    """discover --json produces valid JSON parseable output.
    Hermetic: env vars cleared; models=[] always (static, no probe).
    """
    import shutil as _shutil

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("KIMI_BASE_URL", raising=False)
    monkeypatch.setattr(_shutil, "which", lambda _b: None)

    rc = main([
        "--global-config", str(tmp_path / "absent.yml"),
        "--project-config", str(tmp_path / "absent2.yml"),
        "discover",
        "--json",
    ])
    assert rc == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert isinstance(parsed, dict)
    # Every known harness must appear
    for h in KNOWN_HARNESSES:
        assert h in parsed, f"harness {h!r} missing from JSON output"


def test_discover_binary_map_coverage():
    """HARNESS_BINARY covers every KNOWN_HARNESS entry."""
    missing = KNOWN_HARNESSES - HARNESS_BINARY.keys()
    assert not missing, (
        f"HARNESS_BINARY is missing entries for: {missing}. "
        "Add a binary-name mapping for each new harness."
    )


# ===========================================================================
# Unit 3 - dispatch / status / collect (AC3 + AC5 worker-side + AC8)
# ===========================================================================
#
# All dispatch tests use a FAKE-EXEC shim: a tiny shell script placed on a
# temp PATH entry that records argv and writes a known payload to stdout
# without calling any real CLI or network.
# ===========================================================================

import os as _os
import stat as _stat
import subprocess as _subprocess_mod
import textwrap as _textwrap
import threading as _threading

# Pull Unit 3 symbols from the already-loaded module.
_build_worker_argv = _mod._build_worker_argv
_build_shim_dir = _mod._build_shim_dir
_collect_output = _mod._collect_output
_run_status = _mod._run_status
_make_run_id = _mod._make_run_id
_LEAF_WORKER_CLAUSE = _mod._LEAF_WORKER_CLAUSE
HARNESS_BINARY = _mod.HARNESS_BINARY
_SKILL_ARTIFACT_BY_HARNESS = _mod._SKILL_ARTIFACT_BY_HARNESS
_ALLOW_NO_METHODOLOGY_ENV = _mod._ALLOW_NO_METHODOLOGY_ENV
_resolve_skill_artifact = _mod._resolve_skill_artifact
KNOWN_HARNESSES = _mod.KNOWN_HARNESSES
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _make_argv_recording_exec(tmp_path: Path, binary_name: str, argv_out: Path) -> Path:
    """Fake binary that appends its full argv (one arg per line) to *argv_out*.

    Lets an end-to-end dispatch assert exactly which flags the worker binary
    was invoked with (e.g. that --model <team.yml value> was forwarded).
    """
    bin_dir = tmp_path / f"rec_bin_{binary_name}"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / binary_name
    out = _subprocess_mod.list2cmdline([str(argv_out)])
    lines = [
        "#!/bin/sh",
        'if [ "$1" = "--version" ]; then echo 2.5.0; exit 0; fi',
        f'for a in "$@"; do printf \'%s\\n\' "$a" >> ' + out + ";done",
        "exit 0",
    ]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
    return bin_dir


def _make_argv_capturing_exec(tmp_path: Path, binary_name: str, argv_out: Path) -> Path:
    """Fake binary that NUL-delimits its own argv[1:] into *argv_out*.

    Unlike _make_argv_recording_exec (one-arg-per-line), this survives an
    arg containing embedded newlines - the augmented brief always does,
    since the leaf-worker clause and the methodology pointer sentence are
    each terminated with "\\n\\n".
    """
    bin_dir = tmp_path / f"nul_bin_{binary_name}"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / binary_name
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print('2.5.0')\n"
        "    sys.exit(0)\n"
        f"with open({str(argv_out)!r}, 'wb') as fh:\n"
        "    fh.write(b'\\x00'.join(\n"
        "        a.encode('utf-8', 'surrogateescape') for a in sys.argv[1:]\n"
        "    ))\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
    return bin_dir


def _read_captured_argv(argv_out: Path) -> list[str]:
    """Read back argv captured by _make_argv_capturing_exec."""
    raw = argv_out.read_bytes()
    if not raw:
        return []
    return [
        part.decode("utf-8", "surrogateescape")
        for part in raw.split(b"\x00")
    ]


def _make_fake_exec(tmp_path: Path, binary_name: str, stdout_payload: str) -> Path:
    """Write a tiny fake binary that echoes *stdout_payload* and exits 0.

    Returns the directory containing the fake binary (suitable for PATH prepend).
    """
    bin_dir = tmp_path / f"fake_bin_{binary_name}"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / binary_name
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo 2.5.0; exit 0; fi\n'
        f'printf "%s" {_subprocess_mod.list2cmdline([stdout_payload])}\n'
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
    return bin_dir


def _make_brief_file(tmp_path: Path, content: str = "Do something.") -> Path:
    f = tmp_path / "brief.md"
    f.write_text(content, encoding="utf-8")
    return f


# ---------------------------------------------------------------------------
# AC3 + AC8: argv construction (no live CLIs)
# ---------------------------------------------------------------------------

def test_dispatch_builds_codex_argv():
    """codex argv includes 'exec', '--json', '--sandbox', 'read-only'."""
    argv = _build_worker_argv("codex", "test brief")
    assert argv[0] == HARNESS_BINARY["codex"]
    assert "exec" in argv
    assert "--json" in argv
    assert "--sandbox" in argv
    assert "read-only" in argv
    assert "--skip-git-repo-check" in argv


def test_dispatch_builds_gemini_argv():
    """gemini argv includes '-p' and '--output-format', 'json'."""
    argv = _build_worker_argv("gemini", "test brief")
    assert argv[0] == HARNESS_BINARY["gemini"]
    assert "-p" in argv
    assert "--output-format" in argv
    assert "json" in argv


def test_dispatch_builds_cursor_argv():
    """cursor-agent argv includes '-p', '--force', '--output-format', 'json'.

    The < /dev/null redirection is handled by Popen stdin=DEVNULL in dispatch,
    not in the argv list; we verify the flag set is correct here.
    """
    argv = _build_worker_argv("cursor-agent", "test brief")
    assert argv[0] == HARNESS_BINARY["cursor-agent"]
    assert "-p" in argv
    assert "--force" in argv
    assert "--output-format" in argv
    assert "json" in argv


def test_dispatch_builds_cursor_agent_argv():
    """cursor-agent argv non-model flags: '--force' and '--output-format json'
    per the existing pre-PR pattern (named to match the harness label
    exactly, alongside test_dispatch_builds_cursor_argv above)."""
    argv = _build_worker_argv("cursor-agent", "test brief")
    assert argv[0] == HARNESS_BINARY["cursor-agent"]
    assert "--force" in argv
    assert "--output-format" in argv
    assert "json" in argv


def test_dispatch_builds_claude_argv():
    """claude worker argv includes '-p' and '--output-format', 'json'."""
    argv = _build_worker_argv("claude", "test brief")
    assert argv[0] == HARNESS_BINARY["claude"]
    assert "-p" in argv
    assert "--output-format" in argv
    assert "json" in argv


def test_dispatch_builds_kimi_argv():
    """kimi argv is Kimi Code 2.x print mode with stream-json output."""
    argv = _build_worker_argv("kimi", "test brief")
    assert argv == ["kimi", "-p", "test brief", "--output-format", "stream-json"]


def test_dispatch_builds_pi_argv():
    """pi argv is -p '<brief>' (default text mode)."""
    argv = _build_worker_argv("pi", "test brief")
    assert argv[0] == HARNESS_BINARY["pi"]
    assert "-p" in argv
    assert "test brief" in argv


def test_dispatch_builds_omp_argv():
    """omp argv is -p '<brief>' (default text mode, not json)."""
    argv = _build_worker_argv("omp", "test brief")
    assert argv[0] == HARNESS_BINARY["omp"]
    assert "-p" in argv
    assert "test brief" in argv
    assert "--mode" not in argv


# ---------------------------------------------------------------------------
# Section A: --model flag forwarded for all 7 harnesses, after positional brief
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "harness,expected_flag",
    [
        ("codex", "-m"),
        ("gemini", "-m"),
        ("claude", "--model"),
        ("cursor-agent", "--model"),
        ("kimi", "-m"),
        ("pi", "--model"),
        ("omp", "--model"),
    ],
)
def test_dispatch_model_flag_forwarded_for_all_harnesses(harness, expected_flag):
    """--model is forwarded for every KNOWN_HARNESSES entry, using the
    harness's own flag spelling, appended AFTER the positional brief."""
    argv = _build_worker_argv(harness, "test brief", model="some-model")
    assert expected_flag in argv
    flag_idx = argv.index(expected_flag)
    assert argv[flag_idx + 1] == "some-model"
    brief_idx = argv.index("test brief")
    assert flag_idx > brief_idx, "model flag must come after positional brief"


def test_dispatch_no_model_flag_when_model_absent():
    """When model is None, no model flag appears in any harness argv."""
    for harness in KNOWN_HARNESSES:
        argv = _build_worker_argv(harness, "test brief")
        assert "--model" not in argv
        assert "-m" not in argv


# ---------------------------------------------------------------------------
# AC5: PATH guardrail shims
# ---------------------------------------------------------------------------

def test_dispatch_path_guardrail_shims_git(tmp_path):
    """Shim dir contains a 'git' shim that is executable."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    shim_dir = _build_shim_dir(run_dir, exempt_binary="codex")
    git_shim = shim_dir / "git"
    assert git_shim.exists(), "git shim must be present"
    assert git_shim.stat().st_mode & _stat.S_IEXEC, "git shim must be executable"


def test_git_shim_exits_nonzero_and_logs(tmp_path):
    """Running the git shim exits non-zero and writes to violations.log."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    shim_dir = _build_shim_dir(run_dir, exempt_binary="codex")
    git_shim = shim_dir / "git"

    result = _subprocess_mod.run(
        [str(git_shim), "status"],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, "git shim must exit non-zero"

    violations_log = run_dir / "violations.log"
    assert violations_log.exists(), "violations.log must be created on shim invocation"
    log_text = violations_log.read_text(encoding="utf-8")
    assert "git" in log_text, "violations.log must mention the blocked binary"


def test_shim_exempt_binary_absent(tmp_path):
    """The exempt binary (the worker's own CLI) is NOT shimmed."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    shim_dir = _build_shim_dir(run_dir, exempt_binary="codex")
    codex_shim = shim_dir / "codex"
    assert not codex_shim.exists(), (
        "exempt binary must not have a blocking shim"
    )


# ---------------------------------------------------------------------------
# AC5: workdir isolation
# ---------------------------------------------------------------------------

def _dispatch_via_subprocess(
    tmp_path: Path,
    workdir: Path,
    fake_bin_dir: Path,
    brief_file: Path,
    harness: str = "codex",
    role: str = "engineer",
    env_overrides: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run dispatch as a subprocess with fake_bin_dir prepended to PATH.

    Returns (returncode, stdout, stderr) as three separate values - a
    scenario needing stderr while a run-id is on stdout can't read either
    correctly from a single merged string.
    """
    import sys as _sys
    env_patch = dict(_os.environ)
    env_patch["PATH"] = str(fake_bin_dir) + _os.pathsep + env_patch.get("PATH", "")
    if env_overrides:
        env_patch.update(env_overrides)
    agentic_team_path = str(_BIN / "agentic-team")
    result = _subprocess_mod.run(
        [_sys.executable, agentic_team_path,
         "dispatch",
         "--harness", harness,
         "--role", role,
         "--brief", str(brief_file),
         "--workdir", str(workdir)],
        capture_output=True,
        text=True,
        env=env_patch,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def _wait_for_stdout(run_dir: Path, timeout: float = 5.0) -> None:
    """Poll until run_dir/stdout exists and is non-empty (or timeout)."""
    import time as _time
    deadline = _time.monotonic() + timeout
    while not (run_dir / "stdout").exists() or (run_dir / "stdout").stat().st_size == 0:
        if _time.monotonic() > deadline:
            break
        _time.sleep(0.05)


def _wait_for_exit_file(run_dir: Path, timeout: float = 5.0) -> None:
    """Poll until run_dir/exit exists (or timeout)."""
    import time as _time
    deadline = _time.monotonic() + timeout
    while not (run_dir / "exit").exists():
        if _time.monotonic() > deadline:
            break
        _time.sleep(0.05)


def test_worker_workdir_isolated_from_repo(tmp_path):
    """dispatch runs worker with cwd = --workdir, not the repo root.

    Uses a fake-exec shim that writes its cwd to stdout, then verifies
    the collected output matches tmp_path, not the repo root.
    """
    workdir = tmp_path / "worker_wd"
    workdir.mkdir()

    # Fake 'codex' binary that writes its own cwd to stdout as plain text.
    fake_bin_dir = tmp_path / "fake_bin"
    fake_bin_dir.mkdir()
    fake_codex = fake_bin_dir / "codex"
    fake_codex.write_text(
        "#!/bin/sh\n"
        'printf "%s" "$(pwd)"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

    brief_file = _make_brief_file(tmp_path)

    rc, run_id, _stderr = _dispatch_via_subprocess(tmp_path, workdir, fake_bin_dir, brief_file)
    assert rc == 0, f"dispatch failed: {run_id}"
    assert run_id, "dispatch must print a run-id"

    run_dir = workdir / ".agentic" / "teamrun" / run_id
    _wait_for_stdout(run_dir)

    stdout_text = (run_dir / "stdout").read_text(encoding="utf-8", errors="replace")
    # The cwd recorded by the fake codex must match workdir, not the repo root.
    assert str(workdir) in stdout_text, (
        f"worker cwd must be workdir {workdir}, got: {stdout_text!r}"
    )


# ---------------------------------------------------------------------------
# AC5: leaf-worker clause in brief
# ---------------------------------------------------------------------------

def test_worker_brief_contains_leaf_clause(tmp_path):
    """The brief passed to the worker is prepended with the leaf-worker clause.

    We verify that _LEAF_WORKER_CLAUSE text appears in the augmented brief
    that dispatch writes (by inspecting what the fake worker receives).
    """
    workdir = tmp_path / "worker_wd"
    workdir.mkdir()

    # Fake codex: argv is: codex exec <brief_text> --json ...
    # $2 is the brief text (1-indexed shell positional).
    fake_bin_dir = tmp_path / "fake_bin"
    fake_bin_dir.mkdir()
    fake_codex = fake_bin_dir / "codex"
    fake_codex.write_text(
        "#!/bin/sh\n"
        'printf "%s" "$2"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

    original_brief = "Do the task."
    brief_file = _make_brief_file(tmp_path, original_brief)

    rc, run_id, _stderr = _dispatch_via_subprocess(tmp_path, workdir, fake_bin_dir, brief_file)
    assert rc == 0, f"dispatch failed: {run_id}"

    run_dir = workdir / ".agentic" / "teamrun" / run_id
    _wait_for_stdout(run_dir)

    stdout_text = (run_dir / "stdout").read_text(encoding="utf-8", errors="replace")
    # The leaf-worker clause keywords must appear in what the worker received.
    assert "leaf worker" in stdout_text, (
        f"leaf-worker clause must appear in brief sent to worker, got: {stdout_text!r}"
    )
    assert "do not spawn sub-agents" in stdout_text, (
        "leaf-worker clause must include 'do not spawn sub-agents'"
    )


# ---------------------------------------------------------------------------
# Methodology-delivery for headless gemini/kimi workers (file-in-run-dir)
# ---------------------------------------------------------------------------

def test_methodology_file_delivered_gemini_and_kimi(tmp_path):
    """(a) project-local artifact is copied byte-for-byte into the run dir;
    the pointer names the correct relative path; leaf clause + pointer
    precede the original brief - via captured argv ordering, not substring.
    """
    for harness in ("gemini", "kimi"):
        skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
        workdir = tmp_path / f"wd_{harness}"
        artifact_dir = workdir / skill_dir / "skills" / "dinostack"
        artifact_dir.mkdir(parents=True)
        fixture_bytes = f"FIXTURE-{harness}-CONTENT\n".encode("utf-8") * 5
        artifact_path = artifact_dir / artifact_name
        artifact_path.write_bytes(fixture_bytes)

        binary_name = HARNESS_BINARY[harness]
        argv_out = tmp_path / f"argv_{harness}.bin"
        fake_bin_dir = _make_argv_capturing_exec(tmp_path, binary_name, argv_out)

        original_brief = f"Do the {harness} task."
        brief_file = _make_brief_file(tmp_path, original_brief)

        rc, run_id, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
        )
        assert rc == 0, f"[{harness}] dispatch failed: {stderr}"

        run_dir = workdir / ".agentic" / "teamrun" / run_id
        dest = run_dir / artifact_name
        assert dest.is_file(), f"[{harness}] artifact must be copied into run dir"
        assert dest.read_bytes() == fixture_bytes, (
            f"[{harness}] copied artifact must be byte-identical to the source"
        )

        captured = _read_captured_argv(argv_out)
        matches = [a for a in captured if a.startswith(_LEAF_WORKER_CLAUSE)]
        assert len(matches) == 1, (
            f"[{harness}] expected exactly one argv element carrying the "
            f"augmented brief, got {len(matches)}: {captured!r}"
        )
        augmented = matches[0]

        expected_rel = str(dest.relative_to(workdir))
        pointer_marker = f"read the file `{expected_rel}`"
        idx_leaf = augmented.index(_LEAF_WORKER_CLAUSE)
        idx_pointer = augmented.index(pointer_marker)
        idx_brief = augmented.index(original_brief)
        assert idx_leaf == 0, f"[{harness}] leaf clause must come first"
        assert idx_leaf < idx_pointer < idx_brief, (
            f"[{harness}] expected order leaf-clause < pointer < brief, "
            f"got indices {idx_leaf}, {idx_pointer}, {idx_brief}"
        )


def test_methodology_absent_refuses_dispatch(tmp_path):
    """(b) no candidate at either base -> exit 2, no run dir, absent-specific stderr."""
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    for harness in ("gemini", "kimi"):
        workdir = tmp_path / f"wd_absent_{harness}"
        workdir.mkdir()
        binary_name = HARNESS_BINARY[harness]
        fake_bin_dir = _make_fake_exec(tmp_path, binary_name, "should not run")
        brief_file = _make_brief_file(tmp_path)

        rc, _stdout, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
            env_overrides={"HOME": str(empty_home)},
        )
        assert rc == 2, f"[{harness}] absent artifact must refuse (exit 2)"
        assert not (workdir / ".agentic").exists(), (
            f"[{harness}] no run directory may be left behind on refusal"
        )
        artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness][1]
        assert f"no {artifact_name} at" in stderr, (
            f"[{harness}] stderr must be the absent-specific message, got: {stderr!r}"
        )


def test_methodology_unreadable_refuses_dispatch(tmp_path):
    """(c) project-local candidate exists but is unreadable (mode 0) -> exit 2,
    no run dir, a stderr string DISTINCT from the absent case, no fallthrough
    to a global candidate even if one is present.
    """
    if hasattr(_os, "geteuid") and _os.geteuid() == 0:
        pytest.skip("root bypasses file-mode permission checks")

    for harness in ("gemini", "kimi"):
        skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
        workdir = tmp_path / f"wd_unreadable_{harness}"
        artifact_dir = workdir / skill_dir / "skills" / "dinostack"
        artifact_dir.mkdir(parents=True)
        artifact_path = artifact_dir / artifact_name
        artifact_path.write_bytes(b"unreadable fixture\n")
        artifact_path.chmod(0)

        binary_name = HARNESS_BINARY[harness]
        fake_bin_dir = _make_fake_exec(tmp_path, binary_name, "should not run")
        brief_file = _make_brief_file(tmp_path)

        try:
            rc, _stdout, stderr = _dispatch_via_subprocess(
                tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
            )
            assert rc == 2, f"[{harness}] unreadable artifact must refuse (exit 2)"
            assert not (workdir / ".agentic").exists(), (
                f"[{harness}] no run directory may be left behind on refusal"
            )
            assert "could not be read" in stderr, (
                f"[{harness}] stderr must be the unreadable-specific message, got: {stderr!r}"
            )
            assert f"no {artifact_name} at" not in stderr, (
                f"[{harness}] unreadable stderr must not read as the absent-case message"
            )
        finally:
            artifact_path.chmod(0o644)


def test_methodology_empty_refuses_dispatch(tmp_path):
    """(c2) project-local candidate exists, is readable, but is zero bytes ->
    exit 2, no run dir, a stderr string DISTINCT from both the absent and
    the unreadable cases, no fallthrough to a global candidate even if one
    is present.

    Zero-byte artifacts are the documented failure mode of this repo's own
    adapter build scripts (a `{ ... } > "$dst"` redirect truncates the
    destination before the generator writes anything; an aborted build
    leaves exactly this state on disk) - a 1-byte read-probe that merely
    avoids raising OSError cannot see it, since read(1) on an empty file
    returns b"" without raising.
    """
    for harness in ("gemini", "kimi"):
        skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
        workdir = tmp_path / f"wd_empty_{harness}"
        artifact_dir = workdir / skill_dir / "skills" / "dinostack"
        artifact_dir.mkdir(parents=True)
        artifact_path = artifact_dir / artifact_name
        artifact_path.write_bytes(b"")

        # A global candidate is present and readable, to prove the "empty"
        # status genuinely does not fall through to it (rather than merely
        # having nothing to fall through to).
        fake_home = tmp_path / f"fake_home_empty_{harness}"
        global_dir = fake_home / skill_dir / "skills" / "dinostack"
        global_dir.mkdir(parents=True)
        (global_dir / artifact_name).write_bytes(
            f"GLOBAL-FIXTURE-{harness}\n".encode("utf-8")
        )

        binary_name = HARNESS_BINARY[harness]
        fake_bin_dir = _make_fake_exec(tmp_path, binary_name, "should not run")
        brief_file = _make_brief_file(tmp_path)

        rc, _stdout, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
            env_overrides={"HOME": str(fake_home)},
        )
        assert rc == 2, f"[{harness}] empty artifact must refuse (exit 2)"
        assert not (workdir / ".agentic").exists(), (
            f"[{harness}] no run directory may be left behind on refusal"
        )
        assert "is empty (0 bytes)" in stderr, (
            f"[{harness}] stderr must be the empty-specific message, got: {stderr!r}"
        )
        assert "could not be read" not in stderr, (
            f"[{harness}] empty stderr must not read as the unreadable-case message"
        )
        assert f"no {artifact_name} at" not in stderr, (
            f"[{harness}] empty stderr must not read as the absent-case message"
        )


def test_methodology_global_fallback_used_when_project_local_absent(tmp_path):
    """(d) no project-local candidate; a global ($HOME) candidate resolves and is used."""
    for harness in ("gemini", "kimi"):
        skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
        fake_home = tmp_path / f"fake_home_{harness}"
        global_dir = fake_home / skill_dir / "skills" / "dinostack"
        global_dir.mkdir(parents=True)
        fixture_bytes = f"GLOBAL-FIXTURE-{harness}\n".encode("utf-8")
        (global_dir / artifact_name).write_bytes(fixture_bytes)

        workdir = tmp_path / f"wd_global_{harness}"
        workdir.mkdir()
        binary_name = HARNESS_BINARY[harness]
        fake_bin_dir = _make_fake_exec(tmp_path, binary_name, "ok")
        brief_file = _make_brief_file(tmp_path)

        rc, run_id, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
            env_overrides={"HOME": str(fake_home)},
        )
        assert rc == 0, f"[{harness}] global fallback must succeed: {stderr}"
        run_dir = workdir / ".agentic" / "teamrun" / run_id
        dest = run_dir / artifact_name
        assert dest.read_bytes() == fixture_bytes, (
            f"[{harness}] copied artifact must come from the global candidate"
        )


def test_methodology_allow_no_methodology_override(tmp_path):
    """(e) AGENTIC_TEAM_ALLOW_NO_METHODOLOGY=1 with an absent artifact dispatches
    anyway (exit 0), prints a WARNING to stderr, and sends no pointer sentence.
    """
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    harness = "gemini"
    binary_name = HARNESS_BINARY[harness]
    argv_out = tmp_path / "argv_allow.bin"
    fake_bin_dir = _make_argv_capturing_exec(tmp_path, binary_name, argv_out)

    workdir = tmp_path / "wd_allow"
    workdir.mkdir()
    original_brief = "Do the task with no methodology."
    brief_file = _make_brief_file(tmp_path, original_brief)

    rc, _run_id, stderr = _dispatch_via_subprocess(
        tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
        env_overrides={"HOME": str(empty_home), _ALLOW_NO_METHODOLOGY_ENV: "1"},
    )
    assert rc == 0, f"dispatch must succeed with the override set: {stderr}"
    assert "WARNING" in stderr, "override path must print a WARNING to stderr"

    captured = _read_captured_argv(argv_out)
    matches = [a for a in captured if a.startswith(_LEAF_WORKER_CLAUSE)]
    assert len(matches) == 1
    expected = _LEAF_WORKER_CLAUSE + original_brief
    assert matches[0] == expected, (
        "with no artifact resolved, the brief must be leaf-clause + original "
        "brief only - no pointer sentence"
    )


def test_methodology_copy_failure_cleans_up_run_dir(tmp_path, monkeypatch, capsys):
    """(f) a copy-time OSError leaves no run directory behind."""
    import argparse as _argparse

    harness = "gemini"
    skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
    workdir = tmp_path / "wd_copyfail"
    artifact_dir = workdir / skill_dir / "skills" / "dinostack"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / artifact_name).write_bytes(b"readable fixture\n")
    brief_file = _make_brief_file(tmp_path)

    def _raise_oserror(*_args, **_kwargs):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr(_mod.shutil, "copyfile", _raise_oserror)

    args = _argparse.Namespace(
        harness=harness,
        role="engineer",
        brief=str(brief_file),
        workdir=str(workdir),
    )
    rc = _mod._cmd_dispatch(args)
    assert rc == 2, "copy failure must return exit 2"

    teamrun_dir = workdir / ".agentic" / "teamrun"
    remaining = list(teamrun_dir.iterdir()) if teamrun_dir.exists() else []
    assert remaining == [], (
        f"the incomplete run directory must be removed, found: {remaining!r}"
    )

    captured = capsys.readouterr()
    assert "failed to copy methodology artifact" in captured.err


def test_methodology_seven_other_harnesses_byte_identical_brief(tmp_path):
    """(g) the 7 harnesses with no _SKILL_ARTIFACT_BY_HARNESS entry get a
    byte-identical brief through the single assembly site: leaf-clause +
    brief_text, with no methodology_note inserted.
    """
    other_harnesses = sorted(KNOWN_HARNESSES - set(_SKILL_ARTIFACT_BY_HARNESS))
    assert len(other_harnesses) == 7, (
        f"expected 7 non-delivery harnesses, got {len(other_harnesses)}: {other_harnesses}"
    )
    original_brief = "Do the regression-check task."
    brief_file = _make_brief_file(tmp_path, original_brief)

    for harness in other_harnesses:
        binary_name = HARNESS_BINARY[harness]
        argv_out = tmp_path / f"argv_reg_{harness}.bin"
        fake_bin_dir = _make_argv_capturing_exec(tmp_path, binary_name, argv_out)
        workdir = tmp_path / f"wd_reg_{harness}"
        workdir.mkdir()

        env_overrides = {"AGENTIC_TEAM_ALLOW_COPILOT": "1"} if harness == "copilot" else None
        rc, _run_id, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
            env_overrides=env_overrides,
        )
        assert rc == 0, f"[{harness}] dispatch must succeed: {stderr}"

        captured = _read_captured_argv(argv_out)
        expected = _LEAF_WORKER_CLAUSE + original_brief
        matches = [a for a in captured if a == expected]
        assert len(matches) == 1, (
            f"[{harness}] expected exactly one byte-identical brief element in "
            f"argv, got {len(matches)}: {captured!r}"
        )


@non_claude
def test_methodology_real_artifact_bounds_pointer_overhead(tmp_path):
    """(h) using the actual shipped .gemini/.kimi skill artifacts, the added
    pointer overhead is bounded - excluding the fixture brief's own bytes.
    """
    real_paths = {
        "gemini": _REPO_ROOT / ".gemini" / "skills" / "dinostack" / "SKILL.full.md",
        "kimi": _REPO_ROOT / ".kimi" / "skills" / "dinostack" / "SKILL.md",
    }
    for harness, real_path in real_paths.items():
        assert real_path.is_file(), f"[{harness}] real artifact must exist: {real_path}"

        skill_dir, artifact_name = _SKILL_ARTIFACT_BY_HARNESS[harness]
        workdir = tmp_path / f"wd_real_{harness}"
        artifact_dir = workdir / skill_dir / "skills" / "dinostack"
        artifact_dir.mkdir(parents=True)
        artifact_dir_target = artifact_dir / artifact_name
        artifact_dir_target.write_bytes(real_path.read_bytes())

        binary_name = HARNESS_BINARY[harness]
        argv_out = tmp_path / f"argv_real_{harness}.bin"
        fake_bin_dir = _make_argv_capturing_exec(tmp_path, binary_name, argv_out)

        original_brief = "Do the real-artifact task."
        brief_file = _make_brief_file(tmp_path, original_brief)

        rc, run_id, stderr = _dispatch_via_subprocess(
            tmp_path, workdir, fake_bin_dir, brief_file, harness=harness,
        )
        assert rc == 0, f"[{harness}] dispatch with the real artifact must succeed: {stderr}"

        captured = _read_captured_argv(argv_out)
        matches = [a for a in captured if a.startswith(_LEAF_WORKER_CLAUSE)]
        assert len(matches) == 1
        augmented_brief = matches[0]
        overhead = len(augmented_brief) - len(original_brief)
        assert overhead < 1024, (
            f"[{harness}] pointer overhead (excluding the fixture brief bytes) "
            f"must stay under 1024 chars, got {overhead}"
        )


# ---------------------------------------------------------------------------
# AC8: collect output parsing
# ---------------------------------------------------------------------------

def test_collect_parses_gemini_json(tmp_path):
    """collect demuxes gemini --output-format json -> .response field."""
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    (run_dir / "harness").write_text("gemini\n", encoding="utf-8")
    (run_dir / "exit").write_text("0\n", encoding="utf-8")
    payload = {"response": "Hello from gemini", "other": "ignored"}
    (run_dir / "stdout").write_text(json.dumps(payload), encoding="utf-8")

    result = _collect_output(run_dir, "gemini")
    assert result == "Hello from gemini", f"unexpected: {result!r}"


def test_collect_parses_codex_jsonl(tmp_path):
    """collect demuxes codex --json JSONL -> last event's message field."""
    run_dir = tmp_path / "run2"
    run_dir.mkdir()
    (run_dir / "harness").write_text("codex\n", encoding="utf-8")
    (run_dir / "exit").write_text("0\n", encoding="utf-8")
    jsonl = "\n".join([
        json.dumps({"type": "start", "message": ""}),
        json.dumps({"type": "delta", "message": "partial"}),
        json.dumps({"type": "done", "message": "Final codex answer"}),
    ])
    (run_dir / "stdout").write_text(jsonl, encoding="utf-8")

    result = _collect_output(run_dir, "codex")
    assert result == "Final codex answer", f"unexpected: {result!r}"


def test_collect_parses_cursor_json(tmp_path):
    """collect demuxes cursor-agent json -> .response field."""
    run_dir = tmp_path / "run3"
    run_dir.mkdir()
    (run_dir / "harness").write_text("cursor-agent\n", encoding="utf-8")
    (run_dir / "exit").write_text("0\n", encoding="utf-8")
    payload = {"response": "Cursor result here", "status": "ok"}
    (run_dir / "stdout").write_text(json.dumps(payload), encoding="utf-8")

    result = _collect_output(run_dir, "cursor-agent")
    assert result == "Cursor result here", f"unexpected: {result!r}"


def test_collect_parses_claude_json(tmp_path):
    """collect demuxes claude -p json -> .result or .message field."""
    run_dir = tmp_path / "run4"
    run_dir.mkdir()
    (run_dir / "harness").write_text("claude\n", encoding="utf-8")
    (run_dir / "exit").write_text("0\n", encoding="utf-8")
    payload = {"result": "Claude leaf worker response", "cost_usd": 0.001}
    (run_dir / "stdout").write_text(json.dumps(payload), encoding="utf-8")

    result = _collect_output(run_dir, "claude")
    assert result == "Claude leaf worker response", f"unexpected: {result!r}"


def test_collect_falls_back_to_raw_for_unknown_harness(tmp_path):
    """When harness is kimi/pi/omp (no JSON schema), raw stdout is returned."""
    run_dir = tmp_path / "run5"
    run_dir.mkdir()
    (run_dir / "harness").write_text("kimi\n", encoding="utf-8")
    (run_dir / "exit").write_text("0\n", encoding="utf-8")
    (run_dir / "stdout").write_text("Raw kimi output line\n", encoding="utf-8")

    result = _collect_output(run_dir, "kimi")
    assert "Raw kimi output line" in result


# ---------------------------------------------------------------------------
# run-id determinism note (for reviewer)
# ---------------------------------------------------------------------------
# _make_run_id uses a process-wide monotonic counter + os.getpid().
# Within one test process the counter increments 0, 1, 2, ... so consecutive
# calls produce different IDs without any clock dependency.
# Concurrent processes are disambiguated by pid.

def test_make_run_id_unique_within_process():
    """Consecutive run-ids within the same process are distinct."""
    ids = [_make_run_id("engineer") for _ in range(5)]
    assert len(set(ids)) == 5, f"run-ids must be unique, got: {ids}"


def test_make_run_id_contains_role():
    """run-id contains the role name for human readability."""
    rid = _make_run_id("qa-engineer")
    assert "qa-engineer" in rid, f"role not in run-id: {rid!r}"


# ===========================================================================
# New tests: reaper, killpg watchdog, mkdir guard, run-id urandom suffix
# ===========================================================================

def test_reaper_writes_exit_zero_on_success(tmp_path):
    """AC3 regression: worker exiting 0 -> exit file = '0', status = done.

    A fake codex that exits 0 must result in:
      - exit file containing '0'
      - _run_status returning 'done'
      - collect returning exit code 0
    """
    workdir = tmp_path / "worker_wd"
    workdir.mkdir()

    # _make_fake_exec produces a binary that prints stdout_payload and exits 0.
    fake_bin_dir = _make_fake_exec(tmp_path, "codex", '{"result":"ok"}')
    brief_file = _make_brief_file(tmp_path)

    rc, run_id, _stderr = _dispatch_via_subprocess(tmp_path, workdir, fake_bin_dir, brief_file)
    assert rc == 0, f"dispatch failed: {run_id}"

    run_dir = workdir / ".agentic" / "teamrun" / run_id
    _wait_for_exit_file(run_dir, timeout=5.0)

    assert (run_dir / "exit").exists(), "exit file must be written by reaper"
    exit_val = (run_dir / "exit").read_text(encoding="utf-8").strip()
    assert exit_val == "0", f"exit file must contain '0' for a successful worker, got {exit_val!r}"

    status = _run_status(run_dir)
    assert status == "done", f"_run_status must return 'done' for exit=0, got {status!r}"


def test_reaper_writes_exit_nonzero_on_failure(tmp_path):
    """AC3 regression: worker exiting 3 -> exit file = '3', status = failed."""
    workdir = tmp_path / "worker_wd"
    workdir.mkdir()

    # Fake codex that exits with code 3.
    fake_bin_dir = tmp_path / "fake_bin_fail"
    fake_bin_dir.mkdir()
    fake_binary = fake_bin_dir / "codex"
    fake_binary.write_text(
        "#!/bin/sh\n"
        'printf "%s" "error output"\n'
        "exit 3\n",
        encoding="utf-8",
    )
    fake_binary.chmod(fake_binary.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

    brief_file = _make_brief_file(tmp_path)

    rc, run_id, _stderr = _dispatch_via_subprocess(tmp_path, workdir, fake_bin_dir, brief_file)
    assert rc == 0, f"dispatch failed: {run_id}"

    run_dir = workdir / ".agentic" / "teamrun" / run_id
    _wait_for_exit_file(run_dir, timeout=5.0)

    assert (run_dir / "exit").exists(), "exit file must be written by reaper"
    exit_val = (run_dir / "exit").read_text(encoding="utf-8").strip()
    assert exit_val == "3", f"exit file must contain '3' for worker exiting 3, got {exit_val!r}"

    status = _run_status(run_dir)
    assert status == "failed", f"_run_status must return 'failed' for exit=3, got {status!r}"


def test_collect_exit_code_reflects_worker_success(tmp_path, capsys):
    """collect returns exit 0 when worker succeeded (exit file = 0)."""
    import argparse as _argparse
    workdir = tmp_path / "worker_wd"
    workdir.mkdir()

    fake_bin_dir = _make_fake_exec(tmp_path, "codex", '{"result":"hello"}')
    brief_file = _make_brief_file(tmp_path)

    rc, run_id, _stderr = _dispatch_via_subprocess(tmp_path, workdir, fake_bin_dir, brief_file)
    assert rc == 0, f"dispatch failed: {run_id}"

    run_dir = workdir / ".agentic" / "teamrun" / run_id
    _wait_for_exit_file(run_dir, timeout=5.0)

    # Build a minimal args namespace for _cmd_collect.
    args = _argparse.Namespace(run_id=run_id, workdir=str(workdir))
    collect_rc = _mod._cmd_collect(args)
    assert collect_rc == 0, f"collect must return 0 for a successful run, got {collect_rc}"


def test_watchdog_uses_killpg(tmp_path, monkeypatch):
    """MAJOR regression: _cursor_watchdog calls os.killpg, not proc.kill().

    We verify by monkeypatching os.killpg and confirming it is called when
    the watchdog fires a timeout, and that exit=124 is written.
    """
    import subprocess as _sp
    import time as _time

    run_dir = tmp_path / "run_watchdog"
    run_dir.mkdir()

    killpg_calls: list[tuple[int, int]] = []

    def fake_killpg(pgid: int, sig: int) -> None:
        killpg_calls.append((pgid, sig))

    monkeypatch.setattr(_mod._os if hasattr(_mod, "_os") else _os, "killpg", fake_killpg, raising=False)
    # Also patch on the os module that agentic-team imported at load time.
    import os as _real_os
    original_killpg = _real_os.killpg
    _real_os.killpg = fake_killpg  # type: ignore[assignment]

    try:
        # Spawn a real long-running process so proc.pid and pgid are valid.
        proc = _sp.Popen(
            ["sleep", "60"],
            stdout=_sp.DEVNULL,
            stderr=_sp.DEVNULL,
            start_new_session=True,
        )
        timed_out_flag: list[bool] = [False]
        # Use timeout=0 so the watchdog fires immediately.
        _mod._cursor_watchdog(proc, timeout=0, run_dir=run_dir, timed_out_flag=timed_out_flag)

        # Give the watchdog thread time to fire.
        deadline = _time.monotonic() + 3.0
        while not (run_dir / "exit").exists() and _time.monotonic() < deadline:
            _time.sleep(0.05)

        # Clean up the process in case killpg was bypassed.
        try:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:
            pass
    finally:
        _real_os.killpg = original_killpg  # type: ignore[assignment]

    assert killpg_calls, "os.killpg must be called by the watchdog on timeout"
    assert timed_out_flag[0] is True, "timed_out_flag must be set by watchdog"
    assert (run_dir / "exit").exists(), "watchdog must write exit file"
    exit_val = (run_dir / "exit").read_text(encoding="utf-8").strip()
    assert exit_val == "124", f"watchdog must write exit=124, got {exit_val!r}"


def test_dispatch_mkdir_guard_unwritable_parent(tmp_path, monkeypatch):
    """mkdir guard: unwritable workdir exits non-zero with error message, no traceback."""
    import argparse as _argparse

    workdir = tmp_path / "worker_wd"
    workdir.mkdir()
    brief_file = _make_brief_file(tmp_path)

    # Make run_dir.mkdir raise OSError to simulate unwritable workdir.
    original_mkdir = Path.mkdir

    def patched_mkdir(self: Path, *args, **kwargs):  # type: ignore[override]
        if "teamrun" in str(self):
            raise OSError("Permission denied (simulated)")
        return original_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", patched_mkdir)

    args = _argparse.Namespace(
        harness="codex",
        role="engineer",
        brief=str(brief_file),
        workdir=str(workdir),
    )
    rc = _mod._cmd_dispatch(args)
    assert rc != 0, "dispatch must return non-zero on unwritable workdir"


def test_run_id_contains_urandom_suffix():
    """run-id contains a 4-char hex urandom suffix (pid-reuse tiebreaker)."""
    rid = _make_run_id("engineer")
    # Format: <role>-<counter>-<pid>-<4hex>
    parts = rid.split("-")
    # Last part must be 4 hex chars.
    assert len(parts) >= 4, f"run-id must have at least 4 dash-separated parts, got: {rid!r}"
    suffix = parts[-1]
    assert len(suffix) == 4, f"urandom suffix must be 4 hex chars, got {suffix!r}"
    assert all(c in "0123456789abcdef" for c in suffix), (
        f"urandom suffix must be lowercase hex, got {suffix!r}"
    )


# ===========================================================================
# Unit 3+4 - M2b model routing + M2a sibling-gated .active unlink
# ===========================================================================

_is_live_readonly = _mod._is_live_readonly
_MODEL_FLAG_HARNESSES = _mod._MODEL_FLAG_HARNESSES


# --- M2b argv: model appended at END, brief positional NOT displaced ---------

def test_model_appended_codex_argv_end():
    """(a) codex argv ends with ['-m', 'X']; (d) brief stays at original index."""
    base = _build_worker_argv("codex", "BRIEF")
    argv = _build_worker_argv("codex", "BRIEF", model="X")
    assert argv[-2:] == ["-m", "X"], f"codex must end with -m X, got {argv!r}"
    # brief positional index unchanged vs the no-model build
    assert argv.index("BRIEF") == base.index("BRIEF")
    assert argv[:len(base)] == base, "no-model prefix must be byte-identical"


def test_model_appended_gemini_argv_end():
    """(b) gemini argv ends with ['-m', 'X']; (d) brief not displaced."""
    base = _build_worker_argv("gemini", "BRIEF")
    argv = _build_worker_argv("gemini", "BRIEF", model="X")
    assert argv[-2:] == ["-m", "X"], f"gemini must end with -m X, got {argv!r}"
    assert argv.index("BRIEF") == base.index("BRIEF")
    assert argv[:len(base)] == base


def test_model_appended_claude_argv_end():
    """(c) claude argv ends with ['--model', 'X']; (d) brief not displaced."""
    base = _build_worker_argv("claude", "BRIEF")
    argv = _build_worker_argv("claude", "BRIEF", model="X")
    assert argv[-2:] == ["--model", "X"], f"claude must end with --model X, got {argv!r}"
    assert argv.index("BRIEF") == base.index("BRIEF")
    assert argv[:len(base)] == base


def test_no_model_argv_unchanged():
    """(f) no model -> argv identical to pre-change behavior (no model flag)."""
    for harness in ("codex", "gemini", "claude", "cursor-agent", "kimi", "pi", "omp"):
        argv = _build_worker_argv(harness, "BRIEF")
        assert "-m" not in argv, f"{harness}: no -m when model is None"
        assert "--model" not in argv, f"{harness}: no --model when model is None"
    # explicit model=None is the same as omitting it
    assert _build_worker_argv("codex", "BRIEF") == _build_worker_argv("codex", "BRIEF", model=None)
    # falsy empty string must not append either
    assert _build_worker_argv("codex", "BRIEF", model="") == _build_worker_argv("codex", "BRIEF")


# --- All 7 harnesses now accept --model (no fail-fast reject) ----------------

def test_dispatch_model_accepted_for_kimi_no_reject(tmp_path, monkeypatch):
    """dispatch --model X --harness kimi -> succeeds (rc 0), no fail-fast
    reject; the model flag reaches the spawned argv.

    This test's subject is --model forwarding, not methodology delivery, so
    it must not depend on whether the developer/CI machine happens to have a
    global ~/.kimi/skills/dinostack/SKILL.md install: kimi is one of the two
    harnesses gated by _resolve_skill_artifact (_SKILL_ARTIFACT_BY_HARNESS),
    which falls through to Path.home() when no project-local candidate
    exists. HOME is pinned to an empty directory so the resolver
    deterministically returns "absent" regardless of machine state, and
    AGENTIC_TEAM_ALLOW_NO_METHODOLOGY=1 is set so the resulting refusal is
    bypassed - exercising the override path already covered by
    test_methodology_allow_no_methodology_override, not a bug in this test.
    """
    import argparse as _argparse

    workdir = tmp_path / "wd"
    workdir.mkdir()
    brief_file = _make_brief_file(tmp_path)
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    monkeypatch.setenv("HOME", str(empty_home))
    monkeypatch.setenv(_ALLOW_NO_METHODOLOGY_ENV, "1")

    captured: dict = {}

    class _FakeProc:
        pid = 12345

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    def _fake_popen(argv, *a, **k):
        captured["argv"] = argv
        return _FakeProc()

    monkeypatch.setattr(_mod.subprocess, "Popen", _fake_popen)

    args = _argparse.Namespace(
        harness="kimi", role="engineer",
        brief=str(brief_file), workdir=str(workdir), model="some-model",
    )
    rc = _mod._cmd_dispatch(args)
    assert rc == 0, f"dispatch with --model on kimi must succeed, got rc={rc}"
    assert captured["argv"][-2:] == ["-m", "some-model"]
    assert _MODEL_FLAG_HARNESSES == frozenset(_mod.KNOWN_HARNESSES)


# --- M2a: sibling-gated .active unlink ---------------------------------------

def _make_terminal_run(teamrun: Path, run_id: str, exit_code: str = "0") -> Path:
    """Create a terminal (exit-file present) sibling run dir."""
    rd = teamrun / run_id
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "exit").write_text(exit_code + "\n", encoding="utf-8")
    (rd / "harness").write_text("codex\n", encoding="utf-8")
    (rd / "stdout").write_text("done\n", encoding="utf-8")
    return rd


def _make_live_run(teamrun: Path, run_id: str) -> Path:
    """Create a 'live' sibling: pid file pointing at THIS process, no exit file."""
    rd = teamrun / run_id
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "pid").write_text(str(_os.getpid()) + "\n", encoding="utf-8")
    (rd / "harness").write_text("codex\n", encoding="utf-8")
    (rd / "stdout").write_text("running\n", encoding="utf-8")
    return rd


def test_collect_unlinks_active_when_all_siblings_terminal(tmp_path):
    """(g) two terminal sibling runs -> collect on one unlinks .active."""
    import argparse as _argparse
    workdir = tmp_path / "wd"
    teamrun = workdir / ".agentic" / "teamrun"
    teamrun.mkdir(parents=True)
    (teamrun / ".active").write_text(str(_os.getpid()) + "\n", encoding="utf-8")

    _make_terminal_run(teamrun, "engineer-0001-x")
    target = _make_terminal_run(teamrun, "engineer-0002-y")

    args = _argparse.Namespace(run_id="engineer-0002-y", workdir=str(workdir))
    rc = _mod._cmd_collect(args)
    assert rc == 0
    assert not (teamrun / ".active").exists(), ".active must be unlinked when no sibling is live"


def test_collect_leaves_active_when_sibling_live(tmp_path):
    """(h) one live sibling (pid alive, no exit) -> collect LEAVES .active."""
    import argparse as _argparse
    workdir = tmp_path / "wd"
    teamrun = workdir / ".agentic" / "teamrun"
    teamrun.mkdir(parents=True)
    (teamrun / ".active").write_text(str(_os.getpid()) + "\n", encoding="utf-8")

    _make_live_run(teamrun, "engineer-live-1")  # pid = us, alive, no exit file
    _make_terminal_run(teamrun, "engineer-0002-y")

    args = _argparse.Namespace(run_id="engineer-0002-y", workdir=str(workdir))
    rc = _mod._cmd_collect(args)
    assert rc == 0
    assert (teamrun / ".active").exists(), ".active must remain while a sibling is live"


def test_collect_sibling_scan_writes_no_exit_files(tmp_path):
    """(i) the sibling liveness scan creates no 'exit' files in sibling dirs."""
    import argparse as _argparse
    workdir = tmp_path / "wd"
    teamrun = workdir / ".agentic" / "teamrun"
    teamrun.mkdir(parents=True)
    (teamrun / ".active").write_text(str(_os.getpid()) + "\n", encoding="utf-8")

    # Sibling with a DEAD pid and NO exit file: _run_status would write exit=1,
    # but the read-only _is_live_readonly path must NOT.
    dead = teamrun / "engineer-dead-1"
    dead.mkdir(parents=True)
    (dead / "pid").write_text("999999\n", encoding="utf-8")  # almost-certainly-dead pid
    (dead / "harness").write_text("codex\n", encoding="utf-8")
    assert not (dead / "exit").exists()

    target = _make_terminal_run(teamrun, "engineer-0002-y")
    args = _argparse.Namespace(run_id="engineer-0002-y", workdir=str(workdir))
    rc = _mod._cmd_collect(args)
    assert rc == 0
    assert not (dead / "exit").exists(), "sibling scan must NOT write exit files (read-only)"
    # dead sibling not live -> .active unlinked
    assert not (teamrun / ".active").exists()


def test_is_live_readonly_pure():
    """_is_live_readonly: live pid -> True; exit file present -> False; never writes."""
    import tempfile as _tf
    with _tf.TemporaryDirectory() as d:
        rd = Path(d)
        (rd / "pid").write_text(str(_os.getpid()) + "\n", encoding="utf-8")
        assert _is_live_readonly(rd) is True
        # exit file present -> terminal -> not live, regardless of pid
        (rd / "exit").write_text("0\n", encoding="utf-8")
        assert _is_live_readonly(rd) is False


# ===========================================================================
# Unit 1 configure subcommand tests (migrated from test_agentic_configure.py)
# Monkeypatching seam: _discover_harnesses (replaces the old _run_discover).
# ===========================================================================

import tempfile as _tempfile

# Pull configure symbols from the already-loaded agentic-team module.
_cmd_configure = _mod._cmd_configure
_emit_team_yaml = _mod._emit_team_yaml
_rank_assignments = _mod._rank_assignments
_score_model_for_role = _mod._score_model_for_role
_TEAM_CAPABILITY_TABLE = _mod._TEAM_CAPABILITY_TABLE


def test_configure_team_noninteractive_writes_block(tmp_path):
    """--non-interactive --assign pairs produce a valid team.yml block."""
    target = tmp_path / ".agentic" / "team.yml"
    rc = main([
        "configure",
        "--non-interactive",
        "--assign", "engineer=codex:gpt-5.3-codex",
        "--assign", "skeptic=cursor-agent:gpt-5",
        "--default-harness", "codex",
        "--path", str(target),
    ])
    assert rc == 0, f"expected exit 0, got {rc}"
    assert target.is_file(), "team.yml must be written"
    text = target.read_text()
    assert "engineer:" in text
    assert "harness: codex" in text
    assert "model: gpt-5.3-codex" in text
    assert "skeptic:" in text
    assert "harness: cursor-agent" in text
    assert "default_harness: codex" in text
    assert "enabled: true" in text
    assert "dispatch:" in text


def test_configure_team_noninteractive_unknown_harness_fails(tmp_path):
    """--assign with unknown harness must exit 2 and write nothing."""
    target = tmp_path / "team.yml"
    rc = main([
        "configure",
        "--non-interactive",
        "--assign", "engineer=badharness:somemodel",
        "--path", str(target),
    ])
    assert rc == 2
    assert not target.exists(), "no file must be written on validation error"


def test_configure_team_noninteractive_requires_assign(tmp_path):
    """--non-interactive with no --assign must exit 2."""
    target = tmp_path / "team.yml"
    rc = main([
        "configure",
        "--non-interactive",
        "--path", str(target),
    ])
    assert rc == 2


def test_configure_team_emit_yaml_structure():
    """_emit_team_yaml produces correct YAML structure."""
    assignments = {
        "engineer": ("codex", "gpt-5.3-codex"),
        "skeptic": ("cursor-agent", ""),
    }
    out = _emit_team_yaml(assignments, "codex")
    assert "enabled: true" in out
    assert "default_harness: codex" in out
    assert "engineer:" in out
    assert "    harness: codex" in out
    assert "    model: gpt-5.3-codex" in out
    assert "  skeptic: cursor-agent" in out  # scalar form when no model
    assert "dispatch:" in out
    assert "timeout_seconds: 1800" in out


# ---------------------------------------------------------------------------
# Interactive configure wizard (_cmd_configure without --non-interactive).
# Discovery is monkeypatched via _mod._discover_harnesses; input() and
# sys.stdin.isatty() are monkeypatched to drive the wizard deterministically.
# ---------------------------------------------------------------------------

def _fake_discovery_two_harnesses():
    """codex + claude installed, no models discovered for either."""
    return {
        "codex": {
            "installed": True, "models": [], "invocation_family": "codex",
            "native_subagent_disable_flag": None,
        },
        "claude": {
            "installed": True, "models": [], "invocation_family": "claude",
            "native_subagent_disable_flag": None,
        },
    }


def test_configure_interactive_digit_selection(tmp_path, monkeypatch):
    """Digit input selects the harness at that 1-based menu position."""
    target = tmp_path / "team.yml"
    monkeypatch.setattr(_mod, "_discover_harnesses", _fake_discovery_two_harnesses)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    inputs = iter(["1"] * len(_mod.ROLES))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    rc = _cmd_configure(["--path", str(target)])
    assert rc == 0
    text = target.read_text()
    # menu position 1 is sorted(installed_harnesses)[0] == "claude"
    assert "claude" in text


def test_configure_interactive_out_of_range_digit_skips_role(tmp_path, monkeypatch, capsys):
    """Out-of-range digit selection skips the role and prints an explicit message."""
    target = tmp_path / "team.yml"
    monkeypatch.setattr(_mod, "_discover_harnesses", _fake_discovery_two_harnesses)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    inputs = iter(["99"] * len(_mod.ROLES))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    rc = _cmd_configure(["--path", str(target)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "out of range" in out
    text = target.read_text()
    for role in _mod.ROLES:
        assert f"{role}:" not in text and f"  {role}: " not in text


def test_configure_interactive_skip_keyword(tmp_path, monkeypatch):
    """The literal 'skip' keyword leaves a role unassigned."""
    target = tmp_path / "team.yml"
    monkeypatch.setattr(_mod, "_discover_harnesses", _fake_discovery_two_harnesses)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    inputs = iter(["skip"] * len(_mod.ROLES))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    rc = _cmd_configure(["--path", str(target)])
    assert rc == 0
    text = target.read_text()
    for role in _mod.ROLES:
        assert f"{role}:" not in text and f"  {role}: " not in text


def test_configure_interactive_empty_input_accepts_default(tmp_path, monkeypatch):
    """Empty input accepts the ranked default suggestion for a role."""
    target = tmp_path / "team.yml"
    monkeypatch.setattr(_mod, "_discover_harnesses", _fake_discovery_two_harnesses)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    monkeypatch.setattr("builtins.input", lambda _prompt: "")

    rc = _cmd_configure(["--path", str(target)])
    assert rc == 0
    # With no models discovered, base harness scores rank "claude" for
    # engineer/architect/skeptic - default acceptance must not error and
    # must produce a parseable team.yml (possibly with some roles unset).
    assert target.is_file()


def test_configure_interactive_claude_only_exits_cleanly(tmp_path, monkeypatch, capsys):
    """Only claude installed -> exits cleanly without prompting."""
    target = tmp_path / "team.yml"

    def _only_claude():
        return {
            "claude": {
                "installed": True, "models": [], "invocation_family": "claude",
                "native_subagent_disable_flag": None,
            },
            "codex": {
                "installed": False, "models": [], "invocation_family": "codex",
                "native_subagent_disable_flag": None,
            },
        }

    monkeypatch.setattr(_mod, "_discover_harnesses", _only_claude)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def _fail_input(_prompt):
        raise AssertionError("input() must not be called when only claude is installed")

    monkeypatch.setattr("builtins.input", _fail_input)

    rc = _cmd_configure(["--path", str(target)])
    assert rc == 0
    assert target.is_file()
    out = capsys.readouterr().out
    assert "nothing to cross-dispatch to" in out


# ---------------------------------------------------------------------------
# D-1: dispatch resolves per-role model from team.yml when --model is absent.
# ---------------------------------------------------------------------------

def _patch_team_config(monkeypatch, config: dict):
    monkeypatch.setattr(_mod, "_load_team_config", lambda *a, **k: config)


def test_resolve_role_model_from_team_yml(monkeypatch):
    """roles[role].model is returned when its harness matches the dispatch."""
    _patch_team_config(monkeypatch, {
        "default_harness": "omp",
        "roles": {"engineer": {"harness": "omp", "model": "kimi/kimi-k2.7"}},
    })
    assert _resolve_role_model("engineer", "omp") == "kimi/kimi-k2.7"


def test_resolve_role_model_harness_mismatch_returns_none(monkeypatch):
    """A team.yml row for a different harness must not leak its model."""
    _patch_team_config(monkeypatch, {
        "roles": {"engineer": {"harness": "codex", "model": "gpt-5.5"}},
    })
    assert _resolve_role_model("engineer", "omp") is None


def test_resolve_role_model_uses_default_harness(monkeypatch):
    """A scalar/harness-less role row is matched against default_harness."""
    _patch_team_config(monkeypatch, {
        "default_harness": "omp",
        "roles": {"skeptic": {"model": "cx/gpt-5.5"}},
    })
    assert _resolve_role_model("skeptic", "omp") == "cx/gpt-5.5"


def test_resolve_role_model_absent_returns_none(monkeypatch):
    """No team.yml row / no model -> None (worker uses its session default)."""
    _patch_team_config(monkeypatch, {"roles": {}})
    assert _resolve_role_model("engineer", "omp") is None
    _patch_team_config(monkeypatch, {"roles": {"engineer": {"harness": "omp"}}})
    assert _resolve_role_model("engineer", "omp") is None


def test_dispatch_forwards_team_yml_model_end_to_end(tmp_path):
    """Real e2e: agentic-team dispatch (no --model) forwards the team.yml model.

    Drives the actual `dispatch` subcommand as a subprocess with a project
    team.yml and an argv-recording fake `omp`, then asserts the worker was
    invoked with `--model kimi/kimi-k2.7` -- covering _cmd_dispatch ->
    _resolve_role_model -> _build_worker_argv end to end (not re-derived).
    """
    proj = tmp_path / "proj"; proj.mkdir()
    (proj / ".agentic").mkdir()
    (proj / ".agentic" / "team.yml").write_text(
        "enabled: true\n"
        "default_harness: omp\n"
        "roles:\n"
        "  engineer:\n"
        "    harness: omp\n"
        "    model: kimi/kimi-k2.7\n",
        encoding="utf-8",
    )
    workdir = tmp_path / "wd"; workdir.mkdir()
    argv_out = tmp_path / "omp_argv.txt"
    fake_bin_dir = _make_argv_recording_exec(tmp_path, "omp", argv_out)
    brief_file = _make_brief_file(tmp_path)

    import sys as _sys
    env_patch = dict(_os.environ)
    env_patch["PATH"] = str(fake_bin_dir) + _os.pathsep + env_patch.get("PATH", "")
    result = _subprocess_mod.run(
        [_sys.executable, str(_BIN / "agentic-team"),
         "--project-config", str(proj / ".agentic" / "team.yml"),
         "dispatch", "--harness", "omp", "--role", "engineer",
         "--brief", str(brief_file), "--workdir", str(workdir)],
        capture_output=True, text=True, cwd=str(proj), env=env_patch,
    )
    assert result.returncode == 0, result.stderr
    _wait_for_exit_file(workdir / ".agentic" / "teamrun"
                        / result.stdout.strip(), timeout=10.0)
    recorded = argv_out.read_text(encoding="utf-8") if argv_out.exists() else ""
    assert "--model" in recorded and "kimi/kimi-k2.7" in recorded, (
        f"worker argv did not carry the team.yml model:\n{recorded}"
    )


def test_resolve_role_model_no_harness_no_default_returns_none(monkeypatch):
    """A role with no harness AND no default_harness must NOT leak its model."""
    _patch_team_config(monkeypatch, {
        "roles": {"engineer": {"model": "kimi/kimi-k2.7"}},  # no harness, no default
    })
    assert _resolve_role_model("engineer", "omp") is None
    assert _resolve_role_model("engineer", "codex") is None


def test_explicit_model_overrides_team_yml(monkeypatch):
    """An explicit --model wins over the team.yml model (precedence)."""
    _patch_team_config(monkeypatch, {
        "default_harness": "omp",
        "roles": {"engineer": {"harness": "omp", "model": "kimi/kimi-k2.7"}},
    })
    # Simulate the precedence expression used in _cmd_dispatch.
    explicit = "glm/glm-5.2"
    resolved = explicit or _resolve_role_model("engineer", "omp")
    assert resolved == "glm/glm-5.2"


def test_claude_fable_scores_at_least_claude_opus_for_review_roles():
    """DS-226 round 2 (Skeptic Minor 7): bin/ds-team's "claude-fable" capability
    row must score claude-fable-5-1 at least as high as claude-opus-4-8 for
    skeptic and architect - the Tier-3-mandated review/authoring roles - via
    the module's own _score_model_for_role helper (no hand-rolled scoring
    logic in the test). Reddening mutation: deleting the "claude-fable" entry
    from _TEAM_CAPABILITY_TABLE (or scoring it below "claude-opus" for either
    role) makes claude-fable-5-1 score lower than claude-opus-4-8 for that
    role."""
    for role in ("skeptic", "architect"):
        fable_score = _score_model_for_role("claude-fable-5-1", role)
        opus_score = _score_model_for_role("claude-opus-4-8", role)
        assert fable_score >= opus_score, (
            f"claude-fable-5-1 ({fable_score}) scored below "
            f"claude-opus-4-8 ({opus_score}) for role {role!r}"
        )


# ---------------------------------------------------------------------------
# DS-274: Kimi Code 2.x harness, read-only roles, backend presets
# ---------------------------------------------------------------------------

_GATEWAY_GLOBAL_YML = (
    "enabled: true\n"
    "backends:\n"
    "  gw:\n"
    "    env:\n"
    "      ANTHROPIC_BASE_URL: http://localhost:4000\n"
    "      ANTHROPIC_AUTH_TOKEN: dinostack-placeholder\n"
    "      CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY: \"true\"\n"
    "roles:\n"
)
_GATEWAY_ENV = {
    "ANTHROPIC_BASE_URL": "http://localhost:4000",
    "ANTHROPIC_AUTH_TOKEN": "dinostack-placeholder",
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "true",
}


def _dispatch_in_process(monkeypatch, tmp_path, harness, role,
                         global_yml="", model=None):
    """Run _cmd_dispatch with a fake Popen; return (rc, captured, workdir).

    HOME is pinned to an empty dir with the methodology override set, and both
    team.yml paths point into tmp_path, so the operator's own config and
    installs never leak into the result.
    """
    import argparse as _argparse

    workdir = tmp_path / "wd"
    workdir.mkdir(exist_ok=True)
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(empty_home))
    monkeypatch.setenv(_ALLOW_NO_METHODOLOGY_ENV, "1")
    global_cfg = tmp_path / "global-team.yml"
    if global_yml:
        global_cfg.write_text(global_yml, encoding="utf-8")
    brief_file = _make_brief_file(tmp_path, "Review it.")

    captured: dict = {}

    class _FakeProc:
        pid = 12345

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    def _fake_popen(argv, *a, **k):
        captured["argv"] = argv
        captured["env"] = k.get("env")
        if "--agent-file" in argv:
            agent = Path(argv[argv.index("--agent-file") + 1])
            captured["agent_text"] = agent.read_text(encoding="utf-8")
            captured["agent_dir_mode"] = agent.parent.stat().st_mode & 0o777
        return _FakeProc()

    monkeypatch.setattr(_mod.subprocess, "Popen", _fake_popen)
    args = _argparse.Namespace(
        harness=harness, role=role, brief=str(brief_file), workdir=str(workdir),
        model=model, global_config=str(global_cfg),
        project_config=str(tmp_path / "no-project-team.yml"),
    )
    rc = _mod._cmd_dispatch(args)
    return rc, captured, workdir


def _single_run_dir(workdir: Path) -> Path:
    runs = [p for p in (workdir / ".agentic" / "teamrun").iterdir() if p.is_dir()]
    assert len(runs) == 1, runs
    return runs[0]


@pytest.mark.parametrize("line,expected", [
    ("2.5.0", 2),
    ("kimi, version 1.52.0", 1),
    ("10.1", 10),
    ("no digits here", None),
    (None, None),
    ("", None),
])
def test_parse_major_version(line, expected):
    assert _mod._parse_major_version(line) == expected


@pytest.mark.parametrize("major", [1, None])
def test_kimi_dispatch_refuses_without_kimi_code_2(monkeypatch, tmp_path, major):
    """Legacy-only (major 1) or absent kimi -> exit 2, no run dir, no fallback."""
    monkeypatch.setattr(_mod, "_kimi_code_major", lambda: major)
    rc, captured, workdir = _dispatch_in_process(monkeypatch, tmp_path, "kimi", "skeptic")
    assert rc == 2
    assert "argv" not in captured, "a refused dispatch must never spawn a worker"
    assert not (workdir / ".agentic" / "teamrun").exists()


def test_kimi_dispatch_refuses_legacy_cli_end_to_end(tmp_path):
    """A `kimi` reporting the legacy 1.x version, with kimi-cli present, is
    refused by the real version probe; the message names kimi-cli."""
    bin_dir = tmp_path / "legacy_bin"
    bin_dir.mkdir()
    for name in ("kimi", "kimi-cli"):
        script = bin_dir / name
        script.write_text(
            "#!/bin/sh\necho 'kimi, version 1.52.0'\nexit 0\n", encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | _stat.S_IEXEC)
    workdir = tmp_path / "wd"
    workdir.mkdir()
    rc, _out, stderr = _dispatch_via_subprocess(
        tmp_path, workdir, bin_dir, _make_brief_file(tmp_path), harness="kimi",
        role="skeptic", env_overrides={_ALLOW_NO_METHODOLOGY_ENV: "1"},
    )
    assert rc == 2, stderr
    assert "Kimi Code 2.x" in stderr and "kimi-cli" in stderr
    assert not (workdir / ".agentic" / "teamrun").exists()


def _join_reapers():
    import threading as _threading

    for t in _threading.enumerate():
        if t is not _threading.current_thread() and not t.daemon:
            t.join(timeout=5)


def test_kimi_skeptic_gets_read_only_agent_file(monkeypatch, tmp_path):
    """kimi + skeptic -> exact argv with --agent-file in a private 0700 dir
    outside the workdir, removed once the worker exits; the file allowlists
    only Read/Grep/Glob and closes subagent delegation."""
    import yaml as _yaml

    private_tmp = tmp_path / "private_tmp"
    private_tmp.mkdir()
    monkeypatch.setattr(_mod.tempfile, "tempdir", str(private_tmp))
    rc, captured, workdir = _dispatch_in_process(monkeypatch, tmp_path, "kimi", "skeptic")
    assert rc == 0
    argv = captured["argv"]
    agent_file = Path(argv[argv.index("--agent-file") + 1])
    assert argv == [
        "kimi", "-p", _LEAF_WORKER_CLAUSE + "Review it.",
        "--output-format", "stream-json", "--agent-file", str(agent_file),
    ]
    assert agent_file.is_absolute()
    assert agent_file.parent.parent == private_tmp
    assert workdir not in agent_file.parents
    assert captured["agent_dir_mode"] == 0o700
    _join_reapers()
    assert not agent_file.parent.exists()
    text = captured["agent_text"]
    _, front, body = text.split("---\n", 2)
    meta = _yaml.safe_load(front)
    assert meta["tools"] == ["Read", "Grep", "Glob"]
    assert meta["subagents"] == []
    assert {"Bash", "Write", "Edit"} <= set(meta["disallowedTools"])
    assert not {"Write", "Edit", "Bash", "Shell", "Agent"} & set(meta["tools"])
    assert meta["name"] == "dinostack-readonly-reviewer" and meta["description"]
    assert body.strip()


def test_kimi_engineer_gets_no_agent_file(monkeypatch, tmp_path):
    rc, captured, workdir = _dispatch_in_process(monkeypatch, tmp_path, "kimi", "engineer")
    assert rc == 0
    assert "--agent-file" not in captured["argv"]
    assert not (_single_run_dir(workdir) / "kimi-readonly-agent.md").exists()


def test_kimi_role_without_model_has_no_model_flag(monkeypatch, tmp_path):
    """An empty team.yml model for a kimi role -> no -m/--model (Kimi's
    default_model applies)."""
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "kimi", "skeptic",
        global_yml="enabled: true\nroles:\n  skeptic:\n    harness: kimi\n",
    )
    assert rc == 0
    assert "-m" not in captured["argv"] and "--model" not in captured["argv"]


def test_backend_preset_env_merged_only_into_worker(monkeypatch, tmp_path):
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml=_GATEWAY_GLOBAL_YML + "  skeptic:\n    harness: claude\n    backend: gw\n",
    )
    assert rc == 0
    for key, value in _GATEWAY_ENV.items():
        assert captured["env"][key] == value


def test_backend_preset_leaves_parent_env_unchanged(monkeypatch, tmp_path):
    for key in _GATEWAY_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty_home"))
    monkeypatch.setenv(_ALLOW_NO_METHODOLOGY_ENV, "1")
    before = dict(_os.environ)
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml=_GATEWAY_GLOBAL_YML + "  skeptic:\n    harness: claude\n    backend: gw\n",
    )
    assert rc == 0
    assert captured["env"]["ANTHROPIC_BASE_URL"] == "http://localhost:4000"
    assert captured["env"]["AE_COMPACT_RELOAD_DISABLE"] == "1"
    assert dict(_os.environ) == before


def test_backend_preset_skipped_on_harness_mismatch(monkeypatch, tmp_path):
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "codex", "skeptic",
        global_yml=_GATEWAY_GLOBAL_YML + "  skeptic:\n    harness: claude\n    backend: gw\n",
    )
    assert rc == 0
    for key in _GATEWAY_ENV:
        assert captured["env"].get(key) == _os.environ.get(key)


def test_backend_preset_undefined_refuses_before_run_dir(monkeypatch, tmp_path):
    rc, captured, workdir = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml="enabled: true\nroles:\n  skeptic:\n    harness: claude\n    backend: nope\n",
    )
    assert rc == 2
    assert "argv" not in captured
    assert not (workdir / ".agentic" / "teamrun").exists()


def test_claude_read_only_role_with_backend_gets_read_only_tools(monkeypatch, tmp_path):
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml=_GATEWAY_GLOBAL_YML + "  skeptic:\n    harness: claude\n    backend: gw\n",
        model="claude-deepseek-pro[1m]",
    )
    assert rc == 0
    assert captured["argv"] == [
        "claude", "-p", _LEAF_WORKER_CLAUSE + "Review it.", "--output-format", "json",
        "--tools", "Read,Grep,Glob", "--strict-mcp-config",
        "--setting-sources", "user",
        "--model", "claude-deepseek-pro[1m]",
    ]


@pytest.mark.parametrize("role,role_yml", [
    ("skeptic", "  skeptic:\n    harness: claude\n"),
    ("engineer", "  engineer:\n    harness: claude\n    backend: gw\n"),
])
def test_claude_argv_unchanged_without_read_only_backend(monkeypatch, tmp_path, role, role_yml):
    """claude + skeptic without a preset, and claude + engineer with one,
    keep today's argv."""
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", role, global_yml=_GATEWAY_GLOBAL_YML + role_yml,
    )
    assert rc == 0
    assert captured["argv"] == [
        "claude", "-p", _LEAF_WORKER_CLAUSE + "Review it.", "--output-format", "json",
    ]


def test_project_backends_rejected(tmp_path):
    proj = tmp_path / "team.yml"
    proj.write_text("backends:\n  gw:\n    env:\n      A: b\n", encoding="utf-8")
    rc = main(["--global-config", str(tmp_path / "none.yml"),
               "--project-config", str(proj), "discover", "--json"])
    assert rc == 2


def test_yaml_parse_error_never_echoes_source():
    key = "sk-" + "a1" * 24
    with pytest.raises(ValueError) as exc_info:
        _parse_team_yml("x: a: " + key, "team.yml")
    text = str(exc_info.value)
    assert "line 1" in text
    assert key not in text


@pytest.mark.parametrize("form", ["x: !{key}\n", "x: *{key}\n"])
def test_yaml_tag_or_alias_error_never_echoes_source(form):
    key = "sk-" + "a1" * 24
    with pytest.raises(ValueError) as exc_info:
        _parse_team_yml(form.format(key=key), "team.yml")
    text = str(exc_info.value)
    assert "line 1" in text
    assert key not in text and "a1" * 24 not in text


def test_backend_preset_scrubs_inherited_credentials(monkeypatch, tmp_path):
    """A preset worker gets no inherited Anthropic credential unless the preset
    sets that variable itself; the parent environment is unchanged."""
    dummy = "dummy-" + "x" * 8
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, dummy)
    before = dict(_os.environ)
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml=_GATEWAY_GLOBAL_YML + "  skeptic:\n    harness: claude\n    backend: gw\n",
    )
    assert rc == 0
    env = captured["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert env["ANTHROPIC_AUTH_TOKEN"] == "dinostack-placeholder"
    after = dict(_os.environ)
    for name in ("HOME", _ALLOW_NO_METHODOLOGY_ENV):
        before.pop(name, None)
        after.pop(name, None)
    assert after == before


def test_no_backend_keeps_inherited_credentials(monkeypatch, tmp_path):
    dummy = "dummy-" + "x" * 8
    monkeypatch.setenv("ANTHROPIC_API_KEY", dummy)
    rc, captured, _wd = _dispatch_in_process(
        monkeypatch, tmp_path, "claude", "skeptic",
        global_yml="enabled: true\nroles:\n  skeptic:\n    harness: claude\n",
    )
    assert rc == 0
    assert captured["env"]["ANTHROPIC_API_KEY"] == dummy


def test_validate_config_reports_key_shaped_preset_value():
    key = "sk-" + "a1" * 24
    errors = _validate_config({"backends": {"gw": {"env": {"ANTHROPIC_AUTH_TOKEN": key}}}})
    assert errors and all(key not in e for e in errors)


def test_collect_kimi_stream_json_takes_last_assistant_text(tmp_path):
    run_dir = tmp_path / "run_kimi"
    run_dir.mkdir()
    lines = [
        {"role": "meta", "type": "system.version", "version": "2.5.0"},
        {"role": "assistant", "tool_calls": [{"id": "t1", "name": "Read"}]},
        {"role": "tool", "tool_call_id": "t1", "content": "file text"},
        {"role": "assistant", "content": "FINAL"},
        {"role": "meta", "type": "session.resume_hint", "session_id": "s"},
    ]
    (run_dir / "stdout").write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8",
    )
    assert _collect_output(run_dir, "kimi") == "FINAL"


def test_collect_kimi_falls_back_to_raw_without_json(tmp_path):
    run_dir = tmp_path / "run_kimi_raw"
    run_dir.mkdir()
    (run_dir / "stdout").write_text("plain text output\n", encoding="utf-8")
    assert _collect_output(run_dir, "kimi") == "plain text output\n"


def test_kimi_k3_scores_for_skeptic():
    assert _score_model_for_role("kimi-code/k3.1-pro", "skeptic") > 0
