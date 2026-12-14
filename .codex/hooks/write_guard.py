"""Limit native Codex patches to conductor exemptions or a bound worker checkout."""

import json
import re
import runpy
import subprocess
from pathlib import Path

CAPTURE_PATHS = {
    "learning-extractor": {".agentic/learnings.md"},
    "learnings-agent": {".agentic/learnings.md", "MEMORY.md", ".agentic/memory-capture-inbox.md"},
    "wrap-ticket": {"MEMORY.md", ".agentic/memory-capture-inbox.md", ".agentic/_wrap.md",
                    "decisions.md", "docs/decisions.md"},
}


def targets(event):
    command = event["tool_input"]["command"]
    if not isinstance(command, str) or event.get("tool_target_is_remote"):
        raise ValueError("expected a local apply_patch command")
    lines = command.replace("\r\n", "\n").strip("\n").split("\n")
    if lines[:1] != ["*** Begin Patch"] or lines[-1:] != ["*** End Patch"]:
        raise ValueError("malformed patch envelope")
    paths = set()
    previous = None
    for line in lines[1:-1]:
        header = re.fullmatch(r"\*\*\* (Add File|Delete File|Update File|Move to): ([^\r\x00]+)", line)
        if header:
            action, name = header.groups()
            if action == "Move to" and previous != "Update File":
                raise ValueError("move without source")
            path = Path(event["cwd"]) / name
            if name.strip() != name or ".." in path.parts or not path.is_absolute():
                raise ValueError("ambiguous patch path")
            # Checking only the resolved name misses a delete or move of the symlink itself.
            if path.resolve() != path or (path.is_file() and path.stat().st_nlink > 1):
                raise ValueError(f"ambiguous patch alias {path}")
            paths.add(path)
            previous = action
        elif not paths or (line.lstrip().startswith("***") and line != "*** End of File"):
            raise ValueError("unrecognized patch header")
        else:
            previous = None
    if not paths:
        raise ValueError("patch has no file targets")
    return paths


def check(event, status, helpers, read_only, project_capture):
    if not status["active"]:
        return
    paths = targets(event)
    project = Path(status["project_dir"]).resolve(strict=True)
    role = event.get("agent_type")
    if "agent_id" in event or "agent_type" in event:
        if not event.get("agent_id") or not role or role in read_only:
            raise ValueError("read-only or unidentified agent cannot patch files")
        if role in project_capture:
            for path in paths:
                relative = path.relative_to(project).as_posix()
                if relative not in CAPTURE_PATHS[role] and not (
                    role == "wrap-ticket" and re.fullmatch(r"docs/adr/\d+-[\w-]+\.md", relative) and not path.exists()
                ):
                    raise ValueError(f"{role} cannot edit {path}")
            return
        result = subprocess.run([helpers / "ds-codex-dispatch", "worker-checkout"], input=json.dumps(event),
                                text=True, cwd=event["cwd"], capture_output=True, timeout=5)
        if result.returncode:
            raise ValueError(result.stderr.strip() or "worker reservation unavailable")
        root = Path(result.stdout.rstrip("\n"))
        for path in paths:
            if root not in path.parents or any(p.casefold() == ".git" for p in path.relative_to(root).parts):
                raise ValueError(f"worker may only patch files in {root}")
        return

    classifier = runpy.run_path(str(Path(__file__).resolve().parents[2] / "hooks/enforce-shippable-edit.py"))
    for path in paths:
        if project not in path.parents:
            continue
        parts = path.relative_to(project).parts
        if tuple(p.casefold() for p in parts[:2]) in {(".agentic", "worktrees"), (".claude", "worktrees")}:
            raise ValueError("conductor cannot patch a worker checkout")
        if (parts[0] == ".agentic" or parts[:2] == ("docs", "planning")
                or path.name in classifier["INSTRUCTION_LAYER_BASENAMES"]
                or classifier["_is_ignored_untracked"](str(path), str(project))):
            continue
        raise ValueError(f"delegate shippable edit {path} to an isolated engineer")
