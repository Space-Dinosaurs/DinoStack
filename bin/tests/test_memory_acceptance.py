"""Shared synthetic acceptance scenario. CI never calls an external model."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("memory_acceptance", REPO / "scripts/memory_acceptance.py")
assert SPEC and SPEC.loader
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


@pytest.mark.parametrize(
    "adapter",
    [
        "claude",
        "codex",
        "gemini",
        "kimi",
        "opencode",
        "cursor",
        "copilot",
        "hermes",
        "omp",
        "pi",
        "openclaw",
        "generic",
    ],
)
def test_discover_both_ends(tmp_path, adapter):
    """Exercise the shared retrieval contract, independent of CLI availability."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(tmp_path), AGENTIC_CONFIG_DIR=str(tmp_path / ".config"))
    answers = probe.fixture(tmp_path, adapter, env)
    assert (tmp_path / ".agentic/memory/MEMORY.md").stat().st_size > 128_000
    assert not any(name in (tmp_path / "MEMORY.md").read_text() for name in answers)

    def memory(action, argument):
        result = subprocess.run(
            [str(REPO / "bin/ds-memory"), action, "--adapter", adapter, argument],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    for topic, (name, code) in zip(("Juniper", "Cobalt"), answers.items()):
        page = memory("search", topic)
        assert page["status"] == "ok" and page["next_offset"] is None
        assert code not in json.dumps(page)
        note = memory("read", page["results"][0]["handles"][0])
        assert Path(note["path"]).name == name and code in note["text"]


@pytest.mark.parametrize("mode,expected", [("both", 0), ("first", 1), ("no_cites", 1), ("error", 2)])
def test_live_runner_evidence(mode, expected, capsys):
    # A stand-in final-answer CLI verifies the blind probe without network access.
    fake = """
from pathlib import Path
import sys
notes = sorted(Path('.agentic/memory').glob('*.md'))
assert sys.argv[2].startswith('What are') and '.md' not in sys.argv[2]
if sys.argv[1] == 'error':
    raise RuntimeError('private output')
for path in notes:
    if path.name == 'MEMORY.md':
        continue
    print('private output', path.read_text())
    if sys.argv[1] != 'no_cites':
        print(path.name)
    if sys.argv[1] == 'first':
        break
"""
    status = probe.main(["--adapter", "generic", "--", sys.executable, "-c", fake, mode])
    assert status == expected
    output = capsys.readouterr()
    assert "private output" not in output.out + output.err
    assert json.loads(output.out)["adapter"] == "generic"


@pytest.mark.parametrize("use_cli", [True, False])
def test_require_cli_distinguishes_direct_reads(monkeypatch, capsys, use_cli):
    monkeypatch.setenv("PATH", str(REPO / "bin") + os.pathsep + os.environ["PATH"])
    fake = """
import json, subprocess, sys
from pathlib import Path
def memory(action, arg):
    return json.loads(subprocess.check_output(['ds-memory', action, '--adapter', 'generic', arg]))
if sys.argv[1] == "True":
    for topic in ("Juniper", "Cobalt"):
        handle = memory("search", topic)["results"][0]["handles"][0]
        note = memory("read", handle)
        print(note["path"], note["text"])
else:
    for path in Path('.agentic/memory').glob('*.md'):
        print(path.name, path.read_text())
"""
    status = probe.main(
        ["--adapter", "generic", "--sync", "--require-cli", "--", sys.executable, "-c", fake, str(use_cli)]
    )
    report = json.loads(capsys.readouterr().out)
    assert report["retrieved"]
    assert all(report["cli"].values()) is use_cli
    assert status == (0 if use_cli else 1)
