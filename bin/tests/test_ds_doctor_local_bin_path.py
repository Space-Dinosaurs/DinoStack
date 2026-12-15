"""Tests for ds-doctor's check_local_bin_on_path: ~/.local/bin, where the bin
wrappers are linked, must be on PATH and ds-lane must resolve to the installed tool.

Every case runs the real `ds-doctor --json` entry point with HOME pointed at a
scratch dir, so the check is exercised as wired into main(), not in isolation.

Run with: python3 -m pytest bin/tests/test_ds_doctor_local_bin_path.py -x
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_BIN = Path(__file__).resolve().parent.parent
_EXPORT_LINE = 'export PATH="$HOME/.local/bin:$PATH"'


def _doctor(tmp_path, on_path, extra_args=(), lane="linked"):
    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    # A stub repo_dir, so no unrelated check FAILs and the exit code reflects this one.
    (home / "DinoStack" / ".git").mkdir(parents=True, exist_ok=True)
    target = home / "DinoStack" / "bin" / "ds-lane"
    target.parent.mkdir()
    target.write_text("#!/bin/sh\nexit 0\n")
    if lane != "nonexecutable":
        target.chmod(0o755)
    if lane != "missing":
        (local_bin / "ds-lane").symlink_to(target)
    env = {k: v for k, v in os.environ.items() if k not in (
        "AGENTIC_CONFIG_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR")}
    env["HOME"] = str(home)
    env["AE_DOCTOR_DISK_CHECK_DISABLE"] = "1"
    path = ["/usr/bin", "/bin"]
    if on_path:
        path.insert(0, str(local_bin))
    if lane == "shadowed":
        shadow = home / "shadow"
        shadow.mkdir()
        exe = shadow / "ds-lane"
        exe.write_text('#!/bin/sh\ntouch "$HOME/executed"\n')
        exe.chmod(0o755)
        path.insert(0, str(shadow))
    elif lane == "alias":
        alias = home / "alias"
        alias.symlink_to(local_bin, target_is_directory=True)
        path[0] = str(alias)
    elif lane == "direct":
        path.insert(0, str(target.parent))
    env["PATH"] = os.pathsep.join(path)
    r = subprocess.run(
        [sys.executable, str(_BIN / "ds-doctor"), "--json", *extra_args],
        capture_output=True, text=True, env=env, timeout=120,
    )
    payload = json.loads(r.stdout)
    found = [f for f in payload["findings"] if f["message"].startswith("local_bin_path:")]
    assert len(found) == 1, payload["findings"]
    return r.returncode, found[0], local_bin


def test_off_path_fails_with_the_exact_export_line(tmp_path):
    rc, finding, local_bin = _doctor(tmp_path, on_path=False)
    assert finding["status"] == "FAIL", finding
    assert rc == 1
    assert f"{local_bin} is not on PATH" in finding["message"]
    assert _EXPORT_LINE in finding["message"]
    assert "~/.zshrc for zsh, the macOS default; ~/.bash_profile for bash" in finding["message"]


def test_on_path_is_ok(tmp_path):
    rc, finding, local_bin = _doctor(tmp_path, on_path=True)
    assert finding["status"] == "OK", finding
    assert rc == 0
    assert f"{local_bin} is on PATH" in finding["message"]


def test_fix_does_not_touch_a_shell_profile(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    profile = home / ".zshrc"
    profile.write_text("# operator profile\n")
    rc, finding, _ = _doctor(tmp_path, on_path=False, extra_args=("--fix",))
    assert rc == 1
    assert finding["status"] == "FAIL", finding
    assert profile.read_text() == "# operator profile\n"
    assert not (home / ".bashrc").exists()


def test_missing_local_bin_entry_fails_even_if_lane_resolves(tmp_path):
    rc, finding, _ = _doctor(tmp_path, on_path=False, lane="direct")
    assert rc == 1 and finding["status"] == "FAIL"


def test_alias_for_local_bin_is_accepted(tmp_path):
    rc, finding, _ = _doctor(tmp_path, on_path=True, lane="alias")
    assert rc == 0 and finding["status"] == "OK"


def test_shadowed_tool_is_reported_without_execution(tmp_path):
    rc, finding, _ = _doctor(tmp_path, on_path=True, lane="shadowed", extra_args=("--fix",))
    assert rc == 1 and finding["status"] == "FAIL"
    assert "shadow/ds-lane" in finding["message"]
    assert "DinoStack/bin/ds-lane" in finding["message"]
    assert not (tmp_path / "home" / "executed").exists()


def test_non_executable_tool_fails(tmp_path):
    rc, finding, _ = _doctor(tmp_path, on_path=True, lane="nonexecutable")
    assert rc == 1 and finding["status"] == "FAIL"


def test_missing_link_fails_until_repaired(tmp_path):
    rc, finding, _ = _doctor(tmp_path / "scan", on_path=True, lane="missing")
    assert rc == 1 and finding["status"] == "FAIL"
    rc, finding, _ = _doctor(tmp_path / "repair", on_path=True, lane="missing", extra_args=("--fix",))
    assert rc == 0 and finding["status"] == "OK"


def test_lane_discovery_in_installed_guidance_and_help():
    skill = (_BIN.parent / ".claude/skills/dinostack/SKILL.md").read_text()
    help_text = subprocess.check_output([sys.executable, str(_BIN / "ds-help")], text=True)
    cli = help_text.split("\nCLI tools\n")[1].split("\nUsage patterns\n")[0]
    for phrase in ("DS Lane", "ds-lane start <name> <prompt-file>", "ds-lane wait <name>", "ds-lane help"):
        assert phrase in skill and phrase in cli
    tools = subprocess.check_output(
        ["git", "ls-files", "--", ":(glob)ds-*"], cwd=_BIN, text=True,
    ).splitlines()
    assert "ds-lane" in tools
    assert set(tools) <= set(cli.split())
