"""Keep resolver and Markdown imports off the ordinary prompt path."""

import json
import os
import stat


def stamps(files):
    return [[s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] for s in map(os.stat, files)]


def cached(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError
        if info.st_size <= 65536:
            try:
                data = json.loads(stream.read(65537))
                if isinstance(data, dict) and data.get("version") == 1:
                    return data
            except (ValueError, RecursionError):
                pass
    return {}


def probe(adapter, event, manual=None):
    session, prompt, cwd = (event.get(k) for k in ("session_id", "prompt", "cwd"))
    if (event.get("hook_event_name") != "UserPromptSubmit"
            or any(event.get(k) is not None for k in ("agent_id", "parent_session_id", "parent_id", "subagent_id"))
            or not isinstance(session, str) or not session.strip() or len(session.encode()) > 96
            or not isinstance(prompt, str) or not prompt.strip()
            or not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd)):
        return ""
    home = os.environ["HOME"]
    profile = os.getenv("AGENTIC_CONFIG_DIR")
    if adapter == "codex":
        profile = profile or os.getenv("CODEX_HOME") or home + "/.codex"
        root = home + "/.agents/skills/dinostack-codex/"
        names = ("SKILL.md", "METHODOLOGY.md", "rules/code-standards.md", "rules/conventions.md")
    else:
        profile = profile or os.getenv("CLAUDE_CONFIG_DIR") or home + "/.claude"
        root = profile + "/skills/dinostack/"
        names = ("SKILL.md", "METHODOLOGY.md")
    if not os.path.isabs(profile):
        return ""
    files = [root + name for name in names]
    install = os.stat(root + "../../..")
    folder = profile + "/dinostack-refresh"
    path = f"{folder}/{adapter}-{install.st_dev}-{install.st_ino}-{session.encode().hex()}.json"
    for directory, mask in ((profile, 0o022), (folder, 0o077)):
        try:
            info = os.lstat(directory)
        except FileNotFoundError:
            if directory != folder:
                return ""
            break
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & mask:
            return ""
    if cached(path).get("stamps") == stamps(files):
        return ""
    if adapter == "claude" and prompt.lstrip().startswith(("[", "<")):
        from lib.cache_keepalive import LG, NON_OPERATOR_PREFIXES

        # A scheduled turn can be blocked before the model sees the reread request.
        if prompt.lstrip().startswith((LG.MARKER, *NON_OPERATOR_PREFIXES, *LG._HARNESS_INJECTED_MARKERS)):
            return ""
    from session_refresh import changed_sections

    return changed_sections(adapter, cwd, path, files, manual)
