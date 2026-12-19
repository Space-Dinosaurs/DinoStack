"""Purpose: Request a disk reread for one explicit DinoStack refresh.
Public API: refresh(adapter, event) returns hook output or None for ordinary prompts.
Upstream deps: memory_discovery, snapshot metadata, installed skill and ds-status.
Downstream consumers: skill-auto-load-check.sh and codex_continuation.py.
Failure modes: Inactive projects and unresolved installs emit no instruction.
"""

from __future__ import annotations

import json
import os
import runpy
import subprocess
from pathlib import Path
from typing import Any

from memory_discovery import ERRORS, worktree


def _installed_skill(adapter: str, cwd: str) -> Path | None:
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
    return skill if status["active"] is True else None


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
        skill = _installed_skill(adapter, cwd)
    except (*ERRORS, KeyError, RuntimeError, ImportError):
        return {}
    if skill is None:
        return {}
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
