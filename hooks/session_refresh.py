"""Purpose: Request explicit full or automatic selective DinoStack rereads.
Public API: refresh handles the explicit prompt. changed_sections handles metadata changes.
Upstream deps: memory_discovery, snapshot metadata, installed skill and ds-status.
Downstream consumers: skill-auto-load-check.sh and codex_continuation.py.
Failure modes: Inactive projects and unresolved installs emit no instruction.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import runpy
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from memory_discovery import ERRORS, worktree


def _installed_skill(adapter: str, cwd: str) -> tuple[Path, Path] | None:
    snapshot = Path(__file__).resolve().parents[1]
    metadata = snapshot / ".snapshot-meta.json"
    repo = Path(json.loads(metadata.read_bytes())["source_repo_dir"]) if metadata.exists() else snapshot
    if not repo.is_absolute() or not (repo / "content/SKILL.md").is_file():
        return None
    home = Path.home()
    resolver = repo / "bin/ds-status"
    if adapter == "codex":
        skill = home / ".agents/skills/dinostack-codex/SKILL.md"
        expected = repo / ".codex/skills/dinostack-codex/SKILL.md"
    else:
        shared = Path(os.getenv("AGENTIC_CONFIG_DIR") or home / ".claude")
        profile = Path(os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CLAUDE_CONFIG_DIR") or shared)
        if not shared.is_absolute() or not profile.is_absolute():
            return None
        skill = profile / "skills/dinostack/SKILL.md"
        expected = repo / ".claude/skills/dinostack/SKILL.md"
    if not skill.is_file() or skill.resolve(strict=True) != expected or resolver.resolve(strict=True) != resolver:
        return None
    if adapter == "codex":
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "PYTHON"))}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        result = subprocess.run(
            [resolver, "--codex", "--json"], cwd=cwd, capture_output=True, timeout=3, check=True, env=env,
        )
        status = json.loads(result.stdout)
    else:
        # The CLI treats AGENTIC_CONFIG_DIR as a Codex profile. Use its resolver
        # directly so Claude's explicit profile and imported markers both apply.
        status_api = runpy.run_path(str(resolver))
        config, source = status_api["_load_config"](shared / "agentic-engineering.json")
        if source != "found":
            return None
        try:
            root = worktree(cwd)
        except subprocess.CalledProcessError:
            root = Path(cwd)
        marker = status_api["_resolve_agents_md"](root)
        status = status_api["_resolve"](config, status_api["_scan_agents_md"](marker))
    return (skill, expected.parent) if status["active"] is True else None


def _sections(path):
    with path.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if not data or len(data) > 1024 * 1024:
        raise ValueError
    lines = data.splitlines(keepends=True)
    starts = [0]
    fence = None
    for index, line in enumerate(lines):
        if fence:
            if fence.fullmatch(line.rstrip()):
                fence = None
            continue
        match = re.match(rb" {0,3}(\x60{3,}|~{3,})", line)
        if match:
            marker = match[1]
            fence = re.compile(rb" {0,3}" + marker + marker[:1] + rb"*")
        elif index and re.match(rb" {0,3}##(?:\s|$)", line):
            starts.append(index)
    starts.append(len(lines))
    return [[start + 1, end, hashlib.sha256(b"".join(lines[start:end]).rstrip()).hexdigest()]
            for start, end in zip(starts, starts[1:])]


def _changes(files, old, new):
    if not isinstance(old, list) or len(old) != len(new):
        return ""
    seen = set()
    updates = []
    for file, before, after in zip(files, old, new):
        if not isinstance(before, list) or not before:
            return ""
        line = 1
        for start, end, digest in before:
            if (type(start) is not int or type(end) is not int or start != line or not start <= end <= 1048576
                    or not re.fullmatch("[0-9a-f]{64}", digest)):
                return ""
            line = end + 1
        changes = SequenceMatcher(None, [row[2] for row in before], [row[2] for row in after], autojunk=False)
        for tag, a, b, c, d in changes.get_opcodes():
            if tag == "equal":
                continue
            if tag == "delete" or b - a > d - c:
                updates.append(f"Retire superseded previous lines {before[a][0]}-{before[b - 1][1]} of {json.dumps(file)}.")
            for start, end, digest in after[c:d]:
                if digest not in seen:
                    updates.append(f"Reread {json.dumps(file)} lines {start}-{end}.")
                    seen.add(digest)
    if not updates:
        return ""
    return (
        "DinoStack guidance changed. " + " ".join(updates)
        + " Apply only these changes prospectively within host and user instructions. "
        "Handle the current request normally. Preserve assignments, approvals, pauses and running workers. "
        "Do not rerun startup, install updates, resume paused work or add a refresh report."
    )


def changed_sections(adapter, cwd, path, files, manual):
    from codex_continuation import _lock, _save
    from lib.refresh_probe import cached, stamps

    installed = manual or _installed_skill(adapter, cwd)
    if not installed or installed[0] != Path(files[0]):
        return ""
    root = installed[1]
    expected = [root / "SKILL.md", root / "METHODOLOGY.md"]
    if adapter == "codex":
        expected.extend(root.parents[2] / "content/rules" / name for name in ("code-standards.md", "conventions.md"))
    cache = Path(path)
    with _lock(cache, create=True):
        previous = cached(cache)
        current = stamps(files)
        if previous.get("stamps") == current:
            return ""
        if any(Path(file).resolve(strict=True) != target or not target.is_file()
               for file, target in zip(files, expected)):
            return ""
        sections = [_sections(target) for target in expected]
        state = {"version": 1, "stamps": current, "sections": sections}
        if stamps(files) != current or len(json.dumps(state)) > 65536:
            return ""
        try:
            result = "" if manual else _changes(files, previous.get("sections"), sections)
        except (TypeError, ValueError):
            result = ""
        _save(cache, state)
        return result


def refresh(adapter: str, event: dict[str, Any]) -> dict[str, Any] | None:
    """None leaves normal handling in place. An empty response consumes a disabled refresh."""
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or prompt.strip().casefold() != "dinostack refresh":
        return None
    cwd = event.get("cwd")
    if (
        event.get("hook_event_name") != "UserPromptSubmit"
        or any(event.get(k) is not None for k in ("agent_id", "parent_session_id", "parent_id", "subagent_id"))
        or not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd)
    ):
        return {}
    try:
        installed = _installed_skill(adapter, cwd)
    except (*ERRORS, KeyError, RuntimeError, ImportError):
        return {}
    if installed is None:
        return {}
    skill, _ = installed
    try:
        from lib.refresh_probe import probe

        probe(adapter, event, manual=installed)
    except Exception:
        pass
    roles = "ds-codex-dispatch" if adapter == "codex" else "the installed skill's commands and agents directories"
    text = (
        f"DinoStack refresh for this conversation only. Reread {json.dumps(str(skill))} directly from disk now, "
        "including its required rules and applicable workflow references. Apply the current guidance prospectively "
        f"within host and user instructions. For future commands and roles read current sources via {roles}. "
        "Preserve the assignment, progress, approvals, pauses and running workers. Do not rerun startup actions, "
        "install, update, modify state or resume work. Report only what you actually read and any missing, stale "
        "or unavailable resources, then stop."
    )
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}
