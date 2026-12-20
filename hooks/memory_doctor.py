"""Read-only registration checks shared by ds-doctor and ds-memory-delivery."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path


def _load(path: Path) -> dict:
    if path.exists() and not path.is_file():
        raise ValueError
    try:
        data = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    if path.suffix == ".toml":
        import tomllib

        return tomllib.loads(data)
    return json.loads(data)


def _config_dir(name: str, variable: str) -> Path:
    for key in ("AGENTIC_CONFIG_DIR", variable):
        value = os.environ.get(key, "").strip()
        if value:
            return Path(value).expanduser().absolute()
    return Path.home() / name


def _registered(command: str, adapter: str, settings: Path, lifecycle: bool = False) -> bool:
    if adapter == "codex":
        if not settings.is_symlink() or '/hooks/memory-discovery.sh"' not in command:
            return False
        if not (command.startswith('bash "$(dirname ') or 'exec bash "$s"' in command):
            return False
        base = settings.resolve().parent.parent
        return ((base / "hooks/memory-discovery.sh").is_file()
                and (base.parent / "hooks/memory_discovery.py").is_file()
                and (not lifecycle or (base.parent / "hooks/project_instructions.py").is_file()))
    if "memory_discovery.py" not in command:
        return False
    tokens = shlex.split(command)
    for i, token in enumerate(tokens):
        if (i and tokens[i - 1] == "python3" and token.endswith("/hooks/memory_discovery.py")
                and tokens[i + 1:i + 3] == ["session-start", adapter]
                and Path(token).is_absolute() and Path(token).is_file()):
            return not lifecycle or Path(token).with_name("project_instructions.py").is_file()
    return False


def native_count(adapter: str, lifecycle: bool = False) -> int:
    """Count present startup targets. Return -1 for unknown. Trust is a runtime decision."""
    try:
        home = Path.home()
        if adapter == "opencode":
            plugin = home / ".config/opencode/plugins/session-context.ts"
            if not plugin.is_file():
                return 0
            code = plugin.read_text(encoding="utf-8")
            engine = plugin.resolve().parents[2] / "hooks/memory_discovery.py"
            return int("memory_discovery.py" in code
                       and "experimental.chat.system.transform" in code and engine.is_file())
        if adapter == "claude":
            settings = _config_dir(".claude", "CLAUDE_CONFIG_DIR") / "settings.json"
        elif adapter == "codex":
            directory = _config_dir(".codex", "CODEX_HOME")
            settings = directory / "hooks.json"
            features = _load(directory / "config.toml").get("features", {})
            if features.get("hooks", features.get("codex_hooks")) is False:
                return 0
        elif adapter == "gemini":
            settings = home / ".gemini/settings.json"
        else:
            return 0

        config = _load(settings)
        if config.get("disableAllHooks") or config.get("tools", {}).get("enableHooks") is False:
            return 0
        groups = config.get("hooks", {}).get("SessionStart", [])
        matchers = ("", "*") if lifecycle else ("", "*", "startup", "^startup$")
        return sum(_registered(hook.get("command", ""), adapter, settings, lifecycle)
                   for group in groups if group.get("matcher", "") in matchers
                   for hook in group.get("hooks", []) if hook.get("type") == "command")
    except (AttributeError, ImportError, IndexError, OSError, RuntimeError, TypeError, ValueError):
        return -1


def delivery(states: dict, native: int, fallback: str) -> str:
    sources = set(states.values())
    if "conflict" in sources or native > 1 or (native == 1 and fallback == "active"):
        return "conflict"
    if "lookup" not in sources:
        if sources & {"invalid", "missing"}:
            return "unavailable"
        return "external" if "external" in sources else "off"
    if native < 0:
        return "unknown"
    if native == 1:
        return "native"
    return "fallback" if fallback == "active" else "unavailable"


def _instructions(doc, root: Path, cwd: Path) -> None:
    from memory_discovery import ERRORS, pointer
    from project_instructions import inspect_project

    for adapter in ("claude", "codex"):
        try:
            report = inspect_project(root, cwd, adapter, pointer(root, adapter))
            startup = native_count(adapter)
            lifecycle = native_count(adapter, lifecycle=True)
            report.details.extend((f"startup={startup} lifecycle={lifecycle}", "receipt=unverified"))
            if report.required and (startup != 1 or lifecycle != 1):
                report.issue = True
                report.details.append("check installation and hook trust")
            emit = doc.warn if report.issue else doc.ok
            emit("project_instructions", " ".join(report.details))
        except (*ERRORS, RuntimeError):
            doc.warn("project_instructions", f"{adapter} inspection unavailable")


def check_project(doc, cwd: Path) -> None:
    from memory_delivery import fallback_status
    from memory_discovery import ADAPTERS, ERRORS, _settings, discovery_status, worktree

    kind = "memory_discovery"
    try:
        root = worktree(str(cwd))
    except ERRORS:
        doc.skip(kind, "unavailable", "no project worktree")
        return
    _instructions(doc, root, cwd)
    try:
        configured = _settings(root)
        for adapter in ADAPTERS:
            if adapter not in configured:
                continue
            fallback = fallback_status(root, adapter)
            states = discovery_status(root, adapter)
            native = native_count(adapter)
            mode = delivery(states, native, fallback)
            count = "unknown" if native < 0 else str(native)
            issue = (mode in {"unavailable", "conflict", "unknown"}
                     or fallback in {"unsafe", "stale"}
                     or (fallback == "active" and mode != "fallback")
                     or any(state in {"invalid", "missing"} for state in states.values()))
            message = (f"{adapter} root={states['root']} notes={states['notes']} "
                       f"native={count} fallback={fallback} delivery={mode} trust=unverified")
            if issue:
                doc.warn(kind, message + " - check source ownership and ds-memory-delivery status")
            else:
                doc.ok(kind, message)
    except ERRORS:
        doc.warn(kind, "invalid or inaccessible project memory configuration")
