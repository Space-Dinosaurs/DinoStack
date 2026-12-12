"""Synthetic project fallback lifecycle. Stub native availability independently of host config."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def delivery(tmp_path):
    tools = tmp_path / "tools"
    (tools / "bin").mkdir(parents=True)
    (tools / "hooks").mkdir()
    for name in ("bin/ds-memory-delivery", "hooks/memory_delivery.py"):
        shutil.copy2(REPO / name, tools / name)
    (tools / "hooks/memory_doctor.py").write_text(
        "import os\ndef native_count(adapter): return int(os.environ['TEST_NATIVE'])\n"
    )
    (tools / "hooks/memory_discovery.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "ERRORS = (OSError,ValueError)\n"
        "def worktree(cwd): return Path(cwd) if Path(cwd, '.git').is_dir() else Path(cwd).parent\n"
        "ADAPTERS = 'claude codex kimi gemini opencode cursor copilot hermes omp openclaw pi generic'.split()\n"
        "def discovery_status(root, adapter): return {'root':'off','notes':os.environ['TEST_MODE']}\n"
        "def pointer(root, adapter): return 'search '+adapter if os.environ['TEST_MODE']=='lookup' else ''\n"
    )
    root = tmp_path / "project"
    root.mkdir()
    (root / ".git").mkdir()
    (root / "MEMORY.md").write_text("SECRET")

    def invoke(action, adapter="codex", native=0, mode="lookup", write=True, error=False):
        proc = subprocess.run(
            [tools / "bin/ds-memory-delivery", action, "--adapter", adapter] + (["--write"] if write else []),
            env=dict(os.environ, TEST_NATIVE=str(native), TEST_MODE=mode),
            cwd=root,
            text=True,
            capture_output=True,
        )
        assert "SECRET" not in proc.stdout + proc.stderr
        assert proc.returncode == (2 if error else 0), proc.stderr
        return proc.stdout.strip() if action == "lookup" or error else json.loads(proc.stdout)

    return root, invoke


@pytest.mark.parametrize(
    "adapter,target",
    [
        ("cursor", ".cursor/rules/dinostack-memory.mdc"),
        ("copilot", ".github/copilot-instructions.md"),
        ("claude", "CLAUDE.md"),
        ("gemini", "GEMINI.md"),
        ("kimi", ".kimi-code/AGENTS.md"),
        *[(name, "AGENTS.md") for name in "codex opencode hermes omp openclaw pi generic".split()],
    ],
)
def test_managed_fallback(delivery, adapter, target):
    root, invoke = delivery
    path = root / target
    assert invoke("sync", adapter, write=False)["change"] == "add"
    assert not path.exists()
    assert invoke("sync", adapter)["fallback"] == "active"
    data = path.read_text()
    assert "SECRET" not in data and f"lookup --adapter {adapter}" in data
    assert invoke("sync", adapter)["change"] == "none"
    assert invoke("lookup", adapter) == f"search {adapter}"
    assert invoke("lookup", adapter, native=1) == ""
    assert invoke("status", adapter, native=1)["native_registrations"] == 1
    assert invoke("lookup", adapter, mode="off") == ""
    assert invoke("sync", adapter, native=1)["change"] == "remove"
    assert not path.exists()


def test_preserve_existing_and_other_adapters(delivery):
    root, invoke = delivery
    path = root / "AGENTS.md"
    original = b"project rules\r\nno trailing newline"
    path.write_bytes(original)
    invoke("sync")
    invoke("sync", "pi")
    assert invoke("sync", mode="external")["change"] == "remove"
    assert invoke("lookup") == ""
    assert invoke("lookup", "pi") == "search pi"
    invoke("remove", "pi")
    assert path.read_bytes() == original
    for mode in ("off", "external", "conflict"):
        assert invoke("sync", mode=mode)["change"] == "none"


def test_unsafe_registration_and_worktree(delivery):
    root, invoke = delivery
    for count in (-1, 2):
        invoke("sync", native=count, error=True)
    path = root / "AGENTS.md"
    assert not path.exists()
    other = root.parent / "foreign"
    other.mkdir()
    path.symlink_to(other / "AGENTS.md")
    invoke("sync", error=True)
    (root / ".github").symlink_to(other)
    invoke("sync", "copilot", error=True)
    assert not list(other.iterdir())
    path.unlink()
    invoke("sync")
    path.write_text(path.read_text().replace("Only", "Edited"))
    invoke("remove", error=True)
    assert "Edited" in path.read_text()
    (root / ".git").rmdir()
    invoke("sync", "claude", error=True)


@pytest.mark.skipif(not shutil.which("bun"), reason="OpenCode plugin requires Bun")
def test_opencode_main_only(tmp_path):
    plugin = ".opencode/plugins/session-context.ts"
    (tmp_path / plugin).parent.mkdir(parents=True)
    shutil.copy2(REPO / plugin, tmp_path / plugin)
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks/memory_discovery.py").write_text(
        "import sys,json\n"
        "event = json.load(sys.stdin)\n"
        "assert sys.argv[1:] == ['session-start','opencode']\n"
        "assert event['session_id']=='main' and event['source']=='startup'\n"
        "print('lookup')\n"
    )
    (tmp_path / "probe.ts").write_text("""
