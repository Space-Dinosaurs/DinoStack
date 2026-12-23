#!/usr/bin/env python3
"""
Purpose: PermissionRequest hook with two parts, both run when Claude Code is
         about to ask the operator for permission.
         1. In bypass permissions mode it refuses a shell command that the
            agent can fix by itself, and tells the agent how. For a subagent
            that is every shell command, because its prompt waits with no
            time limit. For the main session it is only a command written in
            one of the forms listed under Classification.
         2. It logs one row for every prompt it leaves for the operator.
         It never returns "allow", so Claude Code's safety check stays on.

Catch: 2026-12-23, Claude Code 2.1.354. A read-only loop over a zsh-only
       expansion and a `rmdir "$W/$d"` loop, both run by background
       subagents, waited 33 and 46 minutes for the operator. The same day a
       main-session loop over a zsh-only expansion stopped the operator, and
       nothing recorded that prompt.

Retirement: delete this hook, its install.sh and uninstall.sh entries, its
            bin/ds-doctor MANAGED_HOOK_BASENAMES entry and its docs when
            Claude Code times out or refuses these prompts by itself, or when
            the fire logs (hooks/lib/enforcement_log.py), project and home,
            hold no deny row from this hook in the last 90 days.

Trigger: PermissionRequest, matcher "*". It fires only when Claude Code is
         about to prompt. Live probes on 2.1.354 found that `agent_id` is
         present for a subagent and absent for the main session, and that a
         Monitor shell command arrives as "Monitor" under this matcher and as
         "Bash" under the matcher "Bash".

Wiring: registered by .claude/install.sh in the guarded form
        `test -f <path> && python3 <path> || exit 0`. Claude Code only. The
        file name predates the main-session part.

Public API:
    main() -> None
        Reads the hook payload on stdin. Prints a deny decision and logs a
        "deny" row, or prints nothing and logs a "prompt" row.
    needs_syntax_fix(command) -> bool
        True for a command written in one of the forms below.

Classification (main session). Each form raised a prompt in a live probe on
2.1.354:
    - zsh-only expansions: flags `${(f)x}`, nesting `${${x}...}` and
      `${$(cmd)...}`, subscript flags `${x[(r)y]}`, and `${x:#y}`.
    - rm or rmdir of `$A/$b`, `$A/*`, `$A/{b,c}`, `$A/`, `*` or `dir/*/`.
    Quoted text, comments and heredoc bodies do not count, unless the shell
    expands them.
    A shell payload without `permission_suggestions` came from the operator's
    own "ask" rule in every probe, so it is never refused. An empty list came
    from the safety check, but also from "ask" rules, and in one probe the
    refused agent swapped the program, so the operator was never asked. The
    hook therefore reads the "ask" rules itself and leaves the prompt when a
    shell rule's first word appears anywhere in the command, when the rule is
    too unusual to compare, or when a settings file cannot be read.

Limits: a subagent's command is refused even when the operator's own "ask"
        rule matched it. Not seen by the main-session "ask" check: rules from
        `--settings`, server-managed or MDM settings, rules added for one
        session only, and another hook that answers "ask". Quotes are
        matched by a regex, not a shell parser: quotes nested in a
        command substitution, and code held in a string for
        another shell, can be misread. A miss leaves the prompt. A false match
        refuses a command that would have prompted anyway. A command with
        an unusual heredoc keeps its prompt.

Upstream deps: Python 3 stdlib only. Soft dependency on
               hooks/lib/enforcement_log.py. Reads CLAUDE_CODE_ENTRYPOINT,
               CLAUDE_PROJECT_DIR, CLAUDE_CONFIG_DIR and the user, project
               and managed Claude Code settings files.

Downstream consumers: Claude Code hook runner. content/commands/ds-wrap.md
                      D.5 signal 3(b) skips the deny rows, as they carry
                      detail.agent_self_corrects, and the prompt rows by
                      their decision.

Failure modes: no output and exit 0, which leaves Claude Code's own prompt in
               place, on malformed input, a missing field, any exception, or
               the kill-switch AE_SUBAGENT_PROMPT_GUARD_DISABLE=1, which turns
               off both parts (read from the hook's environment, so set it
               before the session starts). A logging failure cannot undo a
               printed deny. The command text is never logged.
               A "prompt" row means this hook let the prompt through; another
               PermissionRequest hook may still have answered it.

Performance: runs only when Claude Code is about to prompt.
"""

