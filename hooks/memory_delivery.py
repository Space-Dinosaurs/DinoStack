"""Purpose: Project instruction fallback for harnesses without a usable startup registration.

Public API: fallback_status for ds-doctor and main for ds-memory-delivery.
Upstream deps: memory_discovery, memory_doctor and the Python standard library.
Downstream consumers: project instruction readers, ds-doctor.
Failure modes: refuse ambiguous ownership, modified blocks and unsafe paths.
Performance: one bounded instruction file per adapter, no note reads.
"""

import argparse
import json
import stat
import tempfile
from pathlib import Path

from memory_discovery import ADAPTERS, ERRORS, discovery_status, pointer, worktree

TARGETS = {
    "claude": "CLAUDE.md",
    "kimi": ".kimi-code/AGENTS.md",
    "gemini": "GEMINI.md",
    "copilot": ".github/copilot-instructions.md",
    "cursor": ".cursor/rules/dinostack-memory.mdc",
}
LIMIT = 1024 * 1024


def _block(adapter: str, created: bool) -> bytes:
    header = "---\nalwaysApply: true\n---\n" if adapter == "cursor" else ""
    scope = "a harness explicitly configured as generic" if adapter == "generic" else adapter
    return (
        f"{header}<!-- dinostack:memory:{adapter}:begin {'new' if created else 'existing'} -->\n"
        f"Only in the main session of {scope}, before project work, run "
        f"`ds-memory-delivery lookup --adapter {adapter}` once at the project root. "
        "Follow its lookup instructions if present. Report unavailable tools. "
        "Never scan unindexed notes.\n"
        f"<!-- dinostack:memory:{adapter}:end -->\n"
    ).encode()


def _read(root: Path, adapter: str) -> tuple[Path, bytes, str]:
    if adapter not in ADAPTERS:
        raise ValueError
    relative = Path(TARGETS.get(adapter, "AGENTS.md"))
    target = root / relative
    parent = root
    for part in relative.parts[:-1]:
        parent /= part
        try:
            info = parent.lstat()
        except FileNotFoundError:
            return target, b"", "absent"
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError
        try:
            (parent / ".git").lstat()
        except FileNotFoundError:
            continue
        raise ValueError  # Nested worktree, submodule or unexpected Git marker.
    try:
        info = target.lstat()
    except FileNotFoundError:
        return target, b"", "absent"
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        raise ValueError
    data = target.read_bytes()
    if data.count(f"<!-- dinostack:memory:{adapter}:".encode()) == 0:
        if adapter == "cursor" or data.startswith((b"---\n", b"---\r\n")):
            raise ValueError
        return target, data, "absent"
    if data.count(f"<!-- dinostack:memory:{adapter}:".encode()) == 2:
        for created in (True, False):
            if _block(adapter, created) in data:
                return target, data, "active"
    return target, data, "stale"


def fallback_status(root: Path, adapter: str) -> str:
    """Report physical registration independently of the current native owner."""
    try:
        return _read(root, adapter)[2]
    except (ValueError, OSError):
        return "unsafe"


def _write(target: Path, previous: bytes, adapter: str, enable: bool) -> None:
    if enable:
        data = _block(adapter, not target.exists()) + previous
    else:
        data = previous.replace(_block(adapter, True), b"").replace(_block(adapter, False), b"")
        # Several adapters may share an originally absent AGENTS.md.
        # Transfer responsibility for deleting it to a surviving block.
        if _block(adapter, True) in previous:
            if not data:
                target.unlink()
                return
            for sibling in sorted(ADAPTERS):
                if sibling not in TARGETS and _block(sibling, False) in data:
                    data = data.replace(_block(sibling, False), _block(sibling, True), 1)
                    break
    if len(data) > LIMIT:
        raise ValueError
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as fh:
        temporary = Path(fh.name)
        try:
            fh.write(data)
            fh.flush()
            if target.exists():
                temporary.chmod(stat.S_IMODE(target.stat().st_mode))
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check or reconcile project memory instructions at a Git root.")
    parser.add_argument("action", choices=("status", "lookup", "sync", "remove"))
    parser.add_argument("--adapter", required=True, choices=sorted(ADAPTERS))
    parser.add_argument("--write", action="store_true", help="apply sync or remove (dry run by default)")
    args = parser.parse_args()
    root = Path.cwd()
    adapter = args.adapter
    try:
        if worktree(str(root)) != root:
            parser.error("run from the project Git worktree root")
    except ERRORS:
        parser.error("run from the project Git worktree root")
    try:
        target, previous, state = _read(root, adapter)
        if state == "stale":
            raise ValueError
        count = 0
        if args.action != "remove":
            from memory_doctor import native_count

            count = native_count(adapter)
            if count not in (0, 1):
                raise ValueError
        if args.action == "lookup":
            if state == "active" and not count:
                instruction = pointer(root, adapter)
                if instruction:
                    print(instruction)
            return 0
        modes = set() if args.action == "remove" else set(discovery_status(root, adapter).values())
        if "invalid" in modes:
            parser.error("invalid memory configuration, leaving project instructions unchanged")
        enable = not count and bool(modes & {"lookup", "missing"})
        change = "none" if enable == (state == "active") else ("add" if enable else "remove")
        applied = args.action in ("sync", "remove") and args.write and change != "none"
        if applied:
            _write(target, previous, adapter, enable)
        print(
            json.dumps(
                {
                    "adapter": adapter,
                    "target": str(target.relative_to(root)),
                    "fallback": fallback_status(root, adapter),
                    "native_registrations": count if args.action != "remove" else None,
                    "change": change,
                    "applied": applied,
                }
            )
        )
        return 0
    except (ValueError, OSError, ImportError):
        parser.error("unsafe or ambiguous delivery configuration, check ds-doctor and managed markers")
