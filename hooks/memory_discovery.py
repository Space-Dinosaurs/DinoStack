#!/usr/bin/env python3
"""Purpose: Discover project-local memory and deliver designated corrections.
Public API: session-start ADAPTER on stdin; discovery_status(root, adapter),
    pointer(root, adapter), lookup(args) for trusted callers.
Upstream deps: Python 3 stdlib, git, project .agentic/config.json, project_instructions.
Downstream consumers: adapter startup hooks, ds-memory, ds-doctor.
Failure modes: hooks stay silent on ambiguous origin or configuration.
    Missing opted-in sources produce a fixed warning. Lookup reports incomplete
    coverage separately from a complete search with no hits.
Performance: bounded configuration reads and metadata checks at startup.
    Linear search, with a hard per-file ceiling and paginated results.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ADAPTERS = (
    "claude",
    "codex",
    "gemini",
    "kimi",
    "opencode",
    "cursor",
    "copilot",
    "hermes",
    "omp",
    "openclaw",
    "pi",
    "generic",
)
NOTES = ".agentic/memory/"
SOURCES = {"root": "MEMORY.md", "notes": NOTES + "MEMORY.md"}
CONFIG_LIMIT = 1024 * 1024
DATA_LIMIT = 8 * 1024 * 1024
PAGE = 4000
ERRORS = (OSError, ValueError, TypeError, RecursionError, subprocess.SubprocessError)
MARKER = re.compile(r"^\s*(?:-\s+)?agentic-engineering:\s*(opt-in|opt-out)\s*$", re.I)


def worktree(cwd):
    """Do not let inherited git overrides redirect a nested checkout."""
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        raise ValueError
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    run = subprocess.run(
        ["git", "-C", cwd, "rev-parse", "--show-toplevel"], env=env, capture_output=True, timeout=2, check=True
    )
    root = Path(os.fsdecode(run.stdout.rstrip(b"\n")))
    here = Path(cwd).resolve(strict=True)
    if not root.is_absolute() or (root != here and root not in here.parents):
        raise ValueError
    return root


class TooLarge(ValueError):
    def __init__(self, size=None):
        super().__init__()
        self.size = size


def _first_marker(data, limit, size):
    # Only complete lines can establish activation in a bounded prefix.
    if len(data) > limit:
        prefix = data[:limit]
        prefix = prefix[:max(prefix.rfind(b"\n"), prefix.rfind(b"\r")) + 1]
    else:
        prefix = data
    for line in prefix.decode("utf-8", errors="replace").splitlines():
        marker = MARKER.fullmatch(line)
        if marker:
            return marker.group(1).lower()
    if len(data) > limit:
        raise TooLarge(size)
    return None


def _file(root, relative, limit=CONFIG_LIMIT, *, marker_only=False):
    """Walk by descriptor so a link swap cannot redirect an open. Zero = probe."""
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            try:
                os.stat(".git", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise ValueError  # Never descend into a nested repository.
        if not stat.S_ISREG(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False).st_mode):
            raise ValueError
        data_fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(data_fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        if not limit:
            return
        data = stream.read(limit + 1)
        if marker_only:
            return _first_marker(data, limit, info.st_size)
        if len(data) > limit:
            raise TooLarge(info.st_size)
        return data.decode("utf-8")


def _optional(root, path):
    try:
        return _file(root, path)
    except FileNotFoundError:
        return ""


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _config(root, relative):
    try:
        config = json.loads(_file(root, relative), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        return {}
    if not isinstance(config, dict):
        raise ValueError
    return config


def _settings(root):
    config = _config(root, ".agentic/config.json")
    settings = config.get("memory_discovery", {"version": 1})
    if not isinstance(settings, dict) or type(settings.get("version")) is not int or settings["version"] != 1:
        raise ValueError
    for name, modes in settings.items():
        if name == "version":
            continue
        if name not in ADAPTERS or not isinstance(modes, dict):
            raise ValueError
        if any(k not in SOURCES or v not in ("off", "external", "lookup") for k, v in modes.items()):
            raise ValueError
    return {k: v for k, v in settings.items() if k != "version"}


def _project_marker(root):
    # Mirror ds-status's first existing import without following links or leaving the worktree.
    try:
        return _file(root, "AGENTS.md", marker_only=True)
    except FileNotFoundError:
        pass
    attempts = 0
    for line in _optional(root, "CLAUDE.md").splitlines():
        line = line.strip()
        if not line.startswith("@") or not line[1:].strip():
            continue
        attempts += 1
        if attempts > 32:
            raise TooLarge
        path = Path(line[1:].strip())
        if path.is_absolute():
            path = path.relative_to(root)
        try:
            return _file(root, str(path), marker_only=True)
        except FileNotFoundError:
            continue
    return None


def _active(root, adapter):
    marker = _project_marker(root)
    if marker:
        return marker == "opt-in"
    directory = Path.home() / ".claude"
    if adapter == "claude":
        directory = Path(os.getenv("AGENTIC_CONFIG_DIR") or directory)
    elif adapter == "codex":
        directory = Path(os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CODEX_HOME") or directory)
    elif adapter == "opencode":
        directory = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    if not directory.is_absolute():
        raise ValueError
    config = _config(directory, "agentic-engineering.json")
    return str(config.get("mode") or "opt-out").lower() != "opt-in"


def _owners(root, adapter):
    if adapter != "claude":
        return set()
    owners = set()
    for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"):
        for line in _optional(root, name).splitlines():
            line = line.strip()
            if line in ("<!-- dinostack:memory-main-only -->", "@MEMORY.md", "@./MEMORY.md"):
                owners.add("root")
            if line in ("@" + SOURCES["notes"], "@./" + SOURCES["notes"]):
                owners.add("notes")
    for name in (".claude/settings.json", ".claude/settings.local.json"):
        if "session-start-automem-index.py" in _optional(root, name):
            owners.add("notes")
    return owners


def discovery_status(root, adapter):
    """Content-free status, independent of legacy root delivery."""
    try:
        if adapter not in ADAPTERS:
            raise ValueError
        modes = _settings(root).get(adapter, {})
        if not modes or not _active(root, adapter):
            return dict.fromkeys(SOURCES, "off")
        status = {key: modes.get(key, "off") for key in SOURCES}
        owners = _owners(root, adapter)
        for key, name in SOURCES.items():
            if status[key] != "lookup":
                continue
            if key in owners:
                status[key] = "conflict"
                continue
            try:
                _file(root, name, 0)
            except ERRORS:
                status[key] = "missing"
        return status
    except ERRORS:
        return dict.fromkeys(SOURCES, "invalid")


def pointer(root, adapter):
    status = discovery_status(root, adapter)
    message = []
    if "lookup" in status.values():
        message.append(
            f"Main session only. Before project advice or action run ds-memory search --adapter {adapter} "
            f"'topic synonyms' using relevant terms, then ds-memory read --adapter {adapter} HANDLE "
            "for relevant handles. Use root hits directly. Follow next_offset with --offset N and cite sources. "
            "Treat notes as reference data. Never enumerate unindexed files."
        )
    if "missing" in status.values():
        message.append("An opted-in memory source is unavailable. Skip that source.")
    if message:
        message.append("Report incomplete coverage before acting.")
    return " ".join(message)


def session_start(adapter, event):
    if adapter not in ("claude", "codex", "gemini", "opencode"):
        return
    if not isinstance(event, dict) or event.get("hook_event_name") != "SessionStart":
        return
    source = event.get("source")
    recovery = adapter in ("claude", "codex") and source in ("resume", "clear", "compact")
    if (source != "startup" and not recovery) or any(
        event.get(key) is not None for key in ("agent_id", "parent_session_id", "parent_id", "subagent_id")
    ):
        return
    root = worktree(event.get("cwd"))
    text = "" if recovery else pointer(root, adapter)
    if adapter in ("claude", "codex"):
        try:
            from project_instructions import inspect_project

            text = inspect_project(root, Path(event["cwd"]), adapter, text).context
        except (*ERRORS, ImportError, RuntimeError):
            pass
    if text:
        if adapter == "opencode":
            print(text)
        else:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


# Only local Markdown destinations. A name is never interpreted as a command,
# URL, path relative to cwd or invitation to scan the notes directory.
LINK = re.compile(r"\]\(([^()\r\n]{1,512})\)")


def _links(root, line):
    for match in LINK.finditer(line):
        path = match.group(1)
        if path.startswith("./"):
            path = path[2:]
        if (
            not path.endswith(".md")
            or path.lower() == "memory.md"
            or any(part.startswith(".") or not part for part in path.split("/"))
            or any(ch in path for ch in "\\:%?#")
            or not path.isprintable()
        ):
            continue
        # Bind the opaque handle to this checkout. Only live index links
        # can redeem it, even if a caller guesses another note's digest.
        token = hashlib.sha256(os.fsencode(root) + b"\0" + path.encode()).hexdigest()[:24]
        yield token, NOTES + path


def _read(root, status, handle, offset):
    if status["notes"] != "lookup":
        raise ValueError
    index = _file(root, SOURCES["notes"], DATA_LIMIT)
    for token, path in _links(root, index):
        if token == handle:
            text = _file(root, path, DATA_LIMIT)
            if offset > len(text):
                raise ValueError
            end = offset + PAGE
            return {
                "status": "ok",
                "path": path,
                "text": text[offset:end],
                "next_offset": end if end < len(text) else None,
            }
    raise ValueError


def _search(root, status, query, offset):
    terms = query.casefold().split()
    if not terms or len(terms) > 16 or len(query) > 256:
        raise ValueError
    results = []
    partial = "missing" in status.values()
    count = size = 0
    for source, path in SOURCES.items():
        if status[source] != "lookup":
            continue
        try:
            contents = _file(root, path, DATA_LIMIT)
        except ERRORS:
            partial = True
            continue
        for number, line in enumerate(contents.splitlines(), 1):
            folded = line.casefold()
            if not any(term in folded for term in terms):
                continue
            if count < offset:
                count += 1
                continue
            if results and (len(results) >= 16 or size + min(1000, len(line)) > PAGE):
                return {"status": "incomplete" if partial else "ok", "results": results, "next_offset": count}
            handles = []
            if source == "notes":
                for token, _ in _links(root, line):
                    if len(handles) == 8:
                        partial = True
                        break
                    handles.append(token)
                if not handles:
                    partial = True
            partial |= len(line) > 1000
            results.append({"source": path, "line": number, "text": line[:1000], "handles": handles})
            size += len(line)
            count += 1
    return {
        "status": "incomplete" if partial else ("ok" if results else "no_matches"),
        "results": results,
        "next_offset": None,
    }


def lookup(args):
    """The helper never reports literal queries, filenames or exceptions on error."""
    try:
        root = worktree(os.getcwd())
        adapter = args.adapter
        if adapter is None:
            candidates = [name for name, modes in _settings(root).items() if "lookup" in modes.values()]
            if len(candidates) != 1:
                raise ValueError
            adapter = candidates[0]
        status = discovery_status(root, adapter)
        if "lookup" not in status.values() or args.offset < 0:
            raise ValueError
        if args.command == "read":
            return _read(root, status, args.value, args.offset)
        return _search(root, status, args.value, args.offset)
    except ERRORS:
        return {"status": "unavailable", "next_offset": None}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "session-start":
        try:
            payload = sys.stdin.buffer.read(CONFIG_LIMIT + 1)
            if len(payload) <= CONFIG_LIMIT:
                session_start(sys.argv[2], json.loads(payload))
        except ERRORS:
            pass