from __future__ import annotations

import json
import os
import re
import sys
from fnmatch import fnmatchcase
from pathlib import Path

HOOK_NAME = "deny-subagent-bash-prompt"
KILL_SWITCH = "AE_SUBAGENT_PROMPT_GUARD_DISABLE"
SHELL_TOOLS = ("Bash", "Monitor")
MANAGED_DIR = Path(
    "/Library/Application Support/ClaudeCode"
    if sys.platform == "darwin" else "/etc/claude-code"
)

MESSAGE = (
    "Blocked (deny-subagent-bash-prompt): nothing ran. A safety check or the "
    "operator's own rule stopped this command. If it used any of these, "
    "rewrite that part and resend it once:\n"
    "- A zsh-only expansion such as ${(f)x}, in any command: use a form bash "
    "and zsh both read.\n"
    "- A heredoc: write its file with the Write tool or plain printf.\n"
    "- A deletion through a variable, loop or glob: delete by full literal "
    "path, only what your task names or you created.\n"
    "Change nothing else, neither what the command does nor how it names it. "
    "If it was already plain, or is refused again, do not try another "
    "spelling, a script or another tool: return blocked and name the command."
)

MAIN_MESSAGE = (
    "Blocked (deny-subagent-bash-prompt): nothing ran. This command uses "
    "zsh-only syntax, or deletes through a variable, loop or glob, which "
    "makes Claude Code stop and ask the operator. Resend the same command "
    "with only that syntax changed. Keep every program it runs: the operator "
    "may have a rule about one, so do not swap it for another program, a "
    "script or another tool. Use forms bash and zsh both read, and delete by "
    "full literal path, only what your task names or you created. If Claude "
    "Code asks about the plain form too, that is the operator's decision to "
    "make."
)

_HEREDOC_START = re.compile(r"(?<!<)<<(?!<)")
_HEREDOC = re.compile(
    r"(?<!<)<<-?[ \t]*(['\"\\]?)(\w+)['\"]?(?=[\s;|&)])([^\n]*)\n"
    r"(.*?)^[ \t]*\2[ \t]*$",
    re.S | re.M,
)
_QUOTED = re.compile(
    r"\\.|\$?'[^']*'|\"((?:\\.|[^\"\\])*)\"|(?<![^\s;|&(])#[^\n]*", re.S
)
_ZSH_ONLY = re.compile(r"\$\{#?(?:\(|\$[{(]|\w+(?:\[\([a-zA-Z]+\)|:#))")
_DELETE = re.compile(
    r"(?:^|[;&|({]|\b(?:do|then|else)\s)[ \t]*(?:[\w./-]*/)?rm(?:dir)?(?=\s)"
    r"([^;&|()\n]*)",
    re.M,
)
_INDIRECT_PATH = re.compile(
    r"\$(?:\w+|\{\w+\})/(?:\$[\w{]|\{|\*(?:/|$)|$)"
    r"|\*$"
    r"|(?:[\w.][\w./-]*/)?\*/$"
)


def _one_word(text: str) -> str:
    """Quoted text the shell still expands: keep its expansions, but let none
    of it read as a separate word or command."""
    return re.sub(r"\\.|[\s;|&'\"]", "_", text, flags=re.S)


def _live_text(command: str) -> str | None:
    def heredoc(m):
        body = "" if m.group(1) else _one_word(m.group(4))
        return f"{m.group(3)}\n{body}"

    def quoted(m):
        if m.group(1) is not None:
            return _one_word(m.group(1))
        return " " if m.group(0) == "\\\n" else "_"

    text, heredocs = _HEREDOC.subn(heredoc, command)
    if heredocs != len(_HEREDOC_START.findall(command)):
        return None
    return _QUOTED.sub(quoted, text)