import { SessionContextPlugin } from "./.opencode/plugins/session-context.ts";
import assert from "node:assert/strict";
const directory = process.cwd();
let info = {id:"main",directory};
const client = {app:{log:async()=>{}},session:{get:async()=>({data:info})}};
const plugin = await SessionContextPlugin({client,directory});
const transform = plugin["experimental.chat.system.transform"];
const output = {system:[]};
await transform({},output);
await transform({sessionID:'other'},output);
info.parentID = "parent";
await transform({sessionID:'main'},output);
delete info.parentID;
info.directory = "/";
await transform({sessionID:'main'},output);
assert.deepEqual(output.system,[]);
info.directory = directory;
await transform({sessionID:'main'},output);
await transform({sessionID:'main'},output);
assert.deepEqual(output.system,['lookup']);
""")
    subprocess.run(["bun", "probe.ts"], cwd=tmp_path, timeout=15, check=True)


def test_shared_rollback_preserves_file_existence(delivery):
    root, invoke = delivery
    path = root / "AGENTS.md"
    for existed in (False, True):
        if existed:
            path.touch()
        invoke("sync", "codex")
        invoke("sync", "pi")
        invoke("remove", "codex")
        assert invoke("lookup", "pi") == "search pi"
        invoke("remove", "pi")
        assert path.exists() == existed


@pytest.mark.parametrize("native", [0, 1])
def test_invalid_config_never_removes_fallback(delivery, native):
    root, invoke = delivery
    path = root / "AGENTS.md"
    invoke("sync")
    original = path.read_bytes()
    invoke("sync", mode="invalid", native=native, error=True)
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "adapter,boundary,target",
    [
        ("copilot", ".github", ".github/copilot-instructions.md"),
        ("cursor", ".cursor", ".cursor/rules/dinostack-memory.mdc"),
        ("cursor", ".cursor/rules", ".cursor/rules/dinostack-memory.mdc"),
        ("kimi", ".kimi-code", ".kimi-code/AGENTS.md"),
    ],
)
def test_nested_project_boundaries(delivery, adapter, boundary, target):
    root, invoke = delivery
    marker = root / boundary / ".git"
    marker.mkdir(parents=True)
    invoke("sync", adapter, error=True)
    assert not (root / target).exists()
    marker.rmdir()
    invoke("sync", adapter)
    original = (root / target).read_bytes()
    marker.write_text("gitdir: elsewhere\n")
    for action in ("lookup", "status", "sync", "remove"):
        invoke(action, adapter, mode="off" if action == "sync" else "lookup", error=True)
        assert (root / target).read_bytes() == original
    marker.unlink()
    marker.symlink_to("missing")
    invoke("remove", adapter, error=True)
    assert (root / target).read_bytes() == original
