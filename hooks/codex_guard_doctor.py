"""Diagnose Codex continuation wiring without invoking a client or trusting hooks.

Public API: check_project(doc, cwd). Never present static readiness as enforcement.
Upstream deps: Codex adapter definitions, project guard and selected profile.
Downstream consumers: ds-doctor (advisory even with --fix).
Failure modes: report incomplete inspection without leaking profile or project data.
Performance: two event registrations, four small file comparisons, no transcript.
"""

from __future__ import annotations

import os
from pathlib import Path

from codex_continuation import guard_enabled, guard_observation
from memory_discovery import ERRORS, worktree
from memory_doctor import _load

SOURCE = Path(__file__).resolve().parents[1]
KIND = "codex_continuation"
EVENTS = {"UserPromptSubmit": "continuation-submit.sh", "Stop": "continuation-stop.sh"}


def _commands(config, event, filename):
    return [
        (group.get("matcher"), command)
        for group in config.get("hooks", {}).get(event, [])
        for command in group.get("hooks", [])
        if filename in command.get("command", "")
    ]


def _registration(actual, expected, event, filename):
    matches = _commands(actual, event, filename)
    if not matches:
        return "missing"
    if len(matches) > 1:
        return "duplicate"
    if matches != _commands(expected, event, filename):
        return "changed"
    return "current"


def _snapshot(installed: Path) -> str:
    # The commands locate their snapshot by resolving the hooks.json symlink.
    base = installed.resolve().parents[2]
    for rel in [
        *(f".codex/hooks/{name}" for name in EVENTS.values()),
        "hooks/codex_continuation.py",
        "hooks/memory_discovery.py",
    ]:
        actual = base / rel
        expected = SOURCE / rel
        if not actual.is_file():
            return "missing"
        if actual.stat().st_size != expected.stat().st_size or actual.read_bytes() != expected.read_bytes():
            return "stale"
    return "current"


def check_project(doc, cwd: Path) -> None:
    try:
        root = worktree(str(cwd))
    except ERRORS:
        doc.skip(KIND, "unavailable", "no project worktree")
        return
    if not guard_enabled(root):
        reason = "environment override" if os.getenv("AE_ABDICATION_GUARD_DISABLE") == "1" else "project or profile"
        doc.skip(KIND, "enabled=false", reason)
        return
    try:
        profile = Path(os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CODEX_HOME") or Path.home() / ".codex")
        # A registered command cannot track turns in a profile the guard refuses.
        if not profile.is_absolute() or profile.is_symlink():
            raise ValueError
        if profile.exists():
            info = profile.stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o022 or not profile.is_dir():
                doc.warn(KIND, "enabled=true profile=unsafe trust=unverified - check Codex profile permissions")
                return
        installed = profile / "hooks.json"
        config = _load(installed)
        defaults = _load(SOURCE / ".codex/config/hooks.json")
        features = _load(profile / "config.toml").get("features", {})
        disabled = config.get("disableAllHooks") or features.get("hooks", features.get("codex_hooks")) is False
        submit, stop = [_registration(config, defaults, event, name) for event, name in EVENTS.items()]
        snapshot = _snapshot(installed) if installed.is_file() else "missing"
        observed = guard_observation(root)
    except (*ERRORS, AttributeError, ImportError, RuntimeError, IndexError):
        doc.warn(KIND, "enabled=true wiring=unknown trust=unverified - check Codex configuration")
        return
    ready = not disabled and submit == stop == snapshot == "current"
    detail = (
        f"enabled=true hooks={'disabled' if disabled else 'not-disabled'} submit={submit} stop={stop} "
        f"snapshot={snapshot} trust=unverified observed={observed}"
    )
    if ready:
        doc.ok(KIND, detail)
    else:
        doc.warn(KIND, detail + " - check hook settings and re-run the Codex installer")