def needs_syntax_fix(command: object) -> bool:
    if not isinstance(command, str):
        return False
    text = _live_text(command)
    if text is None:
        return False
    return bool(_ZSH_ONLY.search(text)) or any(
        _INDIRECT_PATH.match(word)
        for args in _DELETE.findall(text)
        for word in args.split()
    )


def _rule_may_match(rule: str, command: str) -> bool:
    tool, _, spec = rule.partition("(")
    if not any(fnmatchcase(name, tool.strip()) for name in SHELL_TOOLS):
        return False
    words = spec.rstrip(") ").split()
    word = words[0].removesuffix(":*") if words else ""
    if not re.fullmatch(r"[\w./+-]+", word):
        return True
    return bool(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", command))


def _ask_rule_may_apply(command: str) -> bool:
    try:
        user = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()
        project = Path(os.environ["CLAUDE_PROJECT_DIR"])
        lib = _load_log_lib()
        # Claude Code keeps settings.local.json at the main checkout's root.
        checkout = Path(lib.resolve_primary_agentic_root(str(project)))
        files = [
            user / "settings.json",
            project / ".claude" / "settings.json",
            project / ".claude" / "settings.local.json",
            checkout / ".claude" / "settings.local.json",
            MANAGED_DIR / "managed-settings.json",
            *(MANAGED_DIR / "managed-settings.d").glob("*.json"),
        ]
        for path in files:
            try:
                settings = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            rules = (settings.get("permissions") or {}).get("ask") or []
            if any(_rule_may_match(rule, command) for rule in rules):
                return True
        return False
    except Exception:
        return True


def _load_log_lib():
    import importlib.util as _ilu

    mod_path = Path(__file__).resolve().parent / "lib" / "enforcement_log.py"
    spec = _ilu.spec_from_file_location("enforcement_log", str(mod_path))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_log_fire():
    try:
        return _load_log_lib().log_fire
    except Exception:
        return lambda *a, **k: None


def _refusal(data: dict) -> str | None:
    if (data.get("tool_name") not in SHELL_TOOLS
            or data.get("permission_mode") != "bypassPermissions"):
        return None
    if "agent_id" in data:
        agent_id = data["agent_id"]
        return MESSAGE if isinstance(agent_id, str) and agent_id else None
    if data.get("permission_suggestions") != []:
        return None
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if needs_syntax_fix(command) and not _ask_rule_may_apply(command):
        return MAIN_MESSAGE
    return None


def _log_prompt(data: dict) -> None:
    # `claude -p` fires this event too, but has no operator to ask.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return
    tool, mode = data.get("tool_name"), data.get("permission_mode")
    if not isinstance(tool, str) or not tool:
        return
    if "permission_suggestions" not in data:
        suggestions = "absent"
    else:
        suggestions = "offered" if data["permission_suggestions"] else "empty"
    reason = "not stated by Claude Code"
    if tool in SHELL_TOOLS and mode == "bypassPermissions":
        reason = {
            "absent": "operator ask rule",
            "empty": "Claude Code safety check or operator ask rule",
        }.get(suggestions, reason)
    _load_log_fire()(
        data, HOOK_NAME, "prompt", reason,
        detail={"tool": tool[:200], "permission_mode": str(mode)[:40],
                "permission_suggestions": suggestions},
        create_dir=False,
    )


def main() -> None:
    if os.environ.get(KILL_SWITCH) == "1":
        return
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            return
        message = _refusal(data)
        if message is None:
            _log_prompt(data)
            return
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "deny", "message": message},
            }
        }))
        sys.stdout.flush()
        _load_log_fire()(
            data, HOOK_NAME, "deny", message,
            detail={"agent_self_corrects": True},
            create_dir=False,
        )
    except Exception:
        return


if __name__ == "__main__":
    main()
