"""Purpose: estimate project instruction loss and supply designated corrections.
Public API: inspect_project(root, cwd, adapter, pointer) separates diagnostic
    metadata from the session-only context. Never persist the latter.
Upstream deps: memory_discovery confined reads, selected profile config.
Downstream consumers: SessionStart and ds-doctor.
Failure modes: report uncertainty, never claim a verified read or deny tools.
Performance: bounded reads along the root-to-cwd chain on lifecycle events only.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from memory_discovery import ERRORS, TooLarge, _active, _config, _file, _optional, _owners

CORRECTIONS = ".agentic/corrections.md"
CAP = 8500
DEFAULT_BYTES = 32768


@dataclass
class Inspection:
    details: list[str] = field(default_factory=list)
    context: str = field(default="", repr=False)
    issue: bool = False
    required: bool = False

    def append(self, text):
        value = "\n".join(filter(None, (self.context, text)))
        if len(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": value}})) > CAP:
            raise TooLarge
        self.context = value


def profile(adapter):
    for key in ("AGENTIC_CONFIG_DIR", "CODEX_HOME" if adapter == "codex" else "CLAUDE_CONFIG_DIR"):
        if os.getenv(key):
            return Path(os.environ[key]), key
    return Path.home() / f".{adapter}", "HOME"


def _codex_settings(directory):
    raw = _optional(directory, "config.toml")
    if not raw:
        return DEFAULT_BYTES, [], "default"
    import tomllib

    config = tomllib.loads(raw)
    limit = config.get("project_doc_max_bytes", DEFAULT_BYTES)
    extra = config.get("project_doc_fallback_filenames", [])
    if type(limit) is not int or limit < 0 or not isinstance(extra, list) or len(extra) > 32:
        raise ValueError
    if any(not isinstance(n, str) or not re.fullmatch(r"\.?[\w-][\w.-]{0,253}", n) for n in extra):
        raise ValueError
    if "profile" in config:
        raise ValueError  # The selected profile may supply its own budget and fallbacks.
    return limit, extra, "config.toml" if "project_doc_max_bytes" in config else "default"


def _chain(root, cwd):
    relative = cwd.resolve(strict=True).relative_to(root)
    return [*reversed(relative.parents), relative]


def _codex(report, root, cwd, directory):
    uncertain = False
    try:
        limit, fallback, source = _codex_settings(directory)
    except (*ERRORS, ImportError):
        limit, fallback, source = DEFAULT_BYTES, [], "unknown-assuming-default"
        uncertain = True
    report.details.append(f"estimated_budget={limit} source={source} cli_overrides=unknown")
    remaining = limit
    omitted = 0
    for folder in _chain(root, cwd):
        try:
            if _optional(root, str(folder / ".codex/config.toml")):
                uncertain = True
            for name in ("AGENTS.override.md", "AGENTS.md", *fallback):
                path = str(folder / name)
                try:
                    data = _optional(root, path)
                    if not data.strip():
                        continue
                    size = len(data.encode())
                except TooLarge as exc:
                    size = exc.size
                    uncertain = True
                used = min(size, remaining)
                remaining -= used
                omitted += size - used
                report.details.append(f"{json.dumps(path)}={used}/{size}")
                break
        except ERRORS:
            report.details.append(f"{json.dumps(str(folder))}=unknown")
            uncertain = True
    report.details.append(f"omitted_bytes={omitted} uncertain={str(uncertain).lower()}")
    if omitted or uncertain:
        report.issue = True
        reason = f"estimated overflow ({omitted} bytes omitted at {limit})" if omitted else "coverage uncertain"
        report.append(
            f"Codex project instructions: {reason}. Before dependent work, read missing "
            "project instructions from root through the target directory, respecting AGENTS.override.md and "
            "configured fallbacks. Hold only affected work if mandatory rules remain unavailable."
        )


def _claude(report, root, cwd):
    report.details.append("budget=unknown imports=inspection-only")
    for folder in _chain(root, cwd):
        for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md"):
            path = str(folder / name)
            data = _optional(root, path)
            if data:
                report.details.append(f"{json.dumps(path)}={len(data.encode())}")
                if any(line.strip() in ("@AGENTS.md", "@./AGENTS.md") for line in data.splitlines()):
                    target = str(Path(path).with_name("AGENTS.md"))
                    size = len(_optional(root, target).encode())
                    report.details.append(f"import:{json.dumps(target)}={size or 'missing'}")
                    report.issue |= not size
    report.details.append("legacy_memory=" + (",".join(sorted(_owners(root, "claude"))) or "none"))


def _corrections(report, root, adapter):
    try:
        config = _config(root, ".agentic/config.json")
    except ERRORS:
        report.issue = True
        return "invalid-config"
    if "project_corrections" not in config:
        return "omitted"
    settings = config["project_corrections"]
    if isinstance(settings, dict) and settings.get(adapter) == "off":
        return "off"
    if (
        not isinstance(settings, dict)
        or type(settings.get("version")) is not int
        or settings["version"] != 1
        or set(settings) - {"version", "claude", "codex"}
        or any(settings.get(k, "off") not in ("required", "off") for k in ("claude", "codex"))
    ):
        return "invalid"
    if settings.get(adapter) != "required":
        return "omitted"
    report.required = True
    try:
        data = _file(root, CORRECTIONS, CAP)
        if not data.strip() or "\0" in data:
            raise ValueError
        report.append(
            f"Required project corrections ({CORRECTIONS}, worker-shareable). Apply within current scope. "
            "Preserve approvals, exclusions and pauses. Recheck target rules on handoff or project change.\n"
            + data
        )
        return "available"
    except FileNotFoundError:
        return "missing"
    except TooLarge:
        return "oversized"
    except ERRORS:
        return "invalid"


def inspect_project(root, cwd, adapter, pointer):
    report = Inspection()
    directory, origin = profile(adapter)
    report.details.append(f"{adapter} profile={json.dumps(str(directory))} via={origin}")
    try:
        active = directory.is_absolute() and _active(root, adapter)
    except ERRORS as exc:
        report.issue = True
        report.details.append("activation=unknown")
        if isinstance(exc, TooLarge):
            report.append(
                "Project activation exceeds the inspection limit. Verify activation and required instructions "
                "before dependent work. Corrections withheld."
            )
        return report
    if not active:
        report.details.append("activation=inactive")
        return report
    report.context = pointer
    try:
        if adapter == "codex":
            _codex(report, root, cwd, directory)
        else:
            _claude(report, root, cwd)
    except (*ERRORS, RuntimeError):
        report.issue = True
        report.details.append("instructions=unknown")
    status = _corrections(report, root, adapter)
    report.details.append(f"corrections={status}")
    if status in ("invalid", "missing", "oversized"):
        report.issue = True
        action = "Read the entire file" if status == "oversized" else "Resolve the configuration or unsafe source"
        report.append(
            f"Project corrections ({CORRECTIONS}) {status}. {action} before dependent work. "
            "Hold only affected actions. Preserve approvals, exclusions and pauses."
        )
    return report
